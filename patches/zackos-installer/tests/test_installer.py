"""Offline installer checks. All devices, mounts and installation commands are simulated."""
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import core
import zackinstall


def disk(name="vda", sequence="1"):
    return {"path": "/dev/" + name, "bytes": 24 * 1024**3, "model": "VirtIO disk",
            "identity": ["252:0", 24 * 1024**3, "", sequence]}


class DestinationTests(unittest.TestCase):
    def test_inventory_excludes_busy_disks(self):
        base = {"type": "disk", "name": "vda", "path": "/dev/vda", "size": 24 * 1024**3,
                "model": None, "serial": None, "maj:min": "252:0", "ro": False}
        busy = [
            {"type": "part", "mountpoints": [None, "/mnt/data"]},
            {"type": "part", "mountpoints": ["[SWAP]"]},
            {"type": "part", "label": "ZACKPERSIST"},
            {"type": "part", "fstype": "iso9660"},
            {"type": "part", "ro": True},
            {"type": "part", "children": [{"type": "crypt", "mountpoints": [None]}]},
            {"type": "raid1"},
        ]
        devices = [dict(base, children=[{"type": "part", "mountpoints": [None]}]),
                   dict(base, ro=True), dict(base, size=0), dict(base, fstype="iso9660")]
        devices.extend(dict(base, children=[volume]) for volume in busy)
        with patch.object(core.subprocess, "check_output", return_value=json.dumps({"blockdevices": devices})), \
                patch.object(Path, "read_text", return_value="1\n"):
            self.assertEqual(core.disk_inventory(), [disk()])

    def test_disconnected_disk_does_not_hide_available_disks(self):
        base = {"type": "disk", "name": "vda", "path": "/dev/vda", "size": 24 * 1024**3,
                "model": None, "serial": None, "maj:min": "252:0", "ro": False}
        devices = [dict(base, name="vdb", path="/dev/vdb"), base]
        with patch.object(core.subprocess, "check_output", return_value=json.dumps({"blockdevices": devices})), \
                patch.object(Path, "read_text", side_effect=[OSError("device removed"), "1\n"]):
            self.assertEqual(core.disk_inventory(), [disk()])

    @patch("sys.stdout", new_callable=io.StringIO)
    @patch.object(core, "disk_inventory", return_value=[disk(), disk("vdb", "2")])
    def test_text_selection_requires_a_listed_number(self, inventory, output):
        for raw in ("0", "-1", "", "3", "invalid"):
            with self.subTest(raw=raw), patch("builtins.input", return_value=raw):
                with self.assertRaises(core.InstallError):
                    zackinstall.choose_disk()
        with patch("builtins.input", return_value="2"):
            self.assertEqual(zackinstall.choose_disk(), disk("vdb", "2"))

    @patch("sys.stdout", new_callable=io.StringIO)
    @patch.object(core, "full_install", side_effect=core.InstallError("stop before install"))
    def test_text_install_passes_confirmed_identity(self, install, output):
        with patch.object(sys, "argv", ["zackinstall", "--no-reboot"]), \
                patch.object(core, "disk_inventory", return_value=[disk()]), \
                patch.object(zackinstall.getpass, "getpass", return_value="test-root"), \
                patch("builtins.input", side_effect=["", "", "sysvinit", "", "none", "", "yes", "", ""]), \
                self.assertRaises(SystemExit):
            zackinstall.main()
        install.assert_called_once()
        self.assertEqual(install.call_args.kwargs["disk"], disk()["path"])
        self.assertEqual(install.call_args.kwargs["identity"], disk()["identity"])
        self.assertIsNone(install.call_args.kwargs["username"])
        self.assertIsNone(install.call_args.kwargs["user_password"])

    @patch.object(core, "run")
    def test_partition_refuses_missing_or_replaced_disk(self, run):
        for devices in ([], [disk(sequence="2")]):
            with self.subTest(devices=devices), patch.object(core, "disk_inventory", return_value=devices):
                with self.assertRaises(core.InstallError):
                    core.partition_disk(disk()["path"], disk()["identity"])
        run.assert_not_called()

    @patch.object(core, "run")
    def test_partition_names_for_bios_and_uefi(self, run):
        for name, efi, partition in (("vda", False, "vda1"), ("nvme0n1", True, "nvme0n1p2")):
            choice = disk(name)
            with self.subTest(name=name), patch.object(core, "disk_inventory", return_value=[choice]):
                self.assertEqual(core.partition_disk(choice["path"], choice["identity"], efi),
                                 "/dev/" + partition)


class TextInstallerTests(unittest.TestCase):
    passwords = ["test-root", "test-root", " test-user ", " test-user "]

    def setUp(self):
        self.output = self.enterContext(patch("sys.stdout", new_callable=io.StringIO))
        self.enterContext(patch.object(sys, "argv", ["zackinstall", "--no-reboot"]))
        self.enterContext(patch.object(core, "base_source", return_value=Path("/test-image")))
        files = {Path("/test-image/etc/passwd"): "daemon:x:1:1::/:/bin/false\n",
                 Path("/test-image/etc/group"): "wheel:x:10:\n",
                 Path("/proc/cmdline"): "zackos.live=1"}
        self.enterContext(patch.object(Path, "read_text", autospec=True, side_effect=files.__getitem__))
        self.enterContext(patch.object(core, "bundled_desktop", side_effect=lambda p: p.desktop == "i3"))
        self.cache = self.enterContext(patch.object(core, "check_package_cache"))
        self.inventory = self.enterContext(patch.object(core, "disk_inventory", return_value=[disk()]))
        self.install = self.enterContext(patch.object(core, "full_install"))
        self.run = self.enterContext(patch.object(zackinstall.subprocess, "run"))

    def console(self, answers, passwords=()):
        with patch("builtins.input", side_effect=answers), \
                patch.object(zackinstall.getpass, "getpass", side_effect=passwords):
            zackinstall.main()

    def test_text_supported_profiles_by_number_and_name(self):
        for init_number, init in enumerate(("sysvinit", "runit"), 1):
            for number, desktop in enumerate(("none", "i3", "plasma-x11"), 1):
                for choices in (["1", "1", str(init_number), "1", str(number)],
                                ["glibc", "nix", init, "grub", desktop]):
                    with self.subTest(choices=choices):
                        self.console(choices + ["1", "y", "pc.example", "tester"], self.passwords)
                        self.install.assert_called_once_with(
                            disk=disk()["path"], identity=disk()["identity"], hostname="pc.example",
                            username="tester", root_password="test-root", user_password=" test-user ",
                            profile=core.InstallerProfile(init=init, desktop=desktop))
                        online = desktop == "plasma-x11" or (desktop == "none" and init == "runit")
                        self.assertEqual(self.cache.call_count, int(online))
                        self.install.reset_mock()
                        self.cache.reset_mock()
        self.run.assert_not_called()
        self.assertNotIn("scaffold", self.output.getvalue())
        self.assertNotIn("test-user", self.output.getvalue())
        self.assertNotIn("test-root", self.output.getvalue())

    def test_text_hidden_options_are_rejected_before_network_or_disk_checks(self):
        for step, field in enumerate(zackinstall.PROFILE_FIELDS):
            for index, provider in enumerate(zackinstall.PROVIDERS[field], 1):
                if provider.status != "scaffold":
                    continue
                for answer in (str(index), provider.name):
                    with self.subTest(field=field, answer=answer), self.assertRaises(SystemExit):
                        self.console([""] * step + [answer])
                    self.assertNotIn(provider.name, self.output.getvalue())
        with patch.object(zackinstall, "validate_profile", return_value=["Unsupported combination"]), \
                self.assertRaises(SystemExit):
            self.console(["", "", "", "", "plasma-x11"])
        self.cache.assert_not_called()
        self.inventory.assert_not_called()
        self.install.assert_not_called()

    def test_text_hidden_entries_leave_the_original_menu_numbers(self):
        console, i3, plasma, unavailable = zackinstall.PROVIDERS["desktop"]
        with patch.dict(zackinstall.PROVIDERS, {"desktop": [console, unavailable, i3, plasma]}), \
                patch("builtins.input", side_effect=["2", "3", "4"]):
            with self.assertRaises(ValueError):
                zackinstall.choose("desktop", "i3")
            self.assertEqual(zackinstall.choose("desktop", "i3"), "i3")
            self.assertEqual(zackinstall.choose("desktop", "i3"), "plasma-x11")
        self.assertIn("3) i3", self.output.getvalue())
        self.assertIn("4) plasma-x11", self.output.getvalue())
        self.assertNotIn(unavailable.name, self.output.getvalue())

    def test_text_back_preserves_choices_and_refreshes_disk_identity(self):
        replacement = disk(sequence="2")
        self.inventory.side_effect = [[disk()], [disk()], [replacement]]
        self.console(["", "", "sysvinit", "", "none", "back", "back", "", "i3",
                      "1", "back", "1", "yes", "", ""], self.passwords)
        self.install.assert_called_once()
        job = self.install.call_args.kwargs
        self.assertEqual(job["identity"], replacement["identity"])
        self.assertEqual(job["profile"], core.InstallerProfile(init="sysvinit", desktop="i3"))
        self.assertEqual(job["username"], "zack")

    def test_text_decline_and_interrupt_do_not_install(self):
        for answers in ([""] * 7, [""] * 6 + ["no"], [""] * 6 + ["yes", EOFError], [KeyboardInterrupt]):
            with self.subTest(answers=answers), self.assertRaises(SystemExit):
                self.console(answers)
        self.install.assert_not_called()
        self.run.assert_not_called()

    def test_text_graphical_profiles_always_create_a_user(self):
        for desktop in ("", "plasma-x11"):
            with self.subTest(desktop=desktop):
                self.console(["", "", "", "", desktop, "", "yes", "", ""], self.passwords)
                self.install.assert_called_once()
                job = self.install.call_args.kwargs
                self.assertEqual(job["profile"], core.InstallerProfile(init="runit", desktop=desktop or "i3"))
                self.assertEqual(job["username"], "zack")
                self.assertEqual(job["user_password"], " test-user ")
                self.install.reset_mock()

    def test_text_rejects_invalid_or_reserved_usernames(self):
        for desktop in ("i3", "plasma-x11", "none"):
            for username in ("root", "lightdm", "daemon", "wheel", "9user", "Two Words", "x" * 33):
                with self.subTest(desktop=desktop, username=username), self.assertRaises(SystemExit):
                    self.console(["", "", "", "", desktop, "", "yes", "", username], self.passwords[:2])
        self.install.assert_not_called()

    def test_text_rejects_invalid_passwords_before_installation(self):
        for desktop in ("i3", "plasma-x11", "none"):
            for account in ("root", "user"):
                for pair in (["", ""], ["  ", "  "], ["one", "two"], ["a\n", "a\n"], ["x" * 513] * 2):
                    passwords = pair if account == "root" else self.passwords[:2] + pair
                    with self.subTest(desktop=desktop, account=account), self.assertRaises(SystemExit):
                        self.console(["", "", "", "", desktop, "", "yes", "", "tester"], passwords)
        self.install.assert_not_called()

    def test_text_offline_fallback_drops_desktop_and_optional_user(self):
        self.cache.side_effect = core.InstallError("offline")
        self.console(["", "", "", "", "plasma-x11", "console", "", "yes", "", ""], self.passwords[:2])
        self.cache.assert_called_once()
        job = self.install.call_args.kwargs
        self.assertEqual(job["profile"], core.InstallerProfile(init="sysvinit", desktop="none"))
        self.assertIsNone(job["username"])
        self.assertIsNone(job["user_password"])

    def test_text_network_retry_proxy_and_back_to_bundled_desktop(self):
        self.cache.side_effect = core.InstallError("offline")
        proxy = "https://proxy.invalid"
        with patch.object(zackinstall.os, "environ", {}) as environ:
            self.console(["", "", "", "", "3", "retry", "proxy", "back", "2", "", "yes", "", ""],
                         [proxy, *self.passwords])
            self.assertEqual(environ, {"https_proxy": proxy, "http_proxy": proxy})
        self.assertNotIn(proxy, self.output.getvalue())
        self.assertEqual(self.cache.call_count, 3)
        self.assertEqual(self.install.call_args.kwargs["profile"].desktop, "i3")

    def test_text_network_prompt_defaults_to_abort(self):
        self.cache.side_effect = core.InstallError("offline")
        self.console(["", "", "", "", "3", ""])
        self.inventory.assert_not_called()
        self.install.assert_not_called()

    def test_text_invalid_hosts_stop_before_passwords(self):
        for hostname in ("-pc", "office.", "pc..example", "a" * 64, "desk." + "x" * 60, "two words"):
            with self.subTest(hostname=hostname), self.assertRaises(SystemExit):
                self.console([""] * 6 + ["yes", hostname])
        self.install.assert_not_called()

    def test_text_only_live_i3_restarts_automatically(self):
        self.run.return_value.returncode = 0
        with patch.object(sys, "argv", ["zackinstall"]):
            self.console(["", "", "", "", "3", "", "yes", "", ""], self.passwords)
            self.run.assert_not_called()
            self.console([""] * 6 + ["yes", "", ""], self.passwords)
        self.assertEqual([command.args[0] for command in self.run.call_args_list],
                         [["sync"], ["/sbin/shutdown", "-r", "now"]])


class MediaTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.base = root / "base"
        self.desktop = root / "desktop"
        self.info = self.desktop / "usr/local/share/zackos-media"
        self.info.mkdir(parents=True)
        self.profile = "/nix/store/" + "a" * 32 + "-user-environment"
        self.env = self.desktop / self.profile.lstrip("/")
        self.env.mkdir(parents=True)
        (self.info / "profile").write_text(self.profile + "\n")
        (self.info / "registration").write_bytes(b"test registration")
        for mock in (patch.multiple(core, MEDIA_BASE=self.base, MEDIA_INFO=self.info, MEDIA_DESKTOP=self.desktop,
                                    INSTALL_LOCK=root / "install.lock"),
                     patch.object(Path, "is_mount", return_value=True)):
            mock.start()
            self.addCleanup(mock.stop)

    def test_validate_profile_from_mounted_image(self):
        self.assertEqual(core.desktop_profile(), self.profile)
        self.env.rmdir()
        with self.assertRaises(core.InstallError):
            core.desktop_profile()

    def test_desktop_copy_preserves_cross_package_links_and_store_permissions(self):
        source = self.env.parent
        source.chmod(0o755)
        target = self.base / "nix/store"
        target.mkdir(parents=True)
        target.chmod(0o1775)
        before = target.stat()
        # Separate the two packages by more than the old 100-entry batch size.
        for i in range(100):
            (source / f"package-{i}").mkdir()
        other = source / "z-last"
        other.mkdir()
        (self.env / "shared").write_bytes(b"shared data")
        (other / "shared").hardlink_to(self.env / "shared")

        with patch.object(core, "TARGET", str(self.base)), patch.object(core, "run"), \
                patch.object(core, "chroot_run") as chroot:
            chroot.return_value.returncode = 0
            core.populate_desktop(self.profile)

        copied = target / self.env.name / "shared"
        self.assertEqual(copied.read_bytes(), b"shared data")
        self.assertTrue(copied.samefile(target / other.name / "shared"))
        self.assertFalse(copied.samefile(self.env / "shared"))
        after = target.stat()
        self.assertEqual((after.st_uid, after.st_gid, after.st_mode),
                         (before.st_uid, before.st_gid, before.st_mode))

    def test_live_system_never_copies_mutable_root(self):
        with patch.object(Path, "is_mount", return_value=False), \
                patch.object(Path, "read_text", return_value="quiet zackos.live=1 console=tty0"), \
                patch.object(core.subprocess, "check_output") as measure, \
                patch.object(core.subprocess, "Popen") as copy:
            with self.assertRaisesRegex(core.InstallError, "base image"):
                core.check_capacity(disk(), bundled=False)
            with self.assertRaisesRegex(core.InstallError, "base image"):
                core.copy_system()
            measure.assert_not_called()
            copy.assert_not_called()

    def test_missing_bios_loader_fails_before_erase(self):
        is_dir = Path.is_dir
        with patch.object(core, "disk_inventory", return_value=[disk()]), \
                patch.object(core, "partition_disk", side_effect=AssertionError("partitioning started")), \
                patch.object(core.os.path, "ismount", return_value=False), \
                patch.object(Path, "is_dir", new=lambda p: p != Path("/sys/firmware/efi") and is_dir(p)), \
                patch.object(core.shutil, "which", return_value=str(self.base / "missing-grub")), \
                self.assertRaisesRegex(core.InstallError, "grub-install"):
            core.full_install(disk()["path"], identity=disk()["identity"],
                              profile=core.InstallerProfile(desktop="none"))

    @patch.object(core, "disk_inventory", return_value=[disk()])
    @patch.object(core, "partition_disk", side_effect=AssertionError("partitioning started"))
    @patch.object(core, "check_package_cache", side_effect=AssertionError("online fallback"))
    def test_damaged_desktop_fails_before_erase(self, cache, partition, inventory):
        for name, content in (("profile", b"/nix/store/invalid"), ("registration", b""), ("registration", None)):
            with self.subTest(name=name, content=content):
                (self.info / "profile").write_text(self.profile)
                path = self.info / name
                if content is None:
                    path.unlink()
                else:
                    path.write_bytes(content)
                with self.assertRaisesRegex(core.InstallError, "offline desktop"):
                    core.full_install(disk()["path"], identity=disk()["identity"])

    def test_full_install_rejects_invalid_accounts_before_capacity_or_writes(self):
        etc = self.base / "etc"
        etc.mkdir(parents=True)
        (etc / "passwd").write_text("root:x:0:0::/root:/bin/bash\n")
        (etc / "group").write_text("wheel:x:10:\n")
        with patch.object(core, "disk_inventory", return_value=[disk()]), \
                patch.object(core.os.path, "ismount", return_value=False), \
                patch.object(Path, "is_dir", new=lambda p: p in (self.base.parent, self.env)), \
                patch.object(Path, "is_file", return_value=True), \
                patch.object(core, "bios_grub_install"), \
                patch.object(core, "check_package_cache", side_effect=AssertionError("online fallback")), \
                patch.object(core, "check_capacity", side_effect=AssertionError("capacity checked")), \
                patch.object(core, "partition_disk", side_effect=AssertionError("partitioning started")), \
                patch.object(core, "run", side_effect=AssertionError("command started")):
            for account, error in ((dict(username="wheel", user_password="valid"), "already in use"),
                                   (dict(username="tester"), "nonblank password")):
                with self.subTest(username=account["username"]), self.assertRaisesRegex(core.InstallError, error):
                    core.full_install(disk()["path"], identity=disk()["identity"], root_password="valid", **account)

    def test_capacity_includes_small_file_allocation(self):
        self.base.mkdir()
        for i in range(128):
            (self.base / f"small-{i}").write_bytes(b"x")
        # The file contents are only 128 bytes. Their data blocks need 512 KiB.
        with self.assertRaises(core.InstallError):
            core.check_capacity({"bytes": 512 * 1024}, bundled=False)
        # Allow room for inodes at the default ext4 ratio.
        with self.assertRaises(core.InstallError):
            core.check_capacity({"bytes": 1024 * 1024}, bundled=False)
        core.check_capacity({"bytes": 4 * 1024 * 1024}, bundled=False)

    def test_capacity_counts_package_files_and_efi_space(self):
        # Only the top-level /dev is skipped. Measure files in a temporary directory.
        dev = self.base / "dev"
        dev.mkdir(parents=True)
        (dev / "ignored").write_bytes(b"x" * 2**20)
        nested = self.env / "dev"
        nested.mkdir()
        (nested / "package").write_bytes(b"x" * 2**20)
        with self.assertRaises(core.InstallError):
            core.check_capacity({"bytes": 2**20}, bundled=True)
        core.check_capacity({"bytes": 2 * 2**20}, bundled=True)
        with self.assertRaises(core.InstallError):
            core.check_capacity({"bytes": 2 * 2**20}, bundled=True, efi=True)


if __name__ == "__main__":
    unittest.main()
