"""Check VM setup, serial replies and screenshots without booting a guest."""
import importlib.util
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

try:
    from PIL import Image
except ImportError:
    Image = None

if Image is not None:
    script = Path(__file__).resolve().parents[1] / "test-vm-install.py"
    spec = importlib.util.spec_from_file_location("vm_install", script)
    vm_install = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(vm_install)
    spec = importlib.util.spec_from_file_location("plasma_install", script.with_name("test-plasma-install.py"))
    plasma_install = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plasma_install)


@unittest.skipUnless(Image, "requires Pillow")
class SerialTests(unittest.TestCase):
    def test_service_logs_can_interrupt_the_reply_but_both_results_must_be_zero(self):
        disk = Mock(spec=vm_install.Serial)
        disk.expect.return_value = (b"assword:", "")
        disk.until.return_value = "0\nclient connected from 448[0:0]\n1 client rule loaded\n\nZAUTH=0"
        vm_install.password_check(disk, "sudo id -u", "example")
        for result in ("1000\nZAUTH=0", "0\nZAUTH=1", "0\nZAUTH=01", "ZAUTH=0", "ZAUTH=0\n0"):
            with self.subTest(result=result), self.assertRaisesRegex(RuntimeError, "root UID"):
                disk.until.return_value = result
                vm_install.password_check(disk, "sudo id -u", "example")


@unittest.skipUnless(Image, "requires Pillow")
class FirmwareTests(unittest.TestCase):
    def test_moved_disk_uses_the_new_motherboards_own_boot_order(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict("os.environ", OVMF_DIR=folder), \
                patch.object(vm_install, "call"), patch.object(vm_install.subprocess, "Popen") as launch:
            root = Path(folder)
            template = root / "OVMF_VARS_4M.fd"
            template.write_bytes(b"default")
            options = SimpleNamespace(firmware="uefi", video="virtio", move_to_sata=True, accel="tcg")
            vm = vm_install.Qemu(root, options)
            self.addCleanup(vm.close)

            def start(*args, **kwargs):
                vm.serial.touch()
                return Mock(**{"poll.return_value": None})

            launch.side_effect = start

            def boot(iso=None):
                vm.boot(iso)
                args = launch.call_args.args[0]
                drive = next(arg for arg in args if arg.startswith("if=pflash,unit=1,"))
                return Path(drive.split("file=", 1)[1])

            original = boot(root / "installer.iso")
            original.write_bytes(b"PC boot order")
            moved = boot()
            self.assertNotEqual(moved, original)
            self.assertEqual(moved.read_bytes(), b"default")
            moved.write_bytes(b"Q35 boot order")
            self.assertEqual(boot().read_bytes(), b"Q35 boot order")
            self.assertEqual(original.read_bytes(), b"PC boot order")
            self.assertEqual(template.read_bytes(), b"default")


@unittest.skipUnless(Image, "requires Pillow")
class CaptureRenderedTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.vm = Mock(spec=vm_install.Qemu, work=Path(folder.name))
        self.output = self.vm.work / "installer.png"
        self.minimum = {"#f7f8f3": 500, "#1b372f": 400}
        self.blank = Image.new("RGB", (50, 20))
        self.ready = Image.new("RGB", self.blank.size, "#f7f8f3")
        # The display rounds red up by two, within the allowed color tolerance.
        self.ready.paste("#1d372f", (0, 0, 20, 20))

    def capture(self, frames, timeout=5):
        samples = iter(frames)
        self.vm.screen.side_effect = lambda path: next(samples).save(path)
        with patch.object(vm_install, "time") as clock:
            clock.monotonic.return_value = 0

            def advance(seconds):
                clock.monotonic.return_value += seconds

            clock.sleep.side_effect = advance
            vm_install.capture_rendered(self.vm, self.output, self.minimum, timeout=timeout)
        self.assertEqual(self.vm.screen.call_count, len(frames))
        with Image.open(self.output) as saved:
            self.assertEqual(saved.size, frames[-1].size)
            self.assertEqual(saved.tobytes(), frames[-1].tobytes())

    def test_boot_splash_requires_the_mark_and_letters(self):
        background = Image.new("RGB", self.blank.size, "#10191c")
        mark = background.copy()
        mark.paste("#d8ff62", (10, 6, 17, 13))
        complete = mark.copy()
        complete.paste("#f4f6ec", (19, 8, 40, 10))
        frames = iter([self.blank, background, mark, complete])
        self.vm.screen.side_effect = lambda path: next(frames).save(path)
        done = Mock()
        done.is_set.return_value = False
        vm_install.capture_boot(self.vm, self.output, done)
        self.assertEqual(self.vm.screen.call_count, 4)
        with Image.open(self.output) as saved:
            self.assertEqual(saved.tobytes(), complete.tobytes())

    def test_ignores_blank_frames_and_saves_the_latest_settled_frame(self):
        cursor = self.ready.copy()
        cursor.putpixel((49, 19), (0, 0, 0))
        self.capture([self.blank, self.blank, self.ready, cursor])

    def test_missing_one_required_pixel_restarts_settling(self):
        incomplete = self.ready.copy()
        incomplete.putpixel((0, 0), (30, 55, 47))  # Red is now three above target.
        self.capture([self.ready, incomplete, self.ready, self.ready])

    def test_matching_colors_do_not_suffice_while_the_window_moves(self):
        moved = self.ready.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        self.capture([self.ready, moved, self.ready, self.ready])

    def test_plasma_first_login_waits_for_both_ends_of_the_panel(self):
        self.vm.options = Mock(accel="tcg")
        desktop = Image.new("RGB", (320, 240), "#303438")
        left = desktop.copy()
        left.paste("#d8ff62", (0, 210, 50, 240))
        full = left.copy()
        full.paste("#f4f6ec", (270, 210, 320, 240))
        frames = iter([desktop, left, left, full, full])
        self.vm.screen.side_effect = lambda path: next(frames).save(path)
        with patch.object(plasma_install, "time") as clock:
            # A cold start under software emulation can take several minutes.
            clock.monotonic.side_effect = [0, 1, 160, 210, 300, 303]
            frame = plasma_install.capture_wallpaper(self.vm, self.output)
        self.assertEqual(self.vm.screen.call_count, 5)
        self.assertEqual(frame.tobytes(), full.tobytes())

    def test_plasma_ignores_notifications_and_a_partially_drawn_menu(self):
        self.vm.options = Mock(accel="tcg")
        desktop = Image.new("RGB", (640, 480), "#303438")
        notice = desktop.copy()
        notice.paste("#ffffff", (0, 0, 280, 100))
        opening = desktop.copy()
        opening.paste("#405569", (0, 340, 300, 450))
        menu = desktop.copy()
        menu.paste("#405569", (0, 180, 300, 450))
        frames = iter([notice, notice, opening, menu, menu])
        self.vm.screen.side_effect = lambda path: next(frames).save(path)
        with patch.object(plasma_install, "time") as clock:
            clock.monotonic.side_effect = [0, 1, 3, 12, 22, 23]
            plasma_install.capture_launcher(self.vm, desktop, self.output)
        self.assertEqual(self.vm.screen.call_count, 5)
        with Image.open(self.output) as saved:
            self.assertEqual(saved.tobytes(), menu.tobytes())

    def test_blank_display_saves_only_the_diagnostic_frame(self):
        with self.assertRaises(TimeoutError) as error:
            self.capture([self.blank] * 5, timeout=1)
        self.assertEqual(self.vm.screen.call_count, 5)
        self.assertIn(self.output.name, str(error.exception))
        self.assertIn(str(self.minimum), str(error.exception))
        self.assertFalse(self.output.exists())
        diagnostic = self.output.with_name("installer-timeout.png")
        self.assertIn(str(diagnostic), str(error.exception))
        with Image.open(diagnostic) as image:
            self.assertEqual(image.tobytes(), self.blank.tobytes())


if __name__ == "__main__":
    unittest.main()
