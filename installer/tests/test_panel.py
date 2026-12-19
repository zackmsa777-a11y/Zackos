"""Run with xvfb-run -a python3 tests/test_panel.py and the desktop GTK dependencies."""
from importlib.util import find_spec
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree
import os
import shutil
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

DESKTOP = Path(__file__).resolve().parents[1] / "desktop"
HAS_PANEL = all(find_spec(name) for name in ("gi", "cairo", "Xlib", "i3ipc"))
if HAS_PANEL:
    with patch.object(sys, "path", [str(DESKTOP / "panel"), *sys.path]):
        from main import DesktopPanel, Gdk, Gio, GLib, Gtk, Launcher, SystemStats
        from launcher import MENU_CHROME, ROW_HEIGHT
        from panelbar import HEIGHT, Panel, Workspaces


class ConfigTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("i3"), "requires i3")
    def test_i3_syntax(self):
        subprocess.run(["i3", "-C", "-c", DESKTOP / "i3.conf"], check=True)


@unittest.skipUnless(HAS_PANEL, "requires the i3 panel dependencies")
class PanelTests(unittest.TestCase):
    def test_cpu_excludes_guest_ticks_and_memory_is_optional(self):
        stats = SystemStats()
        samples = [StringIO("cpu 2 0 1 7 0 0 0 0 5 1\n"),
                   StringIO("cpu 5 1 2 12 0 0 0 0 7 3\n"),
                   StringIO("MemTotal: 4194304 kB\nMemFree: 0 kB\nMemAvailable: 1048576 kB\n")]
        with patch.object(Path, "open", side_effect=samples):
            self.assertEqual(stats.read(include_memory=False), (0, None))
            self.assertEqual(stats.read(), (0.5, 3.0))

    def test_compact_panel_skips_procfs(self):
        bar = SimpleNamespace(chart=None, mem=None, update_stats=Mock())
        panel = SimpleNamespace(stats=Mock(), panels={"screen": bar})
        DesktopPanel.update_stats(panel)
        panel.stats.read.assert_not_called()
        bar.update_stats.assert_called_once_with(None, None)

    def test_background_changes_only_when_requested(self):
        panel = Mock()
        screen = panel.x11.screen.return_value
        screen.default_colormap.alloc_named_color.return_value.pixel = 0x303438
        command = Mock()
        for argv in (["zackos-panel"], ["zackos-panel", "launcher"]):
            command.get_arguments.return_value = argv
            self.assertEqual(DesktopPanel.do_command_line(panel, command), 0)
        screen.root.change_attributes.assert_not_called()
        command.get_arguments.return_value = ["zackos-panel", "background", "#303438"]
        self.assertEqual(DesktopPanel.do_command_line(panel, command), 0)
        screen.default_colormap.alloc_named_color.assert_called_once_with("#303438")
        screen.root.change_attributes.assert_called_once_with(background_pixel=0x303438)
        screen.root.clear_area.assert_called_once()
        panel.x11.flush.assert_called_once()
        screen.default_colormap.alloc_named_color.return_value = None
        command.get_arguments.return_value[-1] = "invalid"
        self.assertEqual(DesktopPanel.do_command_line(panel, command), 2)
        screen.root.clear_area.assert_called_once()

    def test_missing_mixer_needs_no_helper(self):
        panel = Mock()
        with patch.object(Path, "glob", return_value=iter(())), patch.object(Gio.Subprocess, "new") as new:
            DesktopPanel.watch_volume(panel)
        new.assert_not_called()

    def test_mixer_updates_only_on_changes_and_clears_at_eof(self):
        stream = Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(
            b"Vol 42%\nVol 42%\nMuted\nVol 64%\n"))
        loop = GLib.MainLoop()
        updates = []
        panel = SimpleNamespace(volume="", stopping=Mock())
        panel.stopping.is_set.return_value = False

        def notify():
            updates.append(panel.volume)
            if not panel.volume:
                loop.quit()

        panel.update_status = notify
        panel.volume_changed = lambda source, result: DesktopPanel.volume_changed(panel, source, result)
        with patch.object(Path, "glob", return_value=iter(["controlC0"])), patch.object(Gio.Subprocess, "new") as new:
            new.return_value.get_stdout_pipe.return_value = stream
            DesktopPanel.watch_volume(panel)
            new.assert_called_once()
            timeout = GLib.timeout_source_new(2000)
            timeout.set_callback(lambda *_: loop.quit())
            timeout.attach()
            try:
                loop.run()
            finally:
                timeout.destroy()
        self.assertEqual(updates, ["Vol 42%", "Muted", "Vol 64%", ""])

    def test_power_menu_labels(self):
        cases = (
            (True, True, 800, "R Restart P Power off E Reload desktop Esc Cancel"),
            (False, False, 800, "R Restart P Power off E Log out Esc Cancel"),
            (False, True, 800, "L Lock R Restart P Power off E Log out Esc Cancel"),
            (False, True, 480, "L Lock R Restart P Off E Exit Esc"),
        )
        for live, configured, width, expected in cases:
            with self.subTest(live=live, configured=configured, width=width):
                bar = SimpleNamespace(bounds=(0, 0, width, 600), mode=Mock(), stack=Mock())
                with patch("panelbar.LIVE", live), patch.object(Path, "is_file", return_value=configured):
                    Panel.set_mode(bar, "power")
                bar.stack.set_visible_child_name.assert_called_once_with("mode")
                markup = bar.mode.set_markup.call_args.args[0]
                menu = ElementTree.fromstring(f"<menu>{markup}</menu>")
                self.assertEqual("".join(menu.itertext()).split(), expected.split())

    def test_stale_title_after_focus_switch_is_ignored(self):
        panel = SimpleNamespace(focused_window=42, focused_panel=Mock())
        DesktopPanel.set_window_title(panel, 41, "Previous document")
        DesktopPanel.set_window_title(panel, 42, "Current document")
        panel.focused_panel.set_focus_title.assert_called_once_with("Current document")


def app(name, visible=True):
    return SimpleNamespace(get_id=lambda: name.casefold() + ".desktop", get_name=lambda: name,
                           get_icon=lambda: None, get_description=lambda: "Terminal emulator",
                           get_executable=lambda: name, should_show=lambda: visible)


@unittest.skipUnless(HAS_PANEL and Gdk.Display.get_default(), "requires GTK on an X11 display")
class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.menu = Launcher()
        self.addCleanup(self.menu.destroy)
        self.apps = [app("kitty"), app("UXTerm"), app("XTerm"), app("Hidden", False)]
        provider = patch.object(Gio.AppInfo, "get_all", return_value=self.apps)
        self.lookup = provider.start()
        self.addCleanup(provider.stop)
        self.menu.filter()

    def test_oxwm_menu_needs_no_i3_panel_or_socket(self):
        monitor = self.menu.get_display().get_primary_monitor().get_geometry()
        standalone = SimpleNamespace(menu_only=True, activate=Mock(), toggle_launcher=Mock())
        DesktopPanel.toggle_focused(standalone)
        standalone.toggle_launcher.assert_called_once_with(None)
        self.menu.open_menu(None)
        self.assertTrue(self.menu.opened)
        self.assertEqual(self.menu.get_position()[0], monitor.x + monitor.width - 320)
        self.menu.close_menu()
        self.assertFalse(self.menu.opened)

    def test_bundled_apps_fit_and_small_displays_stay_bounded(self):
        panel = Gtk.Window()
        self.addCleanup(panel.destroy)
        panel.apps = Gtk.Button()
        panel.show()
        for height, count in ((800, 8), (800, 9), (480, 9), (320, 20)):
            with self.subTest(height=height, count=count):
                self.lookup.return_value = [app(f"Tool {n}") for n in range(count)]
                panel.bounds = (0, 0, 800, height)
                self.menu.catalog_changed(None)
                self.menu.open_menu(panel)
                try:
                    self.assertEqual(len(self.menu.results), count)
                    requested = self.menu.get_size_request().height
                    self.assertLessEqual(HEIGHT + 4 + requested, height)
                    self.assertEqual(self.menu.get_size_request().width, 320)
                    if count <= 9:
                        self.assertEqual(requested, MENU_CHROME + count * ROW_HEIGHT)
                        self.assertLessEqual(requested, 340)
                finally:
                    self.menu.close_menu()

    def test_single_line_rows_keep_search_and_accessible_descriptions(self):
        row = self.menu.catalog[0]
        self.assertEqual(row.get_size_request().height, 30)
        self.assertEqual(row.get_accessible().get_description(), "Terminal emulator")
        labels = [w for w in row.get_child().get_children() if isinstance(w, Gtk.Label)]
        self.assertTrue(labels[0].get_single_line_mode())
        self.assertNotIn("Terminal emulator", [w.get_text() for w in labels])
        self.menu.search.set_text("emulator")
        self.assertIn(row, self.menu.results)

    def test_keyboard_selects_filtered_rows_and_reuses_widgets(self):
        rows = self.menu.catalog.copy()
        self.assertEqual(len(rows), 3)
        self.menu.search.set_text("TeRm")
        self.menu.key_pressed(None, SimpleNamespace(state=0, keyval=Gdk.KEY_Down))
        self.menu.launch = Mock()
        self.menu.launch_selected()
        self.menu.launch.assert_called_once_with(self.apps[1])
        self.menu.search.set_text("xterm")
        self.assertIs(self.menu.apps.get_selected_row().app, self.apps[2])
        visible = [row for row in self.menu.apps.get_children() if row.get_visible()]
        self.assertEqual(visible, self.menu.results)
        self.menu.search.set_text("")
        self.assertEqual(self.menu.apps.get_children(), rows)
        self.lookup.assert_called_once()

    def test_multiword_search_preserves_ranking_across_whitespace(self):
        self.apps.extend([app("Thunar"), app("File Manager"), app("File Manager Settings")])
        self.menu.catalog_changed(None)
        for query in ("file manager", "FILE   MANAGER", "  file\tmanager  "):
            with self.subTest(query=query):
                self.menu.search.set_text(query)
                visible = [row.app.get_name() for row in self.menu.apps.get_children()
                           if row.get_visible()]
                self.assertEqual(visible, ["File Manager", "File Manager Settings", "Thunar"])
                self.assertEqual(self.menu.apps.get_selected_row().app.get_name(), "File Manager")

    def test_no_hits_and_updated_catalog(self):
        self.menu.search.set_text("New tool")
        self.menu.launch = Mock()
        self.menu.launch_selected()
        self.menu.launch.assert_not_called()
        self.assertIsNone(self.menu.apps.get_selected_row())
        self.apps.append(app("New Tool"))
        self.menu.catalog_changed(None)
        self.menu.filter()
        self.assertIs(self.menu.apps.get_selected_row().app, self.apps[-1])


@unittest.skipUnless(HAS_PANEL and Gdk.Display.get_default(), "requires GTK on an X11 display")
class WorkspaceTests(unittest.TestCase):
    def test_numeric_buttons_keep_full_workspace_name_and_shortcut(self):
        chosen = []
        spaces = Workspaces(chosen.append, 1280)
        self.addCleanup(spaces.destroy)
        spaces.update(["1:desk", "2:web", "mail"], "2:web", {"1:desk"})
        button = spaces.buttons["2:web"]
        self.assertEqual(button.get_label(), "2")
        self.assertTrue(button.get_style_context().has_class("active"))
        self.assertTrue(spaces.buttons["1:desk"].get_style_context().has_class("urgent"))
        self.assertEqual(spaces.buttons["mail"].get_label(), "mail")
        self.assertIn("Super+2", button.get_tooltip_text())
        self.assertEqual(button.get_accessible().get_name(), "Workspace 2:web")
        button.clicked()
        self.assertEqual(chosen, ["2:web"])

    def test_panel_is_compact_and_meters_are_opt_in(self):
        output = SimpleNamespace(name="HDMI", rect=SimpleNamespace(x=0, y=0, width=1280, height=800))
        with patch.dict(os.environ):
            os.environ.pop("ZACKOS_METERS", None)
            bar = Panel(Mock(), output, 1)
            self.addCleanup(bar.destroy)
            self.assertEqual(bar.get_size_request().height, 30)
            self.assertIsNone(bar.chart)
            self.assertIsNone(bar.mem)
            bar.set_status(True, "Vol 42%")
            self.assertEqual(bar.network.get_text(), "Net")
            self.assertTrue(bar.volume.get_visible())
            self.assertEqual(bar.volume.get_text(), "Vol 42%")
            bar.set_status(False, "")
            self.assertEqual(bar.network.get_text(), "Offline")
            self.assertFalse(bar.volume.get_visible())
            os.environ["ZACKOS_METERS"] = "1"
            extra = Panel(Mock(), output, 1)
            self.addCleanup(extra.destroy)
            self.assertIsNotNone(extra.chart)
            self.assertIsNotNone(extra.mem)

    def test_overflow_keeps_exact_workspace_names(self):
        chosen = []
        spaces = Workspaces(chosen.append, 800)
        self.addCleanup(spaces.destroy)
        names = [f"{n}:workspace {n}" for n in range(1, 21)]
        spaces.update(names, names[-1], {names[0]})
        self.assertEqual(spaces.buttons[names[-1]].get_label(), "20")
        self.assertEqual(spaces.get_max_content_width() % spaces.targets[names[0]][1], 0)
        adj = spaces.get_hadjustment()
        adj.configure(0, 0, 640, 32, 320, 320)
        self.assertEqual(adj.get_value(), 320)
        spaces.scroll_spaces(None, SimpleNamespace(direction=Gdk.ScrollDirection.UP))
        spaces.viewport_changed(adj)
        self.assertEqual(adj.get_value(), 288)
        spaces.buttons[names[-1]].clicked()
        self.assertEqual(chosen, [names[-1]])


if __name__ == "__main__":
    unittest.main()
