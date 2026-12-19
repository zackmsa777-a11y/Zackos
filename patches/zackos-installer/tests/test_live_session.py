"""Exercise the live i3 config writer in a temporary home without changing users."""
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from live import session


class LiveSessionTests(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.user = SimpleNamespace(pw_uid=1234, pw_gid=2345, pw_dir=home.name)
        self.config = Path(home.name, ".config/i3/config")
        self.defaults = (session.PAYLOAD / "desktop/i3.conf").read_text()

    def prepare(self, new=False):
        run = subprocess.run

        def simulate(cmd, **kwargs):
            if cmd[0] == "/usr/sbin/useradd":
                self.assertTrue(new)
                self.assertIn("-m", cmd)
                self.config.parent.mkdir(parents=True)
                self.config.write_text(self.defaults)
                return
            self.assertEqual(cmd[:3], ["/usr/bin/python3", "-I", "-c"])
            self.assertEqual(kwargs.pop("user"), self.user.pw_uid)
            self.assertEqual(kwargs.pop("group"), self.user.pw_gid)
            self.assertEqual(kwargs.pop("extra_groups"), [])
            return run(cmd, **kwargs, timeout=5)

        accounts = [KeyError, self.user] if new else [self.user]
        with patch.object(session.pwd, "getpwnam", side_effect=accounts), \
                patch.object(session.subprocess, "run", side_effect=simulate) as calls:
            session.prepare_live_account()
        self.assertEqual(calls.call_count, 2 if new else 1)

    def test_new_account_replaces_skel_defaults(self):
        self.prepare(new=True)
        settings = self.config.read_text()
        self.assertIn("i3lock", self.defaults)
        self.assertNotIn("i3lock", settings)
        self.assertIn("/usr/local/bin/zackos-power reboot", settings)
        self.assertIn('for_window [class="ZackInstaller"]', settings)
        self.assertEqual(settings.count("exec --no-startup-id /usr/local/bin/zackos-install"), 1)

    def test_persistent_custom_config_is_untouched(self):
        self.prepare(new=True)
        custom = "set $mod Mod1\nbindsym $mod+l exec i3lock\n"
        self.config.write_text(custom)
        self.config.chmod(0o600)
        self.prepare()
        self.assertEqual(self.config.read_text(), custom)
        self.assertEqual(self.config.stat().st_mode & 0o777, 0o600)

    def test_existing_account_with_missing_config_gets_live_defaults(self):
        self.prepare()
        settings = self.config.read_text()
        self.assertIn("exec --no-startup-id /usr/local/bin/zackos-install", settings)
        self.assertNotIn("i3lock", settings)

    def test_persistent_dangling_symlink_is_untouched(self):
        self.config.parent.mkdir(parents=True)
        target = self.config.with_name("personal-config")
        self.config.symlink_to(target)
        self.prepare()
        self.assertTrue(self.config.is_symlink())
        self.assertFalse(target.exists())


if __name__ == "__main__":
    unittest.main()
