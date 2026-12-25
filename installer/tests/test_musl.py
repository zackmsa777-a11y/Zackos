"""Check what goes on a new musl disk without mounting anything."""
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from providers import musl


class ConsoleTests(unittest.TestCase):
    def setUp(self):
        work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = work / "target"
        self.media = work / "payload"
        shutil.copytree(musl.PAYLOAD / "root", self.media / "root")
        self.enterContext(patch.object(musl, "PAYLOAD", self.media))
        for name in ("busybox", "libc.so", "COPYRIGHT.musl", "LICENSE.busybox"):
            (self.media / name).write_text(name)
        self.image = work / "vmlinuz-test-lfs-12.4"
        self.image.write_text("kernel")
        self.modules = work / "test"
        self.modules.mkdir()
        (self.modules / "modules.dep").write_text("test")

    def test_accounts_shell_and_loader(self):
        applets = ("init", "sh", "[", "login")
        for user in ("tester", None):
            with self.subTest(user=user), patch.object(musl.os, "chown") as chown:
                root = self.root / (user or "root-only")
                console = musl.Console(self.image, self.modules, applets, user, "secret hash")
                console.install(root)
                self.assertNotIn("secret hash", repr(console))
                self.assertEqual((root / "etc/shadow").stat().st_mode & 0o777, 0o600)
                self.assertEqual((root / "tmp").stat().st_mode & 0o7777, 0o1777)
                self.assertEqual((root / "lib/ld-musl-x86_64.so.1").read_text(), "libc.so")
                self.assertEqual((root / "sbin/init").read_text(), "busybox")
                self.assertEqual((root / "usr/bin/sh").read_text(), "busybox")
                self.assertEqual((root / "lib/modules/test/modules.dep").read_text(), "test")
                self.assertEqual((root / "boot" / self.image.name).read_text(), "kernel")
                self.assertFalse((root / "nix").exists())
                if user:
                    chown.assert_called_once_with(root / "home/tester", 1000, 1000)
                    self.assertIn("tester:x:1000:1000::/home/tester:/bin/sh", (root / "etc/passwd").read_text())
                else:
                    chown.assert_not_called()
                    self.assertFalse(list((root / "home").iterdir()))


if __name__ == "__main__":
    unittest.main()
