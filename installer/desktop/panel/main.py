"""Classic application launcher and optional i3 panel."""
from pathlib import Path
import os
import time
import sys
import threading

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkX11", "3.0")
gi.require_foreign("cairo")
from gi.repository import Gdk, Gio, GLib, Gtk
import i3ipc
from Xlib import X
from Xlib.display import Display

from launcher import Launcher
from panelbar import Panel, SPACES, SystemStats


def socket_path(display):
    # i3 exports I3SOCK to children once, but may choose a new path on restart.
    atom = display.intern_atom("I3_SOCKET_PATH")
    prop = display.screen().root.get_full_property(atom, X.AnyPropertyType)
    if not prop or not prop.value:
        raise ConnectionError("i3 has not published its IPC socket")
    return prop.value.decode()


class DesktopPanel(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="org.zackos.Panel", flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.menu_only = os.environ.get("XDG_CURRENT_DESKTOP") == "oxwm"
        self.panels = {}
        self.geometries = {}
        self.mode = "default"
        self.ready = False
        self.stopping = threading.Event()
        self.refresh_pending = threading.Event()
        self.focused_window = self.focused_panel = None
        self.connection = None
        self.mixer = None
        self.volume = ""

    def do_startup(self):
        Gtk.Application.do_startup(self)
        self.hold()  # Keep listening when the last monitor is temporarily unplugged.
        action = Gio.SimpleAction.new("launcher", None)
        action.connect("activate", lambda _action, _param: self.toggle_focused())
        self.add_action(action)

    def do_activate(self):
        if self.ready:
            return
        self.ready = True
        css = Gtk.CssProvider()
        css.load_from_path(str(Path(__file__).with_name("panel.css")))
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.x11 = Display()
        self.launcher = Launcher()
        # OxWM owns its bar and tags. The launcher still uses our D-Bus action.
        if self.menu_only:
            return
        self.stats = SystemStats()
        self.network = Gio.NetworkMonitor.get_default()
        self.network.connect("network-changed", self.update_status)
        self.watch_volume()
        self.refresh()
        self.update_stats()
        # The default panel has no meters and only needs a minute clock.
        if os.environ.get("ZACKOS_METERS") == "1":
            GLib.timeout_add_seconds(2, self.update_stats)
        else:
            self.schedule_clock()
        threading.Thread(target=self.watch_i3, daemon=True).start()

    def schedule_clock(self):
        GLib.timeout_add(int((60 - time.time() % 60) * 1000) + 20, self.clock_tick)

    def clock_tick(self):
        self.update_stats()
        self.schedule_clock()
        return GLib.SOURCE_REMOVE

    def update_status(self, *_):
        for bar in self.panels.values():
            bar.set_status(self.network.get_network_available(), self.volume)

    def watch_volume(self):
        # Share one asynchronous ALSA readout across outputs. Headless VMs
        # normally have no mixer and should not spawn an idle helper.
        if not any(Path("/dev/snd").glob("controlC*")):
            return
        try:
            config = Path(__file__).with_name("volume.conf")
            self.mixer = Gio.Subprocess.new(["i3status", "-c", str(config)],
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
        except GLib.Error:
            return
        stream = Gio.DataInputStream.new(self.mixer.get_stdout_pipe())
        stream.read_line_async(GLib.PRIORITY_DEFAULT, None, self.volume_changed)

    def volume_changed(self, stream, result):
        try:
            line, _ = stream.read_line_finish_utf8(result)
        except GLib.Error:
            line = None
        volume = (line or "").strip()
        if volume != self.volume:
            self.volume = volume
            self.update_status()
        if line is not None and not self.stopping.is_set():
            stream.read_line_async(GLib.PRIORITY_DEFAULT, None, self.volume_changed)

    def current_ipc(self):
        path = socket_path(self.x11)
        if self.connection is None or self.connection.socket_path != path:
            self.connection = i3ipc.Connection(socket_path=path, auto_reconnect=True)
        return self.connection

    def do_command_line(self, command):
        args = command.get_arguments()[1:]
        if not args:
            self.activate()
        elif args == ["launcher"]:
            self.toggle_focused()
        elif len(args) == 2 and args[0] == "background":
            # Set a solid X11 root pixel with the connection we already own.
            # A plain "zackos-panel" leaves a custom wallpaper untouched.
            self.activate()
            screen = self.x11.screen()
            color = screen.default_colormap.alloc_named_color(args[1])
            if color is None:
                return 2
            screen.root.change_attributes(background_pixel=color.pixel)
            screen.root.clear_area()
            self.x11.flush()
        else:
            return 2
        return 0

    def toggle_focused(self):
        self.activate()
        if self.menu_only:
            self.toggle_launcher(None)
            return
        try:
            spaces = self.current_ipc().get_workspaces()
        except (OSError, EOFError):
            return
        active = next((w.output for w in spaces if w.focused), None)
        if self.panels:
            self.toggle_launcher(self.panels.get(active) or next(iter(self.panels.values())))

    def watch_i3(self):
        def changed(_ipc, _event):
            # One desktop snapshot covers a burst of related i3 events.
            if not self.refresh_pending.is_set():
                self.refresh_pending.set()
                GLib.idle_add(self.refresh)

        def title_changed(_ipc, event):
            window = event.container
            if window.focused:
                GLib.idle_add(self.set_window_title, window.window, window.name)

        def shutdown(_ipc, event):
            if event.change == "exit":
                GLib.idle_add(self.quit)

        display = Display()
        try:
            while not self.stopping.is_set():
                try:
                    stream = i3ipc.Connection(socket_path=socket_path(display))
                    for kind in (i3ipc.Event.WORKSPACE, i3ipc.Event.OUTPUT,
                                 i3ipc.Event.WINDOW_FOCUS, i3ipc.Event.WINDOW_CLOSE):
                        stream.on(kind, changed)
                    stream.on(i3ipc.Event.MODE, lambda _ipc, event: GLib.idle_add(self.set_mode, event.change))
                    stream.on(i3ipc.Event.WINDOW_TITLE, title_changed)
                    stream.on(i3ipc.Event.SHUTDOWN, shutdown)
                    GLib.idle_add(self.set_mode, "default")
                    changed(stream, None)
                    stream.main()
                except (OSError, EOFError):
                    pass
                self.stopping.wait(.5)
        finally:
            display.close()

    def set_mode(self, mode):
        self.mode = mode
        for bar in self.panels.values():
            bar.set_mode(mode)
        return False

    def set_window_title(self, window, name):
        # Title events already include the new name, even when a terminal
        # changes it dozens of times a second. Ignore stale events after focus moves.
        if window and window == self.focused_window and self.focused_panel:
            self.focused_panel.set_focus_title(name or "")
        return False

    def refresh(self):
        self.refresh_pending.clear()
        try:
            ipc = self.current_ipc()
            spaces = ipc.get_workspaces()
            outputs = [o for o in ipc.get_outputs() if o.active and o.name != "__i3"]
            focused = ipc.get_tree().find_focused()
        except (OSError, EOFError):
            self.connection = None
            return False
        screen = Gdk.Screen.get_default()
        scales = {screen.get_monitor_plug_name(n): screen.get_monitor_scale_factor(n)
                  for n in range(screen.get_n_monitors())}
        geometries = {o.name: (o.rect.x, o.rect.y, o.rect.width, o.rect.height, scales.get(o.name, 1))
                      for o in outputs}
        for name in list(self.panels):
            if self.geometries[name] != geometries.get(name):
                bar = self.panels.pop(name)
                if self.launcher.panel is bar:
                    self.launcher.close_menu()
                    self.launcher.panel = None
                bar.destroy()
        self.geometries = geometries
        by_number = {ws.num: ws.name for ws in spaces}
        defaults = [by_number.get(n, f"{n}:{title}") for n, title in enumerate(SPACES, 1)]
        selected_output = next((w.output for w in spaces if w.focused), None)
        self.focused_window = focused.window if focused else None
        self.focused_panel = None
        urgent = {ws.name for ws in spaces if ws.urgent}
        for output in outputs:
            if output.name not in self.panels:
                bar = Panel(self, output, scales.get(output.name, 1))
                self.panels[output.name] = bar
                self.add_window(bar)
                bar.show_all()
                bar.set_status(self.network.get_network_available(), self.volume)
                if not bar.chart:
                    bar.update_stats(None, None)
                bar.set_mode(self.mode)
            bar = self.panels[output.name]
            if output.name == selected_output and self.focused_window:
                self.focused_panel = bar
                bar.set_focus_title(focused.name or "")
            else:
                bar.set_focus_title("")
            local = [ws for ws in spaces if ws.output == output.name]
            active = next((ws.name for ws in local if ws.visible), None)
            extra = [ws.name for ws in local if ws.name not in defaults]
            bar.spaces.update(defaults + extra, active, urgent)
        return False

    def update_stats(self):
        bars = self.panels.values()
        load = memory = None
        if any(bar.chart for bar in bars):
            load, memory = self.stats.read(include_memory=any(bar.mem for bar in bars))
        for bar in bars:
            bar.update_stats(load, memory)
        return True

    def switch_workspace(self, name):
        self.launcher.close_menu()
        # Use the exact name i3 reported, including user-defined names and punctuation.
        escaped = name.replace("\\", "\\\\").replace('"', '\\"')
        try:
            self.current_ipc().command(f'workspace --no-auto-back-and-forth "{escaped}"')
        except (OSError, EOFError):
            self.connection = None

    def toggle_launcher(self, bar):
        if self.launcher.opened and self.launcher.panel is bar:
            self.launcher.close_menu()
        else:
            self.launcher.open_menu(bar)

    def do_shutdown(self):
        self.stopping.set()
        if self.mixer is not None:
            self.mixer.force_exit()
        Gtk.Application.do_shutdown(self)


if __name__ == "__main__":
    sys.exit(DesktopPanel().run(sys.argv))
