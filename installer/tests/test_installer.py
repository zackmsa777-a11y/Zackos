"""Offline installer checks. All devices, mounts and installation commands are simulated."""
import io
import json
import os
from pathlib import Path
import shutil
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
        self.enterContext(patch.object(core, "bundled_desktop", side_effect=lambda p: p.desktop in ("i3", "oxwm")))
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
            for number, desktop in enumerate(("none", "i3", "plasma-x11", "oxwm"), 1):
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

    def test_musl_console_skips_nix_and_can_go_back_to_glibc(self):
        for name in ("2", "musl"):
            self.console([name, "", "none", "1", "y", "pc", "tester"], self.passwords)
            self.assertEqual(self.install.call_args.kwargs["profile"], zackinstall.MUSL_CONSOLE)
            self.install.reset_mock()
        self.cache.assert_not_called()
        self.console(["musl", "back", "gnu", "", "", "", "oxwm", "1", "y", "pc", "tester"], self.passwords)
        self.assertEqual(self.install.call_args.kwargs["profile"], core.InstallerProfile(init="runit", desktop="oxwm"))
        self.assertIn("BusyBox init", self.output.getvalue())
        self.cache.assert_not_called()

    def test_musl_desktops_install_offline(self):
        for choice, expected in (("", "i3"), ("3", "plasma-wayland"), ("oxwm", "oxwm")):
            self.console(["musl", "1", choice, "1", "y", "pc", "tester"], self.passwords)
            self.assertEqual(self.install.call_args.kwargs["profile"],
                             zackinstall.replace(zackinstall.MUSL_CONSOLE, desktop=expected))
            self.install.reset_mock()
        self.cache.assert_not_called()

    def test_musl_runit_by_number_name_and_back(self):
        for options, desktop in ((["2", "1"], "none"), (["runit", "3"], "plasma-wayland"),
                                 (["busybox", "back", "runit", "4"], "oxwm")):
            self.console(["musl", *options, "1", "y", "pc", "tester"], self.passwords)
            profile = self.install.call_args.kwargs["profile"]
            self.assertEqual(profile, zackinstall.replace(zackinstall.MUSL_CONSOLE, desktop=desktop, init="runit"))
            self.install.reset_mock()
        self.cache.assert_not_called()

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
        console, i3, plasma, oxwm, _, unavailable = zackinstall.PROVIDERS["desktop"]
        with patch.dict(zackinstall.PROVIDERS, {"desktop": [console, unavailable, i3, plasma, oxwm]}), \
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
        for desktop in ("", "plasma-x11", "oxwm"):
            with self.subTest(desktop=desktop):
                self.console(["", "", "", "", desktop, "", "yes", "", ""], self.passwords)
                self.install.assert_called_once()
                job = self.install.call_args.kwargs
                self.assertEqual(job["profile"], core.InstallerProfile(init="runit", desktop=desktop or "i3"))
                self.assertEqual(job["username"], "zack")
                self.assertEqual(job["user_password"], " test-user ")
                self.install.reset_mock()

    def test_text_rejects_invalid_or_reserved_usernames(self):
        for desktop in ("i3", "oxwm", "plasma-x11", "none"):
            for username in ("root", "lightdm", "daemon", "wheel", "9user", "Two Words", "x" * 33):
                with self.subTest(desktop=desktop, username=username), self.assertRaises(SystemExit):
                    self.console(["", "", "", "", desktop, "", "yes", "", username], self.passwords[:2])
        self.install.assert_not_called()

    def test_text_rejects_invalid_passwords_before_installation(self):
        for desktop in ("i3", "oxwm", "plasma-x11", "none"):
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

    def test_text_live_tiling_sessions_restart_automatically(self):
        self.run.return_value.returncode = 0
        with patch.object(sys, "argv", ["zackinstall"]):
            self.console(["", "", "", "", "3", "", "yes", "", ""], self.passwords)
            self.run.assert_not_called()
            for desktop in ("", "oxwm"):
                self.console(["", "", "", "", desktop, "", "yes", "", ""], self.passwords)
                self.assertEqual([command.args[0] for command in self.run.call_args_list],
                                 [["sync"], ["/sbin/shutdown", "-r", "now"]])
                self.run.reset_mock()


class DesktopSessionTests(unittest.TestCase):
    def setUp(self):
        temp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.target = temp / "target"
        (self.target / "usr/lib").mkdir(parents=True)
        (self.target / "etc/X11").mkdir(parents=True)
        (self.target / "var/lib/lightdm/.config/gtk-3.0").mkdir(parents=True)
        # Staging normally adds compiled files and upstream documentation.
        package = temp / "desktop/oxwm"
        shutil.copytree(Path(core.__file__).with_name("desktop"), package.parent)
        for name in ("oxwm", "oxwm.lua", "LICENSE", "LICENSE.lua"):
            (package / name).write_text(name)
        self.enterContext(patch.multiple(core, TARGET=str(self.target), OXWM=package, __file__=str(temp / "core.py")))
        for name in ("prepare_x11_session", "register_nix_fonts", "run", "link_nix_bins"):
            self.enterContext(patch.object(core, name))
        self.enterContext(patch.object(core.subprocess, "run"))
        self.fetch = self.enterContext(patch.object(core, "fetch_tiling_packages"))

    def test_plasma_defaults_leave_shared_directories_readable(self):
        source = Path(core.__file__).with_name("desktop") / "plasma"
        shared = self.target / "usr/share"
        shared.mkdir()
        shared.chmod(0o755)
        (source / "share").chmod(0o700)
        (source / "config/kdeglobals").chmod(0o600)
        core.copy_plasma_defaults()
        self.assertEqual(shared.stat().st_mode & 0o777, 0o755)
        settings = self.target / "etc/xdg/kdeglobals"
        self.assertEqual(settings.stat().st_mode & 0o777, 0o644)
        self.assertIn("LookAndFeelPackage=org.zackos.orbit.desktop", settings.read_text())

    def check_session(self, desktop, command):
        core.install_wm(desktop, bundled=True)
        self.fetch.assert_not_called()
        session = self.target / "etc/X11/zackos-session"
        self.assertIn("set -- " + command + ";", session.read_text())
        self.assertIn("export XDG_CURRENT_DESKTOP=" + desktop, session.read_text())
        self.assertIn("exec /etc/X11/zackos-session", (self.target / "etc/skel/.xinitrc").read_text())
        self.assertIn("user-session=zackos-" + desktop, (self.target / "etc/lightdm/lightdm.conf").read_text())
        config = self.target / "etc/skel/.config"
        self.assertTrue((config / "kitty/kitty.conf").is_file())
        self.assertTrue((self.target / "etc/skel/.zshrc").is_file())
        return config

    def test_oxwm_installs_its_own_session_and_lua_defaults(self):
        config = self.check_session("oxwm", "/usr/local/bin/oxwm")
        self.assertEqual((self.target / "usr/local/bin/oxwm").stat().st_mode & 0o777, 0o755)
        session = (self.target / "usr/share/xsessions/zackos-oxwm.desktop").read_text()
        self.assertIn("Exec=/usr/local/bin/oxwm", session)
        manual = self.target / "usr/local/share/applications/oxwm-manual.desktop"
        self.assertIn("Exec=kitty -e man oxwm", manual.read_text())
        self.assertTrue((self.target / "usr/local/share/man/man1/oxwm.1").is_file())
        self.assertEqual((config / "oxwm/config.lua").read_bytes(), (core.OXWM / "config.lua").read_bytes())
        self.assertFalse((config / "i3").exists())

    def test_i3_defaults_are_independent_of_oxwm(self):
        config = self.check_session("i3", "i3")
        self.assertTrue((config / "i3/config").is_file())
        self.assertFalse((config / "oxwm").exists())
        self.assertFalse((self.target / "usr/local/bin/oxwm").exists())
        self.assertFalse((self.target / "usr/local/share/applications/oxwm-manual.desktop").exists())

    def test_private_console_umask_does_not_lock_out_the_greeter(self):
        self.addCleanup(os.umask, os.umask(0o077))
        with core.mounted_target("/dev/vda1"):
            self.check_session("oxwm", "/usr/local/bin/oxwm")
        self.assertEqual(os.umask(0o077), 0o077)
        for directory in ("etc/lightdm", "usr/share/xsessions"):
            self.assertEqual((self.target / directory).stat().st_mode & 0o777, 0o755)
        self.assertEqual((self.target / "etc/lightdm/lightdm.conf").stat().st_mode & 0o777, 0o644)

    def test_failed_install_restores_umask_and_unmounts_the_disk(self):
        self.addCleanup(os.umask, os.umask(0o077))
        with self.assertRaises(core.InstallError), core.mounted_target("/dev/vda1"):
            raise core.InstallError("copy failed")
        self.assertEqual(os.umask(0o077), 0o077)
        core.run.assert_called_with(f"umount -lf {self.target}", check=False)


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

    def test_tiling_desktops_share_the_mounted_package_set(self):
        for desktop in ("i3", "oxwm", "none", "plasma-x11"):
            for init in ("sysvinit", "runit"):
                with self.subTest(desktop=desktop, init=init):
                    profile = core.InstallerProfile(desktop=desktop, init=init)
                    self.assertEqual(core.bundled_desktop(profile), desktop in ("i3", "oxwm"))
                    with patch.object(Path, "is_mount", return_value=False):
                        self.assertFalse(core.bundled_desktop(profile))

    def test_oxwm_preflight_stops_before_network_or_disk_writes(self):
        package = self.base / "desktop/oxwm"
        package.mkdir(parents=True)
        login = package.parent / "login"
        login.mkdir()
        (login / "zackos-oxwm.desktop").touch()
        for name in ("LICENSE", "LICENSE.lua", "oxwm.lua", "oxwm.1", "config.lua"):
            (package / name).touch()
        with patch.object(core, "disk_inventory", return_value=[disk()]), \
                patch.object(core, "OXWM", package), patch.object(core, "check_package_cache") as cache, \
                patch.object(core, "partition_disk") as erase:
            with self.assertRaisesRegex(core.InstallError, "package is incomplete"):
                core.check_oxwm()
            (package / "oxwm-manual.desktop").touch()
            binary = package / "oxwm"
            for failure in ("missing", "broken"):
                if failure == "broken":
                    binary.write_text("#!/bin/sh\nexit 1\n")
                    binary.chmod(0o755)
                with self.subTest(failure=failure), self.assertRaisesRegex(core.InstallError, "Cannot start OxWM"):
                    core.full_install(disk()["path"], identity=disk()["identity"],
                                      profile=core.InstallerProfile(desktop="oxwm"))
            binary.write_text('#!/bin/sh\ntest "$1" = --validate && test "$2" -ef "$(dirname "$0")/config.lua"\n')
            core.check_oxwm()
            cache.assert_not_called()
            erase.assert_not_called()

    def test_damaged_musl_media_stops_before_erase(self):
        self.base.mkdir()
        (self.base / "SHA256SUMS").write_text("0" * 64 + "  busybox\n")
        is_dir = Path.is_dir
        with patch.object(core, "disk_inventory", return_value=[disk()]), \
                patch.object(core.os.path, "ismount", return_value=False), \
                patch.object(core, "bios_grub_install"), \
                patch.object(Path, "is_dir", new=lambda p: p != Path("/sys/firmware/efi") and is_dir(p)), \
                patch.object(core.musl, "PAYLOAD", self.base), \
                patch.object(core, "check_package_cache") as cache, \
                patch.object(core, "partition_disk") as erase:
            with self.assertRaisesRegex(core.InstallError, "musl console"):
                core.full_install(disk()["path"], identity=disk()["identity"],
                                  profile=zackinstall.MUSL_CONSOLE, root_password="valid")
            cache.assert_not_called()
            erase.assert_not_called()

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
        # Copying in batches of 100 would split this pair of hard links.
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
        # Each one-byte file still takes up a whole 4 KiB block.
        with self.assertRaises(core.InstallError):
            core.check_capacity({"bytes": 512 * 1024}, bundled=False)
        # Allow room for inodes at the default ext4 ratio.
        with self.assertRaises(core.InstallError):
            core.check_capacity({"bytes": 1024 * 1024}, bundled=False)
        core.check_capacity({"bytes": 4 * 1024 * 1024}, bundled=False)

    def test_capacity_counts_package_files_and_efi_space(self):
        # Skip /dev at the root. A package can have real files in its own dev directory.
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
