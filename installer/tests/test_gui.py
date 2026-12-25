"""Exercise the GTK installer offline with xvfb-run -a python3 tests/test_gui.py."""
from pathlib import Path
import sys
from threading import Event
from types import SimpleNamespace
import time
import unittest
from unittest.mock import call, patch

try:
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, GLib, Gtk
except (ImportError, ValueError):
    Gtk = None

HAS_DISPLAY = Gtk and Gtk.init_check()[0]
if HAS_DISPLAY:
    with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1]), *sys.path]):
        from live import gui


DISK = {"path": "/dev/test", "model": "Test disk", "bytes": 32 << 30,
        "identity": ["0:0", 32 << 30, "test", "1"]}


@unittest.skipUnless(HAS_DISPLAY, "requires GTK 3 and a display")
class GeometryTests(unittest.TestCase):
    def test_centered_wizard_clears_panel_in_either_startup_order(self):
        for width, height in ((640, 480), (800, 540), (800, 600), (1280, 800)):
            for dock in (0, 30):
                with self.subTest(screen=(width, height), panel=dock):
                    monitor = SimpleNamespace(
                        get_workarea=lambda: SimpleNamespace(width=width, height=height-dock),
                        get_geometry=lambda: SimpleNamespace(height=height),
                    )
                    w, h = gui.window_size(monitor)
                    self.assertGreaterEqual((height - h) // 2, 30 + 12)
                    self.assertGreaterEqual((width - w) // 2, 12)
                    if height >= 600:
                        self.assertEqual((w, h), (680, 476))
                    if height == 480:
                        self.assertEqual((w, h), (616, 396))


@unittest.skipUnless(HAS_DISPLAY, "requires GTK 3 and a display")
class WizardTests(unittest.TestCase):
    def setUp(self):
        self.disks = [DISK]
        self.state = {"phase": "ready", "message": "", "step": 0}
        self.jobs = []
        self.rejection = None
        self.lose_reply = False
        self.release = Event()
        service = patch.object(gui, "request", side_effect=self.request)
        requests = service.start()
        self.addCleanup(service.stop)
        self.addCleanup(self.assertNotIn, call("reboot"), requests.call_args_list)
        self.w = gui.Wizard(None)
        self.addCleanup(self.w.worker.shutdown)
        self.addCleanup(self.w.destroy)
        self.addCleanup(self.release.set)
        self.wait_for(lambda: not self.w.polling)
        actions = self.w.pages[0].get_children()[-1].get_children()
        self.welcome = {button.get_accessible().get_name(): button for button in actions}
        secrets = ("user_password", "user_confirm", "root_password", "root_confirm")
        self.secrets = [self.w.fields[key] for key in secrets]

    def request(self, action, **fields):
        if action == "status":
            return self.state.copy()
        if action == "disks":
            return {"disks": self.disks}
        if action == "install":
            self.jobs.append(fields)
            if self.rejection:
                raise ValueError(self.rejection)
            # If the install blocks GTK, this idle callback never runs.
            GLib.idle_add(self.release.set)
            if not self.release.wait(3):
                raise OSError("GTK did not release the pending request")
            self.state.update(phase="working", step=2, message="Copying files", elapsed_seconds=367)
            if self.lose_reply:
                raise ConnectionResetError("Lost install reply")
            return {"started": True}
        raise AssertionError(action)

    def wait_for(self, ready):
        context = GLib.MainContext.default()
        deadline = time.monotonic() + 3
        while not ready():
            self.assertLess(time.monotonic(), deadline, "Timed out waiting for GTK")
            if not context.iteration(False):
                time.sleep(0.001)

    def test_single_window_workflow_keeps_the_erase_confirmation(self):
        self.assertEqual(self.w.step.get_text(), "Step 1 of 4")
        self.assertFalse(self.w.footer.get_visible())
        self.open_destination()
        self.assertEqual(self.w.step.get_text(), "Step 2 of 4")
        self.select_disk()
        self.w.forward.clicked()
        self.assertEqual(self.w.step.get_text(), "Step 3 of 4")
        for entry in self.secrets:
            entry.set_text("test-password")
        self.w.forward.clicked()
        self.assertEqual(self.w.step.get_text(), "Step 4 of 4")
        self.assertIn(DISK["path"], self.w.erase.get_label())
        self.assertFalse(self.w.forward.is_sensitive())
        self.w.erase.set_active(True)
        self.assertTrue(self.w.forward.is_sensitive())
        self.w.back.clicked()
        self.w.forward.clicked()
        self.assertFalse(self.w.erase.get_active())
        self.assertFalse(self.w.forward.is_sensitive())
        self.assertFalse(self.jobs)

    def open_destination(self):
        self.welcome["Install ZackOS"].clicked()
        self.wait_for(self.w.refresh.get_sensitive)
        self.assertEqual(self.w.page, 1)
        self.assertFalse(self.w.forward.is_sensitive())

    def select_disk(self):
        self.w.disklist.select_row(self.w.disklist.get_row_at_index(0))
        self.assertTrue(self.w.forward.is_sensitive())

    def press_key(self, keyval, shift=False):
        display = self.w.get_display()
        event = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
        event.window = self.w.get_window()
        event.set_device(display.get_default_seat().get_keyboard())
        event.keyval = keyval
        if shift:
            event.state = Gdk.ModifierType.SHIFT_MASK
        # GTK entries need the keycode for the current layout too.
        keymap = Gdk.Keymap.get_for_display(display)
        event.hardware_keycode = keymap.get_entries_for_keyval(keyval).keys[0].keycode
        # Let the window handle shortcuts before GTK routes keys to the focused widget.
        self.assertTrue(self.w.emit("key-press-event", event))

    def review(self):
        self.select_disk()
        self.w.forward.clicked()
        for entry in self.secrets:
            self.assertFalse(entry.get_visibility())
            entry.set_text("test-password")
        self.w.forward.clicked()
        self.assertEqual(self.w.page, 3)
        self.w.auto.set_active(False)

    def submit(self):
        self.w.erase.set_active(True)
        self.w.forward.clicked()

    def test_oxwm_selection_is_offline_and_reaches_the_worker(self):
        self.open_destination()
        self.assertEqual(self.w.desktop.get_active_id(), "i3")
        self.w.desktop.set_active_id("plasma-x11")
        self.assertIn("required", self.w.source_hint.get_text())
        self.assertTrue(self.w.desktop.set_active_id("oxwm"))
        for init in ("sysvinit", "runit"):
            self.w.init.set_active_id(init)
            self.assertEqual(self.w.source_hint.get_text(), "No internet connection needed.")
        self.review()
        self.assertFalse(self.jobs)
        self.submit()
        self.wait_for(lambda: bool(self.jobs))
        self.assertEqual(self.jobs[0]["desktop"], "oxwm")

    def test_musl_keeps_desktop_and_restores_glibc_init(self):
        self.open_destination()
        self.assertEqual(self.w.libc.get_active_id(), "glibc")
        self.w.desktop.set_active_id("oxwm")
        self.w.init.set_active_id("sysvinit")
        self.w.libc.set_active_id("musl")
        self.assertTrue(self.w.desktop.get_sensitive())
        self.assertEqual(self.w.desktop.get_active_id(), "oxwm")
        self.assertTrue(self.w.init.get_sensitive())
        self.assertFalse(self.w.init.set_active_id("sysvinit"))
        self.assertEqual(self.w.init.get_active_id(), "busybox")
        self.assertIn("No internet", self.w.source_hint.get_text())
        self.assertIn("sudo", self.w.account_hint.get_text())
        self.w.libc.set_active_id("glibc")
        self.assertEqual(self.w.desktop.get_active_id(), "oxwm")
        self.assertEqual(self.w.init.get_active_id(), "sysvinit")
        self.assertFalse(self.w.init.set_active_id("busybox"))
        self.assertTrue(self.w.init.get_sensitive())
        self.w.desktop.set_active_id("plasma-x11")
        self.w.libc.set_active_id("musl")
        self.assertEqual(self.w.desktop.get_active_id(), "plasma-wayland")
        self.assertFalse(self.w.desktop.set_active_id("plasma-x11"))
        self.w.libc.set_active_id("glibc")
        self.assertEqual(self.w.desktop.get_active_id(), "plasma-x11")
        self.w.libc.set_active_id("musl")
        self.w.desktop.set_active_id("none")
        self.assertNotIn("sudo", self.w.account_hint.get_text())
        self.review()
        summary = [row.get_children()[1].get_text() for row in self.w.summary.get_children()]
        self.assertIn("Console only  ·  BusyBox  ·  musl", summary)
        self.assertFalse(self.w.forward.get_sensitive())
        self.submit()
        self.wait_for(lambda: bool(self.jobs))
        self.assertEqual([self.jobs[0][k] for k in ("libc", "desktop", "init")], ["musl", "none", "busybox"])

    def test_musl_runit_survives_library_switch_and_review(self):
        self.open_destination()
        self.w.init.set_active_id("sysvinit")
        self.w.libc.set_active_id("musl")
        self.assertTrue(self.w.init.set_active_id("runit"))
        self.w.desktop.set_active_id("plasma-wayland")
        self.w.libc.set_active_id("glibc")
        self.assertEqual(self.w.init.get_active_id(), "sysvinit")
        self.w.libc.set_active_id("musl")
        self.assertEqual(self.w.init.get_active_id(), "runit")
        self.assertIn("No internet", self.w.source_hint.get_text())
        self.review()
        summary = [row.get_children()[1].get_text() for row in self.w.summary.get_children()]
        self.assertIn("KDE Plasma Wayland  ·  runit  ·  musl", summary)
        self.submit()
        self.wait_for(lambda: bool(self.jobs))
        self.assertEqual([self.jobs[0][k] for k in ("libc", "desktop", "init")], ["musl", "plasma-wayland", "runit"])

    def test_install_musl_desktop(self):
        self.open_destination()
        self.w.libc.set_active_id("musl")
        self.assertEqual(self.w.desktop.get_active_id(), "i3")
        self.w.desktop.set_active_id("oxwm")
        self.review()
        self.submit()
        self.wait_for(lambda: bool(self.jobs))
        self.assertEqual([self.jobs[0][k] for k in ("libc", "desktop", "init")], ["musl", "oxwm", "busybox"])

    def test_welcome_back_and_try(self):
        self.assertFalse(self.w.footer.get_visible())
        self.open_destination()
        self.w.back.clicked()
        self.assertEqual(self.w.page, 0)
        self.welcome["Try ZackOS"].clicked()
        self.wait_for(lambda: self.w.closed)
        self.assertFalse(self.jobs)

    def test_refresh_requires_same_path_and_identity(self):
        self.open_destination()
        self.select_disk()
        other = dict(DISK, path="/dev/other", identity=["other"])
        self.disks = [other, dict(DISK, identity=DISK["identity"].copy())]
        self.w.refresh.clicked()
        self.wait_for(self.w.refresh.get_sensitive)
        self.assertEqual(self.w.disklist.get_selected_row().disk, DISK)
        self.assertTrue(self.w.forward.is_sensitive())
        replacement = dict(DISK, identity=[*DISK["identity"][:-1], "2"])
        self.disks = [replacement, dict(DISK, path="/dev/moved")]
        self.w.refresh.clicked()
        self.wait_for(self.w.refresh.get_sensitive)
        self.assertIsNone(self.w.disklist.get_selected_row())
        self.assertFalse(self.w.forward.is_sensitive())

    def test_tab_leaves_disk_list_without_changing_selection(self):
        self.disks = [dict(DISK, path="/dev/first", identity=["first"]), DISK,
                      dict(DISK, path="/dev/last", identity=["last"])]
        self.open_destination()
        row = self.w.disklist.get_row_at_index(1)
        self.w.disklist.select_row(row)
        row.grab_focus()
        self.press_key(Gdk.KEY_Tab)
        focus = self.w.get_focus()
        self.assertTrue(focus is self.w.desktop or focus.is_ancestor(self.w.desktop))
        self.assertIs(self.w.disklist.get_selected_row(), row)
        row.grab_focus()
        self.press_key(Gdk.KEY_ISO_Left_Tab, shift=True)
        self.assertIs(self.w.get_focus(), self.w.refresh)
        self.assertIs(self.w.disklist.get_selected_row(), row)
        self.assertEqual(self.w.disk, DISK)

    def test_enter_advances_account_fields_and_validates_before_review(self):
        self.open_destination()
        self.select_disk()
        self.w.forward.clicked()
        fields = self.w.fields
        for entry in self.secrets:
            entry.set_text("test-password")
        fields["user_confirm"].set_text("mismatch")
        for entry in [fields["username"], fields["hostname"], *self.secrets]:
            self.assertIs(self.w.get_focus(), entry)
            self.press_key(Gdk.KEY_Return)
        self.assertEqual(self.w.page, 2)
        self.assertTrue(self.w.errors.get_visible())
        self.assertIs(self.w.get_focus(), fields["user_confirm"])
        fields["user_confirm"].set_text("test-password")
        self.assertFalse(self.w.errors.get_visible())
        for entry in self.secrets[1:]:
            self.assertIs(self.w.get_focus(), entry)
            self.press_key(Gdk.KEY_Return)
        self.assertEqual(self.w.page, 3)
        self.assertFalse(self.w.forward.is_sensitive())
        self.assertFalse(self.jobs)

    def test_invalid_passwords_focus_the_field_and_respect_utf8_byte_limit(self):
        self.open_destination()
        self.select_disk()
        self.w.forward.clicked()
        user, user_confirm, root, root_confirm = self.secrets
        for entry in (user, user_confirm):
            entry.set_text("   ")
        for entry in (root, root_confirm):
            entry.set_text("é" * 256)
        self.w.forward.clicked()
        self.assertEqual(self.w.page, 2)
        self.assertIs(self.w.get_focus(), user)
        self.assertIn("nonblank", self.w.notice.get_text())
        for entry in (user, user_confirm):
            entry.set_text("test-password")
        self.w.forward.clicked()
        self.assertEqual(self.w.page, 2)
        self.assertIs(self.w.get_focus(), root)
        self.assertIn("511 UTF-8 bytes", self.w.notice.get_text())
        for entry in (root, root_confirm):
            entry.set_text("é" * 255 + "a")
        self.w.forward.clicked()
        self.assertEqual(self.w.page, 3)
        self.assertFalse(self.jobs)

    def test_escape_from_review_revokes_erase_confirmation(self):
        self.open_destination()
        self.review()
        self.w.erase.set_active(True)
        self.w.forward.grab_focus()
        self.press_key(Gdk.KEY_Escape)
        self.assertEqual(self.w.page, 2)
        self.assertFalse(self.w.erase.get_active())
        self.assertIs(self.w.get_focus(), self.w.fields["username"])
        self.w.forward.clicked()
        self.assertEqual(self.w.page, 3)
        self.assertFalse(self.w.forward.is_sensitive())
        self.assertFalse(self.jobs)

    def test_erase_confirmation_resets_on_return(self):
        self.open_destination()
        self.review()
        self.assertIsNot(self.w.get_focus(), self.w.erase)
        self.assertIn(DISK["path"], self.w.erase.get_label())
        self.assertFalse(self.w.forward.is_sensitive())
        self.w.erase.set_active(True)
        self.assertTrue(self.w.forward.is_sensitive())
        self.w.back.clicked()
        self.w.forward.clicked()
        self.assertFalse(self.w.erase.get_active())
        self.assertFalse(self.w.forward.is_sensitive())
        self.w.forward.clicked()
        self.assertFalse(self.w.submitting)
        self.assertFalse(self.jobs)

    def test_rejected_install_requires_fresh_confirmation(self):
        self.open_destination()
        self.review()
        self.rejection = "The destination changed"
        self.submit()
        self.wait_for(lambda: not self.w.submitting)
        self.assertEqual(self.w.notice.get_text(), self.rejection)
        self.assertTrue(self.w.back.is_sensitive())
        self.assertFalse(self.w.erase.get_active())
        self.assertFalse(self.w.forward.is_sensitive())

    def test_lost_install_reply_recovers_progress_without_auto_restart(self):
        self.open_destination()
        self.review()
        self.w.auto.set_active(True)
        self.lose_reply = True
        self.submit()
        self.wait_for(lambda: self.w.phase == "working" and not self.w.polling)
        self.assertEqual(self.w.page, 4)
        self.assertFalse(self.w.errors.get_visible())
        for entry in self.secrets:
            self.assertEqual(entry.get_text(), "")
        self.state.update(phase="done")
        self.w.tick()
        self.wait_for(lambda: self.w.phase == "done")
        self.assertEqual(len(self.jobs), 1)
        self.assertIsNone(self.w.auto_at)
        self.assertFalse(self.w.countdown.get_visible())

    def test_pending_submit_is_responsive_and_starts_once(self):
        self.open_destination()
        self.review()
        self.submit()
        self.assertFalse(self.w.forward.is_sensitive())
        self.assertFalse(self.w.back.is_sensitive())
        self.press_key(Gdk.KEY_Escape)
        self.assertTrue(self.w.submitting)
        self.assertEqual(self.w.page, 3)
        self.assertTrue(self.w.erase.get_active())
        self.w.forward.clicked()
        self.w.back.clicked()
        self.assertEqual(self.w.page, 3)
        self.wait_for(lambda: self.w.phase == "working" and not self.w.polling)
        self.assertEqual(len(self.jobs), 1)
        self.assertEqual(self.jobs[0]["disk"], DISK["path"])
        self.assertEqual(self.jobs[0]["identity"], DISK["identity"])
        self.assertTrue(self.jobs[0]["erase"])
        for entry in self.secrets:
            self.assertEqual(entry.get_text(), "")
        self.assertEqual(self.w.meter.get_fraction(), 2 / 5)
        self.assertEqual(self.w.stage.get_text(), "Stage 3 of 5")
        self.assertEqual(self.w.elapsed.get_text(), "Elapsed 06:07")
        self.assertEqual(self.w.activity.get_text(), "Copying files")
        self.state.update(phase="done")
        self.w.tick()
        self.wait_for(lambda: self.w.phase == "done")
        self.assertTrue(self.w.forward.get_visible())
        self.assertFalse(self.w.countdown.get_visible())
        self.assertIsNone(self.w.auto_at)

    def test_escape_cancels_automatic_restart_and_keeps_result_open(self):
        self.open_destination()
        self.review()
        self.w.auto.set_active(True)
        self.submit()
        self.wait_for(lambda: self.w.phase == "working" and not self.w.polling)
        self.state.update(phase="done")
        self.w.tick()
        self.wait_for(lambda: self.w.phase == "done")
        deadline = self.w.auto_at
        self.assertIsNotNone(deadline)
        self.assertTrue(self.w.countdown.get_visible())
        self.w.forward.grab_focus()
        self.press_key(Gdk.KEY_Escape)
        self.assertIsNone(self.w.auto_at)
        self.assertEqual(self.w.countdown.get_text(), "Automatic restart canceled.")
        self.assertIs(self.w.get_focus(), self.w.back)
        with patch.object(gui.time, "monotonic", return_value=deadline + 1):
            self.w.tick()
        self.assertEqual(self.w.page, 4)
        self.assertFalse(self.w.closed)
        self.assertTrue(self.w.forward.is_sensitive())

    def test_failed_install_can_retry_despite_stale_status(self):
        self.state.update(phase="failed", message="Could not copy files")
        self.w.poll()
        self.wait_for(lambda: self.w.phase == "failed")
        self.assertEqual(self.w.activity.get_text(), self.state["message"])
        self.w.forward.clicked()
        self.wait_for(self.w.refresh.get_sensitive)
        self.w.poll()
        self.wait_for(lambda: not self.w.polling)
        self.assertEqual(self.w.page, 1)
        self.assertFalse(self.w.forward.is_sensitive())
        self.review()
        self.submit()
        self.wait_for(lambda: self.w.phase == "working" and not self.w.polling)
        self.assertEqual(len(self.jobs), 1)


if __name__ == "__main__":
    unittest.main()
