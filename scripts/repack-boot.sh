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
        require(allow_unsigned, "AVB footer present; choose --unsigned or --preserve-avb-layout explicitly")
    else:
        require(not any(data[offset:]), "Unknown trailing data or signature; refusing to discard it")
    return data[:page], parts, avb


def preserve_avb_layout(base, output):
    # Preserve the exact original signed vbmeta blob. Its boot hash is NOT
    # refreshed, and this operation does NOT sign or verify the new image.
    # Only the external footer's offsets and the zero padding may change.
    _, _, _, old_offset, size = struct.unpack_from(">IIQQQ", base, len(base) - 60)
    vbmeta = base[old_offset:old_offset + size]
    header, parts, has_avb = boot_parts(output)
    require(not has_avb, "Unexpected AVB in MagiskBoot candidate")
    payload_end = len(header) + sum(align(len(p), len(header)) for p in parts)
    # Retain the original metadata location whenever the payload fits.
    offset = max(old_offset, payload_end)
    footer_start = len(base) - 64
    require(offset + size <= footer_start, "Candidate and original AVB metadata exceed partition size")
    footer = bytearray(base[-64:])
    struct.pack_into(">QQ", footer, 12, payload_end, offset)
    candidate = (output[:payload_end] + bytes(offset - payload_end) + vbmeta +
                 bytes(footer_start - offset - size) + footer)
    new_header, new_parts, new_avb = boot_parts(candidate, True)
    require(len(candidate) == len(base) and new_avb and new_header == header and new_parts == parts and
            candidate[offset:offset+size] == vbmeta, "AVB layout preservation failed")
    return candidate


def pack(base, replacement, allow_unsigned, engine, keep_avb=False):
    header, parts, avb = boot_parts(base, allow_unsigned or keep_avb)
    require(not keep_avb or avb, "--preserve-avb-layout requires an original AVB footer")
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
        # Pack only the boot payload with MagiskBoot. Handle AVB separately.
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
    if keep_avb:
        output = preserve_avb_layout(base, output)
    return output, new_parts, avb


def main():
    parser = argparse.ArgumentParser(description="Chopin Android v2 kernel-only boot packer (no flashing)")
    parser.add_argument("--magiskboot", default=os.environ.get("MAGISKBOOT", "magiskboot"), help="Path to a trusted host-compatible MagiskBoot executable")
    avb_mode = parser.add_mutually_exclusive_group()
    avb_mode.add_argument("--unsigned", action="store_true", help="Omit AVB metadata; separate signing/validation required")
    avb_mode.add_argument("--preserve-avb-layout", action="store_true", help="Retain original partition size and unchanged AVB metadata; new kernel digest is NOT signed")
    parser.add_argument("kernel", type=Path, help="ARM64 Image or Image.gz (not Image.gz-dtb)")
    parser.add_argument("base_boot", type=Path, help="Known-working boot image from the same device")
    parser.add_argument("output_boot", type=Path)
    args = parser.parse_args()
    require(not os.path.lexists(args.output_boot), "Output already exists")
    engine = shutil.which(args.magiskboot)
    require(engine is not None, "MagiskBoot not found; install it or pass --magiskboot PATH")
    output, parts, avb = pack(read(args.base_boot), read(args.kernel), args.unsigned, str(Path(engine).resolve()), args.preserve_avb_layout)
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
    if args.preserve_avb_layout:
        print(f"Original partition layout retained: {len(output)} bytes; embedded AVB metadata unchanged.")
        print("WARNING: original AVB boot digest may be stale; NOT a newly signed or verified image. Unlocked-device compatibility test only.")
    elif avb:
        print("UNSIGNED CANDIDATE: original AVB signature not copied; separate signing and validation required.")
    print("Nothing was flashed.")


try:
    main()
except (ValueError, OSError, struct.error, zlib.error, subprocess.CalledProcessError) as exc:
    raise SystemExit(f"Error: {exc}")
PY
