"""Exercise installed boot menus in a temporary target without running commands."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import core


class RecoveryMenuTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.sulogin = self.root / "usr/sbin/sulogin"
        self.sulogin.parent.mkdir(parents=True)
        (self.root / "sbin").symlink_to("usr/sbin")
        self.nix_tool = self.root / "nix/store/test-util-linux-2.41-login/bin/sulogin"
        (self.root / "boot").mkdir()
        (self.root / "boot/vmlinuz-test").touch()
        self.enterContext(patch.object(core, "TARGET", str(self.root)))
        self.enterContext(patch.object(core, "log"))
        self.enterContext(patch.object(core, "run"))
        ids = {"UUID": "abcd-1234", "PARTUUID": "beef-01"}
        self.enterContext(patch.object(core, "block_id", side_effect=lambda part, field: ids[field]))

    def add_nix_sulogin(self, mode=0o755):
        self.nix_tool.parent.mkdir(parents=True)
        self.nix_tool.touch(mode=mode)

    def assert_menu(self, *, recovery, graphical=False, musl=False):
        core.write_grub_cfg("test-partition")
        lines = (self.root / "boot/grub/grub.cfg").read_text().splitlines()
        self.assertIn("set default=0", lines)
        kernel = "linux /boot/vmlinuz-test $zack_video root=PARTUUID=beef-01 ro"
        expected = ['menuentry "Start ZackOS" {']
        normal = kernel
        if graphical:
            expected.append("set gfxpayload=keep")
        if graphical and not musl:
            normal += " quiet loglevel=3 init=/usr/local/lib/zackos-installer/boot/installed-init"
        expected.extend([normal + " console=tty0 console=ttyS0,115200", "}"])
        if recovery:
            expected.extend(['menuentry "Recovery shell" {',
                             kernel + " single console=ttyS0,115200 console=tty0", "}"])
        prefixes = ("menuentry ", "set gfxpayload=", "linux ", "}")
        self.assertEqual([line.strip() for line in lines if line.strip().startswith(prefixes)], expected)

    def test_missing_sulogin_leaves_only_normal_boot(self):
        core.install_init("sysvinit")
        self.assertFalse(self.sulogin.is_symlink())
        self.assert_menu(recovery=False)

    def test_musl_desktops_keep_the_framebuffer_and_boot_busybox(self):
        (self.root / "lib").mkdir()
        (self.root / "lib/ld-musl-x86_64.so.1").symlink_to("libc.so")
        self.assert_menu(recovery=False, musl=True)
        for name in ("etc/lightdm/lightdm.conf", "etc/sddm.conf"):
            with self.subTest(display_manager=name):
                config = self.root / name
                config.parent.mkdir(parents=True, exist_ok=True)
                config.touch()
                self.assert_menu(recovery=False, graphical=True, musl=True)
                config.unlink()

    def test_existing_system_sulogin_takes_precedence_over_nix(self):
        self.sulogin.touch(mode=0o755)
        self.add_nix_sulogin()
        core.install_init("sysvinit")
        self.assertFalse(self.sulogin.is_symlink())
        self.assert_menu(recovery=True)

    def test_non_executable_system_file_does_not_offer_recovery(self):
        self.sulogin.touch(mode=0o644)
        core.install_init("sysvinit")
        self.assert_menu(recovery=False)

    def test_dangling_system_link_is_preserved_without_advertising_recovery(self):
        self.sulogin.symlink_to("missing")
        self.add_nix_sulogin()
        core.install_init("sysvinit")
        self.assertEqual(self.sulogin.readlink(), Path("missing"))
        self.assert_menu(recovery=False)

    def test_bundled_runit_links_nix_sulogin_and_keeps_graphical_default(self):
        self.add_nix_sulogin()
        lightdm = self.root / "etc/lightdm/lightdm.conf"
        lightdm.parent.mkdir(parents=True)
        lightdm.touch()
        runit = self.root / "usr/local/bin/runit"
        runit.parent.mkdir(parents=True)
        runit.touch(mode=0o755)
        with patch.object(core, "link_nix_bins"):
            core.install_init("runit", bundled=True)
        self.assertFalse(self.sulogin.readlink().is_absolute())
        self.assertEqual((self.root / "sbin/sulogin").resolve(strict=True), self.nix_tool)
        self.assert_menu(recovery=True, graphical=True)

    def test_non_executable_and_symlinked_nix_candidates_are_skipped(self):
        self.add_nix_sulogin(mode=0o644)
        link = self.root / "nix/store/other-util-linux-2.40-login/bin/sulogin"
        link.parent.mkdir(parents=True)
        (self.root / "other").touch(mode=0o755)
        link.symlink_to(self.root / "other")
        core.install_init("sysvinit")
        self.assertFalse(self.sulogin.is_symlink())
        self.assert_menu(recovery=False)


if __name__ == "__main__":
    unittest.main()
