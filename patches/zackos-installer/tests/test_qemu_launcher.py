"""Exercise the launcher offline with QEMU paused before firmware starts."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


LAUNCHER = Path(__file__).resolve().parents[1] / "qemu-i3.sh"
QEMU = shutil.which("qemu-system-x86_64")
ISO = "-Install, ZackOS.iso"
DISK = "-Test, ZackOS.qcow2"


class LauncherTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        (self.home / ISO).write_bytes(bytes(4096))
        shim = self.home / "qemu-system-x86_64"
        shim.write_text('#!/bin/sh\nexec "$QEMU" -S -display none "$@"\n')
        shim.chmod(0o700)

    def launch(self, *args, commands="", status=0, video="0"):
        # Ctrl+A C switches mon:stdio from the serial console to QEMU's monitor.
        result = subprocess.run(
            [LAUNCHER, *args], cwd=self.home, capture_output=True, text=True, timeout=15,
            input=f"\x01cinfo block\n{commands}quit\n",
            env={**os.environ, "QEMU": QEMU or "", "ZACKOS_QEMU_3D": video,
                 "TMPDIR": str(self.home), "PATH": f"{self.home}:{os.environ['PATH']}"},
        )
        self.assertEqual(result.returncode, status, result.stderr)
        if status:
            self.assertTrue(result.stderr.strip())
        return result.stdout

    def test_invalid_inputs_do_not_create_a_disk(self):
        self.assertIn("--try", self.launch("--help"))
        self.launch("--try", status=2)
        self.launch(DISK, status=1)
        self.launch(DISK, "missing.iso", status=1)
        self.launch(DISK, ISO, video="invalid", status=2)
        self.launch(ISO, ISO, status=1)
        self.assertFalse((self.home / DISK).exists())
        (self.home / DISK).symlink_to("missing")
        self.launch(DISK, ISO, status=1)
        self.assertFalse((self.home / "missing").exists())

    @unittest.skipUnless(QEMU, "requires QEMU")
    def test_try_disk_accepts_writes_and_disappears_on_exit(self):
        before = set(self.home.iterdir())
        output = self.launch("--try", ISO, commands=(
            'qemu-io virtio0 "write -P 0x37 0 512"\n'
            'qemu-io virtio0 "read -P 0x37 0 512"\n'
        ))
        self.assertIn(f"{ISO} (raw, read-only)", output)
        self.assertIn("wrote 512/512", output)
        self.assertIn("read 512/512", output)
        self.assertNotIn("Pattern verification failed", output)
        self.assertEqual(set(self.home.iterdir()), before)

    @unittest.skipUnless(QEMU and shutil.which("qemu-img"), "requires QEMU and qemu-img")
    def test_persistent_disk_survives_relaunch_without_iso(self):
        output = self.launch(DISK, ISO, commands='qemu-io virtio0 "write -P 0x37 0 512"\n')
        self.assertIn("wrote 512/512", output)
        output = self.launch(DISK, commands='qemu-io virtio0 "read -P 0x37 0 512"\n')
        self.assertIn(f"{DISK} (qcow2)", output)
        self.assertNotIn(ISO, output)
        self.assertIn("read 512/512", output)
        self.assertNotIn("Pattern verification failed", output)


if __name__ == "__main__":
    unittest.main()
