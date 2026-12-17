#!/usr/bin/env python3
"""Synthetic Android v2 images; no device or credentials required."""
import gzip
import hashlib
import os
import sys
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().with_name("repack-boot.sh")
PAGE = 2048


def image(marker):
    h = bytearray(64)
    h[56:60] = b"ARM\x64"
    return bytes(h) + marker


def padded(data):
    return data + b"\0" * (-len(data) % PAGE)


def fdt(size=72):
    # Minimal root-node FDT with a reserved-memory terminator.
    header = struct.pack(">10I", 0xd00dfeed, size, 56, 72, 40, 17, 16, 0, 0, 16)
    body = bytes(16) + struct.pack(">4I", 1, 0, 2, 9)
    return (header + body).ljust(size, b"\0")


def dt_table():
    # Reproduce the reported Chopin table: 201848 bytes, FDT at 64.
    tree = fdt(201848 - 64)
    header = struct.pack(">8I", 0xd7b7ab1e, 201848, 32, 32, 1, 32, 2048, 0)
    entry = struct.pack(">8I", len(tree), 64, 0x6893, 1, 2, 3, 4, 5)
    return header + entry + tree


def fixture(signed=False, compressed=True, dtb=None, recovery=True):
    old = image(b"old" * 1000)
    kernel = gzip.compress(old, mtime=0) if compressed else old
    parts = [kernel, b"ramdisk bytes\0", b"second" if recovery else b"",
             b"recovery DTBO" if recovery else b"", fdt() if dtb is None else dtb]
    h = bytearray(PAGE)
    h[:8] = b"ANDROID!"
    for off, value in zip((8, 16, 24, 1632, 1648), map(len, parts)):
        struct.pack_into("<I", h, off, value)
    for off, value in ((12, 0x40080000), (20, 0x51000000), (36, PAGE), (40, 2), (1644, 1660)):
        struct.pack_into("<I", h, off, value)
    struct.pack_into("<Q", h, 1636, PAGE + sum(len(padded(p)) for p in parts[:3]) if recovery else 0)
    h[64:76] = b"console=tty0"
    h[608:616] = b"extraarg"
    struct.pack_into("<Q", h, 1652, 0x47800000)
    base = bytes(h) + b"".join(map(padded, parts))
    if signed:
        vbmeta = b"AVB0" + bytes(252)
        footer = b"AVBf" + struct.pack(">IIQQQ", 1, 0, len(base), len(base), len(vbmeta)) + bytes(28)
        base += vbmeta + bytes(4096) + footer
    return base, parts


def inspect(data):
    sizes = [struct.unpack_from("<I", data, i)[0] for i in (8, 16, 24, 1632, 1648)]
    pos = PAGE
    parts = []
    for size in sizes:
        parts.append(data[pos:pos+size])
        pos += len(padded(parts[-1]))
    return parts, pos


MOCK_ENGINE = r'''import hashlib, os, struct, sys
from pathlib import Path
assert "PATCHVBMETAFLAG" not in os.environ
assert sys.argv[2] == "-n"
base = Path(sys.argv[3]).read_bytes()
h = bytearray(base[:2048])
page = struct.unpack_from("<I", h, 36)[0]
fields = (8, 16, 24, 1632, 1648)
names = ("kernel", "ramdisk.cpio", "second", "recovery_dtbo", "dtb")
def pad(p): return p + bytes(-len(p) % page)
if sys.argv[1] == "unpack":
    pos = page
    for off, name in zip(fields, names):
        size = struct.unpack_from("<I", h, off)[0]
        if size: Path(name).write_bytes(base[pos:pos+size])
        pos += len(pad(base[pos:pos+size]))
    assert pos == len(base)
elif sys.argv[1] == "repack":
    parts = [Path(name).read_bytes() if Path(name).exists() else b"" for name in names]
    if os.environ.get("FAKE_CORRUPT") == "1": parts[1] += b"bad"
    for off, p in zip(fields, parts): struct.pack_into("<I", h, off, len(p))
    if parts[3]: struct.pack_into("<Q", h, 1636, page + sum(len(pad(p)) for p in parts[:3]))
    h[576:608] = hashlib.sha1(b"".join(p + struct.pack("<I", len(p)) for p in parts)).digest().ljust(32, b"\0")
    Path(sys.argv[4]).write_bytes(bytes(h) + b"".join(map(pad, parts)))
else: raise SystemExit(2)
'''


class BootPackerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name)
        self.base, self.kernel, self.out = (self.dir / name for name in ("base.img", "Image", "new.img"))
        self.raw = image(bytes(range(256)) * 30)
        self.kernel.write_bytes(self.raw)

        # A fake executable tests the wrapper protocol and rejection paths.
        # It is not a substitute for an integration test with real MagiskBoot.
        self.engine = self.dir / "magiskboot"
        self.engine.write_text("#!" + sys.executable + "\n" + MOCK_ENGINE)
        self.engine.chmod(0o700)

    def run_packer(self, base, *flags, ok=True):
        self.base.write_bytes(base)
        p = subprocess.run(["bash", str(SCRIPT), "--magiskboot", str(self.engine), *flags, str(self.kernel), str(self.base), str(self.out)], capture_output=True, text=True)
        self.assertEqual(p.returncode == 0, ok, p.stdout + p.stderr)
        self.assertEqual(self.base.read_bytes(), base)
        return p

    def test_preservation_and_id(self):
        base, original = fixture()
        self.run_packer(base)
        data = self.out.read_bytes()
        parts, end = inspect(data)
        self.assertEqual(gzip.decompress(parts[0]), self.raw)
        self.assertEqual(parts[1:], original[1:])
        self.assertEqual(end, len(data))
        h = bytearray(data[:PAGE])
        for a, b in ((8, 12), (576, 608), (1636, 1644)):
            h[a:b] = base[a:b]
        self.assertEqual(bytes(h), base[:PAGE])
        self.assertEqual(data[576:596], hashlib.sha1(b"".join(p + struct.pack("<I", len(p)) for p in parts)).digest())
        self.assertEqual(struct.unpack_from("<Q", data, 1636)[0], PAGE + sum(len(padded(p)) for p in parts[:3]))

    def test_gzip_input_preserved(self):
        base, _ = fixture()
        zipped = gzip.compress(self.raw, mtime=0)
        self.kernel.write_bytes(zipped)
        self.run_packer(base)
        self.assertEqual(inspect(self.out.read_bytes())[0][0], zipped)

    def test_raw_base(self):
        base, _ = fixture(compressed=False)
        self.run_packer(base)
        self.assertEqual(inspect(self.out.read_bytes())[0][0], self.raw)

    def test_avb_refused_by_default(self):
        self.run_packer(fixture(signed=True)[0], ok=False)
        self.assertFalse(self.out.exists())

    def test_explicit_unsigned(self):
        base, original = fixture(signed=True)
        p = self.run_packer(base, "--unsigned")
        self.assertIn("UNSIGNED CANDIDATE", p.stdout)
        parts, end = inspect(self.out.read_bytes())
        self.assertEqual(parts[1:], original[1:])
        self.assertEqual(end, self.out.stat().st_size)

    def test_unknown_trailer_refused(self):
        self.run_packer(fixture()[0] + b"unknown signature", "--unsigned", ok=False)
        self.assertFalse(self.out.exists())

    def test_bad_kernel_refused(self):
        self.kernel.write_bytes(b"not an ARM kernel")
        self.run_packer(fixture()[0], ok=False)
        self.assertFalse(self.out.exists())

    def test_appended_dtb_refused(self):
        self.kernel.write_bytes(gzip.compress(self.raw) + b"\xd0\x0d\xfe\xed")
        self.run_packer(fixture()[0], ok=False)
        self.assertFalse(self.out.exists())

    def test_existing_output_not_overwritten(self):
        self.out.write_bytes(b"keep me")
        self.run_packer(fixture()[0], ok=False)
        self.assertEqual(self.out.read_bytes(), b"keep me")

    def test_chopin_dt_table_preserved(self):
        table = dt_table()
        base, original = fixture(dtb=table, recovery=False)
        self.run_packer(base)
        parts, _ = inspect(self.out.read_bytes())
        self.assertEqual(parts[1:], original[1:])
        self.assertEqual(parts[4], table)
        self.assertEqual(parts[4][64:68], b"\xd0\x0d\xfe\xed")

    def test_dt_table_bad_entry_offset_refused(self):
        table = bytearray(dt_table())
        struct.pack_into(">I", table, 36, 32)
        self.run_packer(fixture(dtb=bytes(table))[0], ok=False)
        self.assertFalse(self.out.exists())

    def test_dt_table_bad_entry_size_refused(self):
        table = bytearray(dt_table())
        struct.pack_into(">I", table, 32, len(table))
        self.run_packer(fixture(dtb=bytes(table))[0], ok=False)
        self.assertFalse(self.out.exists())

    def test_dt_table_invalid_fdt_refused(self):
        table = bytearray(dt_table())
        table[64:68] = bytes(4)
        self.run_packer(fixture(dtb=bytes(table))[0], ok=False)
        self.assertFalse(self.out.exists())

    def test_dt_table_truncated_header_refused(self):
        self.run_packer(fixture(dtb=dt_table()[:16])[0], ok=False)
        self.assertFalse(self.out.exists())

    def test_dt_table_avb_policy(self):
        base, original = fixture(signed=True, dtb=dt_table(), recovery=False)
        self.run_packer(base, ok=False)
        self.assertFalse(self.out.exists())
        self.run_packer(base, "--unsigned")
        self.assertEqual(inspect(self.out.read_bytes())[0][1:], original[1:])

    def test_engine_failure_refused(self):
        self.engine.write_text("#!/bin/sh\nexit 1\n")
        self.run_packer(fixture()[0], ok=False)
        self.assertFalse(self.out.exists())

    def test_engine_ramdisk_change_refused(self):
        from unittest.mock import patch
        with patch.dict(os.environ, {"FAKE_CORRUPT": "1", "PATCHVBMETAFLAG": "true"}):
            self.run_packer(fixture()[0], ok=False)
        self.assertFalse(self.out.exists())

    def test_preserve_avb_layout(self):
        base, original = fixture(signed=True, dtb=dt_table(), recovery=False)
        p = self.run_packer(base, "--preserve-avb-layout")
        data = self.out.read_bytes()
        parts, end = inspect(data)
        self.assertEqual(len(data), len(base))
        self.assertEqual(parts[1:], original[1:])
        self.assertEqual(data[-64:-60], b"AVBf")
        _, _, old_end, old_off, size = struct.unpack_from(">IIQQQ", base, len(base)-60)
        _, _, new_end, new_off, new_size = struct.unpack_from(">IIQQQ", data, len(data)-60)
        self.assertEqual(new_end, end)
        self.assertEqual(new_off, max(old_off, end))
        self.assertEqual(size, new_size)
        self.assertEqual(data[new_off:new_off+size], base[old_off:old_off+size])
        self.assertIn("NOT a newly signed", p.stdout)

    def test_preserve_avb_relocates_for_larger_kernel(self):
        import random
        base, _ = fixture(signed=True, recovery=False)
        self.kernel.write_bytes(image(random.Random(42).randbytes(2500)))
        self.run_packer(base, "--preserve-avb-layout")
        data = self.out.read_bytes()
        _, _, _, old_off, size = struct.unpack_from(">IIQQQ", base, len(base)-60)
        _, _, new_end, new_off, _ = struct.unpack_from(">IIQQQ", data, len(data)-60)
        self.assertGreater(new_off, old_off)
        self.assertEqual(new_off, new_end)
        self.assertEqual(data[new_off:new_off+size], base[old_off:old_off+size])
        self.assertEqual(len(data), len(base))

    def test_preserve_avb_refuses_missing_footer(self):
        self.run_packer(fixture()[0], "--preserve-avb-layout", ok=False)
        self.assertFalse(self.out.exists())

    def test_preserve_avb_refuses_oversized_kernel(self):
        import random
        self.kernel.write_bytes(image(random.Random(43).randbytes(24000)))
        self.run_packer(fixture(signed=True)[0], "--preserve-avb-layout", ok=False)
        self.assertFalse(self.out.exists())

    def test_truncated_input(self):
        self.run_packer(fixture()[0][:-PAGE], ok=False)
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
