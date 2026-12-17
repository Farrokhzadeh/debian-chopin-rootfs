#!/usr/bin/env bash
# Pack an Android v2 boot image; never patch init, sign, or flash.
set -euo pipefail
exec python3 - "$@" <<'PY'
import argparse
import gzip
import hashlib
import os
from pathlib import Path
import stat
import shutil
import subprocess
import struct
import tempfile
import zlib


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    require(stat.S_ISREG(path.stat().st_mode), "Inputs must be regular files, not devices")
    return path.read_bytes()


def align(n, page):
    return (n + page - 1) // page * page


def u32(data, offset):
    return struct.unpack_from("<I", data, offset)[0]


def u64(data, offset):
    return struct.unpack_from("<Q", data, offset)[0]


def kernel_raw(data):
    if data.startswith(b"\x1f\x8b"):
        decoder = zlib.decompressobj(31)
        raw = decoder.decompress(data) + decoder.flush()
        require(decoder.eof and not decoder.unused_data, "Expected a single gzip kernel, not Image.gz-dtb")
    else:
        raw = data
    require(len(raw) >= 64 and raw[56:60] == b"ARM\x64", "Expected an ARM64 Linux Image or Image.gz")
    return raw


def validate_fdt(data):
    require(len(data) >= 40 and data[:4] == b"\xd0\x0d\xfe\xed", "Missing full flattened device tree")
    total = struct.unpack_from(">I", data, 4)[0]
    require(40 <= total <= len(data), "Invalid FDT size")


def validate_dtb(data):
    if not data.startswith(b"\xd7\xb7\xab\x1e"):
        validate_fdt(data)
        return
    # Android dt_table v0, with big-endian header and entries. Keep the
    # complete table unchanged, including IDs, custom fields and padding.
    require(len(data) >= 32, "Truncated Android DT table header")
    _, total, header, entry, count, start, page, version = struct.unpack_from(">8I", data)
    require(version == 0 and 32 <= header <= start <= total <= len(data) and
            entry >= 32 and count > 0 and count <= (total - start) // entry,
            "Invalid or unsupported Android DT table")
    end = start + entry * count
    for i in range(count):
        size, offset = struct.unpack_from(">2I", data, start + i * entry)
        require(end <= offset <= total and 40 <= size <= total - offset,
                "Invalid Android DT table entry bounds")
        validate_fdt(data[offset:offset + size])


def boot_parts(data, allow_unsigned=False):
    require(len(data) >= 1660 and data[:8] == b"ANDROID!", "Not an Android boot image")
    require(u32(data, 40) == 2 and u32(data, 1644) == 1660, "Only Android boot header v2 is supported")
    page = u32(data, 36)
    require(2048 <= page <= 65536 and page & (page - 1) == 0, "Invalid boot page size")
    sizes = [u32(data, i) for i in (8, 16, 24, 1632, 1648)]
    require(sizes[0] and sizes[1] and sizes[4], "Missing kernel, ramdisk, or full DTB")
    offset = page
    parts = []
    for i, size in enumerate(sizes):
        if i == 3:
            require(u64(data, 1636) == (offset if size else 0), "Unexpected recovery DTBO offset")
        end = offset + size
        padded = align(end, page)
        require(padded <= len(data), "Truncated boot section")
        require(not any(data[end:padded]), "Unknown nonzero section padding")
        parts.append(data[offset:end])
        offset = padded
    validate_dtb(parts[4])
    avb = len(data) >= 64 and data[-64:-60] == b"AVBf"
    if avb:
        major, minor, original, vbmeta, size = struct.unpack_from(">IIQQQ", data, len(data) - 60)
        require(major == 1 and original == offset and original <= vbmeta and size >= 256 and
                vbmeta + size <= len(data) - 64 and data[vbmeta:vbmeta+4] == b"AVB0" and
                not any(data[offset:vbmeta]) and not any(data[vbmeta+size:-64]), "Unexpected AVB layout")
        require(allow_unsigned, "AVB footer present; use --unsigned only to create a candidate for separate signing")
    else:
        require(not any(data[offset:]), "Unknown trailing data or signature; refusing to discard it")
    return data[:page], parts, avb


def pack(base, replacement, allow_unsigned, engine):
    header, parts, avb = boot_parts(base, allow_unsigned)
    kernel_raw(parts[0])
    raw = kernel_raw(replacement)
    # Preserve the source kernel compression and all other on-disk sections.
    kernel = (replacement if replacement.startswith(b"\x1f\x8b") else gzip.compress(raw, mtime=0)) if parts[0].startswith(b"\x1f\x8b") else raw
    page = len(header)
    payload_end = page + sum(align(len(p), page) for p in parts)
    env = dict(os.environ)
    env.pop("PATCHVBMETAFLAG", None)
    with tempfile.TemporaryDirectory(prefix="chopin-boot-") as directory:
        work = Path(directory)
        # Never carry an obsolete AVB signature into a changed image.
        (work / "base.img").write_bytes(base[:payload_end])
        subprocess.run([engine, "unpack", "-n", "base.img"], cwd=work, env=env, check=True)
        require((work / "kernel").is_file(), "MagiskBoot did not extract a kernel")
        (work / "kernel").write_bytes(kernel)
        subprocess.run([engine, "repack", "-n", "base.img", "candidate.img"], cwd=work, env=env, check=True)
        output = read(work / "candidate.img")
    require(not avb or len(output) <= len(base), "Candidate exceeds original partition dump")
    new_header, new_parts, new_avb = boot_parts(output)
    require(not new_avb and new_parts[1:] == parts[1:] and kernel_raw(new_parts[0]) == raw,
            "MagiskBoot output changed a non-kernel component or contains the wrong kernel")
    require(new_parts[0] == kernel, "MagiskBoot changed the supplied kernel encoding")
    expected_header = bytearray(header)
    struct.pack_into("<I", expected_header, 8, len(kernel))
    if parts[3]:
        struct.pack_into("<Q", expected_header, 1636, page + sum(align(len(p), page) for p in new_parts[:3]))
    # MagiskBoot owns the boot ID recalculation; verify all other bytes.
    expected_header[576:608] = new_header[576:608]
    require(new_header == bytes(expected_header), "MagiskBoot changed unexpected boot header fields")
    return output, new_parts, avb


def main():
    parser = argparse.ArgumentParser(description="Chopin Android v2 kernel-only boot packer (no flashing)")
    parser.add_argument("--magiskboot", default=os.environ.get("MAGISKBOOT", "magiskboot"), help="Path to a trusted host-compatible MagiskBoot executable")
    parser.add_argument("--unsigned", action="store_true", help="Permit unsigned payload from an AVB base; separate signing/validation required")
    parser.add_argument("kernel", type=Path, help="ARM64 Image or Image.gz (not Image.gz-dtb)")
    parser.add_argument("base_boot", type=Path, help="Known-working boot image from the same device")
    parser.add_argument("output_boot", type=Path)
    args = parser.parse_args()
    require(not os.path.lexists(args.output_boot), "Output already exists")
    engine = shutil.which(args.magiskboot)
    require(engine is not None, "MagiskBoot not found; install it or pass --magiskboot PATH")
    output, parts, avb = pack(read(args.base_boot), read(args.kernel), args.unsigned, str(Path(engine).resolve()))
    # Publish only the verified image, atomically and without overwriting.
    with tempfile.NamedTemporaryFile(dir=args.output_boot.parent, prefix=".boot-", delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(output)
            f.flush()
            os.fsync(f.fileno())
            os.link(temp, args.output_boot)
        finally:
            temp.unlink(missing_ok=True)
    print("Verified: kernel replaced; raw ramdisk, second stage, recovery DTBO and full DTB preserved.")
    for name, data in zip(("kernel", "ramdisk", "second", "recovery_dtbo", "dtb"), parts):
        print(f"{hashlib.sha256(data).hexdigest()}  {name}")
    print(f"{hashlib.sha256(output).hexdigest()}  {args.output_boot}")
    if avb:
        print("UNSIGNED CANDIDATE: original AVB signature not copied; separate signing and validation required.")
    print("Nothing was flashed.")


try:
    main()
except (ValueError, OSError, struct.error, zlib.error, subprocess.CalledProcessError) as exc:
    raise SystemExit(f"Error: {exc}")
PY
