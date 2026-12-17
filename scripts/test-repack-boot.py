#!/usr/bin/env python3
"""Test the historical wrapper's command sequence, not bootability."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().with_name("repack-boot.sh")


class WrapperTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.base = self.root / "base.img"
        self.kernel = self.root / "Image.gz"
        self.out = self.root / "output.img"
        self.engine = self.root / "magiskboot"
        self.base.write_bytes(b"complete original image including trailer")
        self.kernel.write_bytes(b"replacement kernel")
        self.engine.write_text("""#!/bin/sh
set -eu
case "$1" in
    unpack)
        test "$#" -eq 2
        cmp "$2" "$TEST_BASE"
        printf 'original ramdisk' > ramdisk.cpio
        printf 'original dtb' > dtb
        ;;
    repack)
        test "$#" -eq 3
        cmp "$2" "$TEST_BASE"
        cmp kernel "$TEST_KERNEL"
        test "$(cat ramdisk.cpio)" = 'original ramdisk'
        test "$(cat dtb)" = 'original dtb'
        printf 'engine output' > "$3"
        ;;
    *) exit 2 ;;
esac
""")
        self.engine.chmod(0o700)
        qemu = self.root / "qemu-aarch64-static"
        qemu.write_text('#!/bin/sh\nexec "$@"\n')
        qemu.chmod(0o700)
        self.env = dict(os.environ, PATH=str(self.root) + os.pathsep + os.environ["PATH"],
                        TEST_BASE=str(self.base), TEST_KERNEL=str(self.kernel))

    def invoke(self):
        return subprocess.run(["bash", str(SCRIPT), str(self.kernel), str(self.base),
                               str(self.engine), str(self.out)], env=self.env,
                              capture_output=True, text=True)

    def test_original_sequence(self):
        p = self.invoke()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.out.read_bytes(), b"engine output")
        self.assertEqual(self.base.read_bytes(), b"complete original image including trailer")

    def test_refuses_existing_output(self):
        self.out.write_bytes(b"keep")
        self.assertNotEqual(self.invoke().returncode, 0)
        self.assertEqual(self.out.read_bytes(), b"keep")

    def test_engine_failure(self):
        self.engine.write_text("#!/bin/sh\nexit 1\n")
        self.assertNotEqual(self.invoke().returncode, 0)
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
