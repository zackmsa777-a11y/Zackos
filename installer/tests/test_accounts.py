"""Offline account validation for the shared checks and live service."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import accounts
from live import backend


class AccountTests(unittest.TestCase):
    def test_username_boundaries_and_reserved_names(self):
        for name in ("a", "_user-1", "a" * 32):
            accounts.check_username(name)
        for name in (None, "", "root", "lightdm", "9user", "-user", "User", "a b", "a" * 33):
            with self.subTest(name=name), self.assertRaises(ValueError):
                accounts.check_username(name)

    def test_hostname_label_and_total_limits(self):
        for name in ("a", "PC-1.example", "a" * 63, "a" * 62 + ".b"):
            accounts.check_hostname(name)
        for name in (None, "", "-pc", "pc-", "pc..net", "pc.", "pc_1", "a" * 64, "a" * 63 + ".b"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                accounts.check_hostname(name)

    def test_password_whitespace_and_utf8_bytes(self):
        accounts.check_password("  test data ")
        accounts.check_password("é" * 255 + "x")  # 511 bytes
        for value in (None, "", " \t\u2003", "a\nb", "a\rb", "a\0b", "é" * 256, " " + "a" * 511):
            with self.subTest(value=value), self.assertRaises(ValueError):
                accounts.check_password(value)


class LiveValidationTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (base / "etc").mkdir()
        (base / "etc/passwd").write_text("daemon:x:1:1::/:/bin/false\n")
        (base / "etc/group").write_text("wheel:x:10:tester\n")
        self.enterContext(patch.object(backend.core, "MEDIA_BASE", base))
        disk = {"path": "/dev/test", "identity": ["test"]}
        self.enterContext(patch.object(backend.core, "disk_inventory", return_value=[disk]))
        self.job = dict(disk=disk["path"], identity=disk["identity"], erase=True,
                        desktop="i3", init="runit", hostname="pc.test", username="tester",
                        root_password=" test root ", user_password="  test user")

    def test_library_and_desktop_must_agree(self):
        self.assertEqual(backend.validate(self.job).libc, "glibc")
        job = dict(self.job, libc="musl", desktop="none", init="busybox")
        profile = backend.validate(job)
        self.assertEqual((profile.libc, profile.package_manager), ("musl", "none"))
        for name in ("none", "i3", "oxwm", "plasma-wayland"):
            for init in ("busybox", "runit"):
                profile = backend.validate(dict(job, desktop=name, init=init))
                self.assertEqual((profile.desktop, profile.init, profile.package_manager), (name, init, "none"))
        for override in (dict(libc="other"), dict(libc="glibc"), dict(desktop="plasma-x11"),
                         dict(init="sysvinit"), dict(init="systemd"), dict(user_password="é" * 129)):
            with self.subTest(override=override), self.assertRaises(ValueError):
                backend.validate({**job, **override})
        backend.validate(dict(job, root_password="é" * 128))

    def test_live_desktop_choices(self):
        for init in ("runit", "sysvinit"):
            backend.validate(dict(self.job, desktop="oxwm", init=init))
        with self.assertRaises(ValueError):
            backend.validate(dict(self.job, desktop="hyprland"))

    def test_group_member_is_allowed_and_spaces_are_preserved(self):
        original = self.job.copy()
        backend.validate(self.job)
        self.assertEqual(self.job, original)

    def test_rejects_existing_accounts_groups_and_invalid_fields(self):
        for field, values in (("username", ("daemon", "wheel", "root", "a" * 33)),
                              ("hostname", ("pc..test", "a" * 64)),
                              ("root_password", (" \t", "é" * 256)),
                              ("user_password", (" \t", "é" * 256))):
            for value in values:
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    backend.validate({**self.job, field: value})


if __name__ == "__main__":
    unittest.main()
