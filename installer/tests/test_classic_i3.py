"""The optional v5.12 desktop switch only touches unchanged user defaults."""
from pathlib import Path
import os
import runpy
import shutil
import tempfile
import unittest
from unittest.mock import patch

MODULE = Path(__file__).resolve().parents[1] / "classic-i3.py"


class SwitchTests(unittest.TestCase):
    def setUp(self):
        self.switch = runpy.run_path(str(MODULE))["main"].__globals__
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.home = root / "test home"
        self.state = self.home / self.switch["STATE"]
        self.skel = self.switch["SKEL"] = root / "skel"
        self.panel = self.switch["PANEL"] = root / "panel"
        self.panel.write_text('exec /test/bin/gtk-python ' + self.switch["SYSTEM_MAIN"] + ' "$@"\n')
        self.files = self.switch["FILES"]
        self.original = {}
        for rel, name in self.files.items():
            data = b"exec_always --no-startup-id zackos-panel\n" if name == "i3.conf" else name.encode()
            for base in (self.home, self.skel):
                path = base / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            self.original[rel] = (self.home / rel).stat().st_ino

    def assert_original(self):
        self.assertFalse(self.state.exists())
        for rel, inode in self.original.items():
            path = self.home / rel
            self.assertFalse(path.is_symlink())
            self.assertEqual(path.read_bytes(), (self.skel / rel).read_bytes())
            self.assertEqual(path.stat().st_ino, inode)

    def test_check_is_read_only_and_rejects_local_changes(self):
        self.switch["check"](self.home)
        self.assert_original()
        rc = self.home / ".zshrc"
        rc.write_text("my custom settings")
        with self.assertRaises(ValueError):
            self.switch["apply"](self.home)
        self.assertEqual(rc.read_text(), "my custom settings")
        self.assertFalse(self.state.exists())
        rc.unlink()
        rc.symlink_to(self.skel / ".zshrc")
        with self.assertRaises(ValueError):
            self.switch["apply"](self.home)
        self.assertTrue(rc.is_symlink())

    @unittest.skipUnless(shutil.which("i3"), "requires i3")
    def test_switch_and_restore_preserve_edits(self):
        self.switch["apply"](self.home)
        for rel, name in self.files.items():
            self.assertEqual((self.home / rel).readlink(), self.state / name)
        self.assertIn("zackos-classic/zackos-panel background", (self.state / "i3.conf").read_text())
        self.assertTrue((self.state / "panel/volume.conf").is_file())
        self.assertTrue(os.access(self.state / "zackos-panel", os.X_OK))
        with self.assertRaises(ValueError):
            self.switch["apply"](self.home)
        (self.home / ".zshrc").write_text("new shell preferences")
        saved = self.switch["restore"](self.home)
        self.assertEqual((saved / "zshrc").read_text(), "new shell preferences")
        self.assert_original()

    @unittest.skipUnless(shutil.which("i3"), "requires i3")
    def test_restore_never_replaces_a_users_new_file(self):
        self.switch["apply"](self.home)
        rc = self.home / ".zshrc"
        rc.unlink()
        rc.write_text("new settings")
        with self.assertRaises(ValueError):
            self.switch["restore"](self.home)
        self.assertTrue((self.home / ".config/i3/config").is_symlink())
        self.assertEqual(rc.read_text(), "new settings")

    @unittest.skipUnless(shutil.which("i3"), "requires i3")
    def test_interrupted_apply_rolls_back(self):
        replace = os.replace

        def interrupt(source, target):
            if source.name == "kitty.conf.link":
                raise OSError("interrupted")
            replace(source, target)

        with patch.object(os, "replace", side_effect=interrupt), self.assertRaises(OSError):
            self.switch["apply"](self.home)
        self.assert_original()


if __name__ == "__main__":
    unittest.main()
