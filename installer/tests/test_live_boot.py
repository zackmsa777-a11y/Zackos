"""Exercise the live init with fake block devices and no privileged operations."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


INSTALLER = Path(__file__).resolve().parents[1]
INIT = INSTALLER.parent / "system/live/zack-live-init.sh"
MENU = INSTALLER / "branding/live.cfg"


class LiveBootTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for directory in ("bin", "sys/class/block", "dev", "proc", "newroot/etc", "mnt/cdrom", "mnt/persist"):
            (self.root / directory).mkdir(parents=True)
        for name in ("cat", "mkdir", "sed", "touch"):
            (self.root / "bin" / name).symlink_to(shutil.which(name))
        for dev in ("sr0", "nvme0n1", "nvme0n1p1", "loop0"):
            (self.root / "sys/class/block" / dev).mkdir()
            (self.root / "dev" / dev).touch()
        (self.root / "mnt/cdrom/squash.img").touch()
        (self.root / "mnt/cdrom/desktop.img").touch()
        self.marker = self.root / "mnt/persist/persistence.conf"
        self.fstab = self.root / "newroot/etc/fstab"
        self.fstab.write_text("UUID=abc / ext4 defaults 0 1\n/dev/sda /data ext4 defaults 0 2\n")
        self.inittab = self.root / "newroot/etc/inittab"
        self.inittab.write_text("1:2345:respawn:login\nzlp:2345:wait:old-session\n")

    def boot(self, entry="live", media="iso9660 -o ro ./dev/sr0", desktop=True):
        stanza = MENU.read_text().split(f"--id={entry} {{", 1)[1].split("}", 1)[0]
        cmdline = next(line for line in stanza.splitlines() if line.strip().startswith("linux "))
        (self.root / "proc/cmdline").write_text(cmdline)
        # Relocate the initramfs into the fixture and allow only the four
        # programs above. Never invoke the host mount, blkid or switch_root.
        script = re.sub(r"(?<![\w/])/(dev|proc|sys|mnt|newroot|zackinstaller)\b", r"./\1", INIT.read_text())
        script = re.sub(r"(?m)^export PATH=.*", "export PATH=./bin", script)
        script = script.replace('[ -b "$dev" ]', '[ -f "$dev" ]')
        script = script.replace("exec /bin/sh", "exit 1").replace("exec switch_root", "echo switch_root")
        mocks = """
mount() {
    echo "mount $*"
    case "$*" in
        *" ./mnt/cdrom") [ "$*" = "-t $MEDIA ./mnt/cdrom" ] ;;
        *" ./mnt/desktop")
            [ "$DESKTOP" = yes ] || return 1
            mkdir -p ./mnt/desktop/usr/local/share/zackos-media
            touch ./mnt/desktop/usr/local/share/zackos-media/profile ;;
    esac
}
umount() { echo "umount $*"; }
sleep() { touch ./dev/sr0; }
blkid() { [ "$5" = ./dev/nvme0n1p1 ] && echo ZACKPERSIST; }
"""
        result = subprocess.run(["/bin/sh"], input=mocks + script, cwd=self.root, capture_output=True,
                                env={"MEDIA": media, "DESKTOP": "yes" if desktop else "no"},
                                text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("switch_root ./newroot /sbin/init", result.stdout)
        self.assertNotIn("./dev/loop0", result.stdout)
        return result.stdout

    def test_live_machine_name_replaces_only_build_default(self):
        hostname = self.root / "newroot/etc/hostname"
        hosts = self.root / "newroot/etc/hosts"
        hostname.write_text("lfs\n")
        hosts.write_text("127.0.0.1 localhost\n")
        self.boot()
        self.assertEqual(hostname.read_text(), "zackos-live\n")
        self.assertEqual(hosts.read_text(), "127.0.0.1 localhost\n127.0.1.1 zackos-live\n")
        hostname.write_text("my-live-usb\n")
        self.boot()
        self.assertEqual(hostname.read_text(), "my-live-usb\n")
        self.assertEqual(hosts.read_text().count("zackos-live"), 1)

    def test_saved_machine_name_is_preserved_even_if_named_lfs(self):
        self.marker.touch()
        saved = self.root / "mnt/persist/upper/etc"
        saved.mkdir(parents=True)
        (saved / "hostname").write_text("lfs\n")
        hostname = self.root / "newroot/etc/hostname"
        hostname.write_text("lfs\n")
        self.boot()
        self.assertEqual(hostname.read_text(), "lfs\n")
        self.assertFalse((self.root / "newroot/etc/hosts").exists())

    def test_nvme_persistence_requires_opt_in(self):
        self.assertNotIn("-o rw", self.boot())
        self.marker.touch()
        log = self.boot()
        self.assertIn("-o ro,noload ./dev/nvme0n1p1 ./mnt/persist", log)
        self.assertIn("-o rw ./dev/nvme0n1p1 ./mnt/persist", log)
        self.assertEqual(self.inittab.read_text().count("zlp:"), 1)
        self.assertEqual(self.fstab.read_text(), "overlay / overlay defaults 0 0\n/dev/sda /data ext4 defaults 0 2\n")

    def test_nvme_boot_medium(self):
        self.marker.touch()
        log = self.boot(media="ext4 -o ro,noload ./dev/nvme0n1p1")
        self.assertIn("Boot media: ./dev/nvme0n1p1", log)
        self.assertNotIn("./mnt/persist", log)

    def test_delayed_optical_drive(self):
        (self.root / "dev/sr0").unlink()
        self.assertIn("Boot media: ./dev/sr0", self.boot())

    def test_compatibility_ignores_persistence(self):
        self.marker.touch()
        self.assertNotIn("./mnt/persist", self.boot("compat"))
        self.assertNotIn("zlp:", self.inittab.read_text())

    def test_corrupt_desktop_falls_back_to_console(self):
        self.assertIn("lowerdir=./mnt/squash,", self.boot(desktop=False))
        self.assertEqual(self.inittab.read_text(), "1:2345:respawn:login\n")


if __name__ == "__main__":
    unittest.main()
