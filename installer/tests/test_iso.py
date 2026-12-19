"""Offline installer payload and remaster preflight checks, without root."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


INSTALLER = Path(__file__).resolve().parents[1]


class MediaTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)

    def package(self, *, fail=False):
        src = self.work / "source tree"
        if not src.exists():
            ignore = shutil.ignore_patterns("__pycache__", "*.pyc", "*.iso*", "*.img",
                                            "*.qcow2", "*.tar.*", "tests")
            shutil.copytree(INSTALLER, src, symlinks=True, ignore=ignore)
        # Exercise staging without Zig, downloads or the static graphics toolchain.
        oxwm = src / "oxwm/package.sh"
        oxwm.write_text('#!/bin/sh\necho window-manager > "$1/oxwm"\n')
        builder = src / "boot/build-splash.sh"
        builder.write_text('#!/bin/sh\necho splash > "$1"\n' + ("exit 1\n" if fail else ""))
        for name in ("desktop/panel/__pycache__/cache", "desktop/panel/main.pyc",
                     "branding/.cache/test", "branding/grub/theme.txt~", "desktop/i3.conf.bak"):
            path = src / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("temporary")
        return subprocess.run([src / "package-installer.sh", "media/payload"], cwd=self.work,
                              text=True, capture_output=True, timeout=10)

    def test_offline_build_rejects_missing_or_corrupt_oxwm_source(self):
        cache = self.work / "empty cache"
        command = [INSTALLER / "oxwm/package.sh", "--fetch"]
        env = dict(os.environ, ZACKOS_OXWM_CACHE=str(cache), ZACKOS_OFFLINE="1", LC_ALL="C")
        missing = subprocess.run(command, env=env, text=True, capture_output=True, timeout=5)
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("Missing", missing.stderr)
        archive = cache / "oxwm-0.14.0.tar.gz"
        archive.write_bytes(b"not an OxWM source archive")
        invalid = subprocess.run(command, env=env, text=True, capture_output=True, timeout=5)
        self.assertNotEqual(invalid.returncode, 0)
        self.assertIn("FAILED", invalid.stdout)
        self.assertEqual(archive.read_bytes(), b"not an OxWM source archive")

    def test_payload_is_clean_and_readable(self):
        result = self.package()
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = self.work / "media/payload"
        for path in payload.rglob("*"):
            self.assertFalse(path.is_symlink(), path)
            self.assertNotIn("__pycache__", path.parts)
            self.assertNotIn(".cache", path.parts)
            self.assertFalse(path.name.endswith((".pyc", "~", ".bak", "render-artwork.py")), path)
            executable = path.is_dir() or path.parent.name == "boot" or path.name in {
                "zackinstall", "zackos-display", "zackos-power", "oxwm"}
            self.assertEqual(path.stat().st_mode & 0o777, 0o755 if executable else 0o644, path)
        providers = [p.relative_to(INSTALLER) for p in (INSTALLER / "providers").glob("*.py")]
        for name in ("zackinstall", "zackinstall.py", "accounts.py", "core.py", *providers,
                     "live/backend.py", "live/session.py", "live/gui.py", "desktop/panel/main.py",
                     "branding/grub/theme.txt", "branding/grub/flat_c.png", "desktop/panel/volume.conf",
                     "desktop/i3.conf", "desktop/oxwm/config.lua", "desktop/oxwm/oxwm.1",
                     "desktop/oxwm/oxwm-manual.desktop", "desktop/login/zackos-oxwm.desktop",
                     "desktop/login/avatar.png", "desktop/plasma/share/konsole/ZackOS Orbit.profile"):
            self.assertEqual((payload / name).read_bytes(), (INSTALLER / name).read_bytes())
        wallpaper, = payload.glob("desktop/plasma/share/wallpapers/*/contents/images/*.png")
        self.assertEqual(wallpaper.read_bytes(), (payload / "desktop/orbit.png").read_bytes())
        self.assertEqual((payload / "desktop/oxwm/oxwm").read_text(), "window-manager\n")
        self.assertEqual((payload / "boot/zack-splash").read_text(), "splash\n")

    def test_staged_installer_imports(self):
        result = self.package()
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = self.work / "media/payload"
        self.assertIn('exec python3 /usr/local/lib/zackos-installer/zackinstall.py "$@"',
                      (payload / "zackinstall").read_text().splitlines())
        # A fresh interpreter excludes the checkout, PYTHONPATH and modules
        # already imported by other tests. Leave all entry points unstarted.
        check = """
from importlib import import_module
from pathlib import Path
import sys

payload = Path.cwd()
sys.path.insert(0, str(payload))
import zackinstall
from live import backend, session

for path in (payload / "providers").glob("*.py"):
    if path.stem != "__init__":
        import_module("providers." + path.stem)
for name in ("accounts", "core", "providers", "providers.profile", "providers.registry",
             "zackinstall", "live.backend", "live.session"):
    Path(sys.modules[name].__file__).resolve().relative_to(payload)
"""
        result = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", check],
                                cwd=payload, text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_failed_build_and_stale_destination(self):
        self.assertNotEqual(self.package(fail=True).returncode, 0)
        self.assertEqual(list((self.work / "media").iterdir()), [])
        dst = self.work / "media/payload"
        dst.mkdir()
        (dst / "keep").write_text("untouched")
        result = self.package()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(list(dst.iterdir()), [dst / "keep"])
        self.assertEqual((dst / "keep").read_text(), "untouched")

    def test_reject_bad_inputs_before_build(self):
        base = self.work / "base.iso"
        base.write_bytes(b"original")
        (self.work / "link.iso").symlink_to("absent.iso")
        for args, options, error in (
            (["base.iso"], {}, "new output"),
            (["link.iso"], {}, "new output"),
            (["new.iso", "missing.img"], {}, "desktop image"),
            (["new.iso"], {"ZACKOS_KERNEL_BUNDLE": "missing.tar.gz"}, "kernel bundle"),
            (["new.iso"], {"ZACKOS_ZSTD_LEVEL": "23"}, "ZACKOS_ZSTD_LEVEL"),
        ):
            with self.subTest(args=args, options=options):
                result = subprocess.run(
                    [INSTALLER / "remaster-iso.sh", base, *args], cwd=self.work,
                    env={**os.environ, "ZACKOS_KERNEL_BUNDLE": "", **options},
                    text=True, capture_output=True, timeout=5)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(error, result.stderr)
        self.assertEqual(base.read_bytes(), b"original")
        self.assertEqual(sorted(p.name for p in self.work.iterdir()), ["base.iso", "link.iso"])


if __name__ == "__main__":
    unittest.main()
