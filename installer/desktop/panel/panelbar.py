"""The X11 dock, workspace switcher and live system meters."""
from collections import deque
from datetime import datetime
from pathlib import Path
import os

from gi.repository import Gdk, GdkX11, Gtk, Pango
from Xlib import Xatom

HEIGHT = 30
SPACES = ("desk", "web", "code", "files", "media")
NUMBER_WIDTH = 32
LIVE = "zackos.live=1" in Path("/proc/cmdline").read_text().split()


def styled(widget, name):
    widget.get_style_context().add_class(name)
    return widget


def label(text, name):
    return styled(Gtk.Label(label=text), name)


class Glyph(Gtk.DrawingArea):
    """The folded Z from branding/zackos.svg, sized for the panel."""
    def __init__(self, size):
        super().__init__()
        self.set_size_request(size, size)
        self.set_valign(Gtk.Align.CENTER)
        self.connect("draw", self.draw_icon)

    def draw_icon(self, area, cr):
        cr.scale(area.get_allocated_width()/24, area.get_allocated_height()/24)
        cr.set_source_rgb(.39, .73, .62)
        cr.move_to(8, 12)
        cr.line_to(15, 12)
        cr.line_to(8, 19)
        cr.line_to(3, 19)
        cr.fill()
        cr.set_source_rgb(.85, 1, .38)
        cr.move_to(5, 3)
        cr.line_to(24, 3)
        cr.line_to(15, 12)
        cr.line_to(8, 12)
        cr.line_to(13, 7)
        cr.line_to(1, 7)
        cr.fill()
        cr.move_to(4, 17)
        cr.line_to(22, 17)
        cr.line_to(18, 21)
        cr.line_to(0, 21)
        cr.fill()


class Workspaces(Gtk.ScrolledWindow):
    def __init__(self, select, width):
        super().__init__()
        self.select = select
        self.current = None
        self.targets = {}
        self.buttons = {}
        # Extra or renamed workspaces must not push the clock off screen.
        self.set_policy(Gtk.PolicyType.EXTERNAL, Gtk.PolicyType.NEVER)
        # Show whole numeric buttons at both ends of a crowded workspace list.
        budget = int(width * (.56 if width < 760 else .42))
        self.set_max_content_width(max(4, budget // NUMBER_WIDTH) * NUMBER_WIDTH)
        self.set_propagate_natural_width(True)
        self.connect("scroll-event", self.scroll_spaces)
        self.viewport_size = None
        self.get_hadjustment().connect("changed", self.viewport_changed)
        self.row = Gtk.Box()
        self.add(self.row)
        self.set_valign(Gtk.Align.CENTER)

    def scroll_spaces(self, _widget, event):
        if event.direction == Gdk.ScrollDirection.SMOOTH:
            amount = event.delta_x or event.delta_y
        else:
            amount = -1 if event.direction in (Gdk.ScrollDirection.UP, Gdk.ScrollDirection.LEFT) else 1
        adj = self.get_hadjustment()
        adj.set_value(adj.get_value() + NUMBER_WIDTH * amount)
        return True

    def viewport_changed(self, adjustment):
        size = (adjustment.get_upper(), adjustment.get_page_size())
        if size != self.viewport_size:
            self.viewport_size = size
            self.reveal_current(adjustment)

    def reveal_current(self, adjustment):
        if self.current in self.targets:
            x, width = self.targets[self.current]
            adjustment.clamp_page(x, x + width)

    def update(self, names, active, urgent):
        if list(self.targets) != list(names):
            for button in self.row.get_children():
                button.destroy()
            self.targets.clear()
            self.buttons.clear()
            x = 0
            for name in names:
                num, sep, _ = name.partition(":")
                text = num if sep and num.isdigit() else name
                button = styled(Gtk.Button(label=text), "workspace")
                button.set_can_focus(False)
                shortcut = f"  ·  Super+{num}" if num in ("1", "2", "3", "4", "5") else ""
                button.set_tooltip_text(name + shortcut)
                button.get_accessible().set_name("Workspace " + name)
                button.connect("clicked", lambda _button, ws=name: self.select(ws))
                size = button.create_pango_layout(text).get_pixel_size()[0]
                width = max(NUMBER_WIDTH, min(128, size + 12))
                button.get_child().set_ellipsize(Pango.EllipsizeMode.END)
                button.set_size_request(width, HEIGHT - 1)
                self.row.pack_start(button, False, False, 0)
                self.buttons[name] = button
                self.targets[name] = (x, width)
                x += width
            self.set_min_content_width(min(x, self.get_max_content_width()))
            self.row.show_all()
            self.current = None
        for name, button in self.buttons.items():
            ctx = button.get_style_context()
            (ctx.add_class if name == active else ctx.remove_class)("active")
            (ctx.add_class if name in urgent else ctx.remove_class)("urgent")
        if active == self.current:
            return
        self.current = active
        self.reveal_current(self.get_hadjustment())


class LoadChart(Gtk.DrawingArea):
    def __init__(self):
        super().__init__()
        self.set_size_request(44, 20)
        self.set_valign(Gtk.Align.CENTER)
        self.history = deque([0.0]*16, maxlen=16)
        self.connect("draw", self.paint)

    def paint(self, area, cr):
        w, h = area.get_allocated_width(), area.get_allocated_height()
        values = list(self.history)
        for i, value in enumerate(values):
            x = 1 + (w-2)*i/(len(values)-1)
            y = h - 3 - (h-6)*min(1, max(0, value))
            (cr.move_to if i == 0 else cr.line_to)(x, y)
        cr.set_source_rgb(.48, .83, .69)
        cr.set_line_width(1.6)
        cr.set_line_join(1)
        cr.stroke_preserve()
        cr.line_to(w-1, h-1)
        cr.line_to(1, h-1)
        cr.close_path()
        cr.set_source_rgba(.48, .83, .69, .13)
        cr.fill()


class SystemStats:
    def __init__(self):
        self.previous = None

    def read(self, include_memory=True):
        with Path("/proc/stat").open() as stat:
            ticks = [int(x) for x in stat.readline().split()[1:9]]
        total, idle = sum(ticks), sum(ticks[3:5])
        load = 0
        if self.previous:
            delta = total - self.previous[0]
            if delta > 0:
                load = max(0, min(1, 1 - (idle-self.previous[1])/delta))
        self.previous = (total, idle)
        if not include_memory:
            return load, None
        info = {}
        with Path("/proc/meminfo").open() as meminfo:
            for line in meminfo:
                key, _, value = line.partition(":")
                if key in ("MemTotal", "MemAvailable"):
                    info[key] = int(value.split()[0])
                    if len(info) == 2:
                        break
        return load, (info["MemTotal"]-info["MemAvailable"])/1048576


class Panel(Gtk.Window):
    def __init__(self, controller, output, scale):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        rect = output.rect
        self.output = output.name
        self.bounds = (rect.x//scale, rect.y//scale, rect.width//scale, rect.height//scale)
        x, y, width, _ = self.bounds
        self.set_title("ZackOS Panel")
        self.set_wmclass("zackos-panel", "ZackOSPanel")
        self.set_type_hint(Gdk.WindowTypeHint.DOCK)
        self.set_decorated(False)
        self.set_resizable(False)
        self.set_accept_focus(False)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_size_request(width, HEIGHT)
        self.move(x, y)
        self.stick()
        # The launcher's seat grab passes clicks on our own windows through.
        # Buttons handle their own presses. A click on the bar itself dismisses it.
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.connect("button-press-event", lambda _bar, _event: controller.launcher.close_menu())

        def set_strut(window):
            display = controller.x11
            xid = GdkX11.X11Window.get_xid(window.get_window())
            dock = display.create_resource_object("window", xid)
            top = rect.y + HEIGHT*scale
            dock.change_property(display.intern_atom("_NET_WM_STRUT"), Xatom.CARDINAL, 32,
                                 [0, 0, top, 0])
            dock.change_property(display.intern_atom("_NET_WM_STRUT_PARTIAL"), Xatom.CARDINAL, 32,
                                 [0, 0, top, 0, 0, 0, 0, 0, rect.x, rect.x + rect.width - 1, 0, 0])
            display.sync()

        self.connect("realize", set_strut)
        self.stack = styled(Gtk.Stack(homogeneous=False), "panel")
        self.add(self.stack)
        bar = Gtk.Box(spacing=10 if width >= 640 else 4)
        self.stack.add_named(bar, "normal")
        self.mode = label("", "mode")
        self.mode.set_ellipsize(Pango.EllipsizeMode.END)
        self.stack.add_named(self.mode, "mode")
        self.apps = styled(Gtk.Button(), "apps")
        self.apps.set_valign(Gtk.Align.CENTER)
        self.apps.set_can_focus(False)
        self.apps.set_tooltip_text("Applications (Super+D)")
        self.apps.get_accessible().set_name("Open applications")
        contents = Gtk.Box(spacing=6)
        contents.add(Glyph(17))
        if width >= 500:
            contents.add(Gtk.Label(label="Applications"))
        self.apps.add(contents)
        self.apps.connect("clicked", lambda _btn: controller.toggle_launcher(self))
        bar.pack_start(self.apps, False, False, 0)
        self.spaces = Workspaces(controller.switch_workspace, width)
        bar.pack_start(self.spaces, False, False, 0)

        self.focus_title = label("", "focus-title")
        self.focus_title.set_ellipsize(Pango.EllipsizeMode.END)
        self.focus_title.set_single_line_mode(True)
        self.focus_title.set_max_width_chars(32)
        bar.pack_start(self.focus_title, True, True, 0)
        self.chart = self.mem = self.date = None
        if width >= 720 and os.environ.get("ZACKOS_METERS") == "1":
            self.cpu = label("0%", "meter-value")
            self.cpu.set_width_chars(4)
            self.cpu.set_xalign(1)
            self.chart = LoadChart()
            meters = Gtk.Box(spacing=6)
            meters.set_valign(Gtk.Align.CENTER)
            meters.pack_start(label("CPU", "meter-label"), False, False, 0)
            meters.pack_start(self.chart, False, False, 0)
            meters.pack_start(self.cpu, False, False, 0)
            if width >= 865:
                self.mem = label("", "meter-value")
                meters.add(styled(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), "rule"))
                meters.add(label("MEM", "meter-label"))
                meters.add(self.mem)
            bar.pack_start(meters, False, False, 0)
        self.network = self.volume = None
        if width >= 640:
            self.network = label("", "status")
            self.volume = label("", "status")
            self.volume.set_no_show_all(True)
            bar.add(self.network)
            bar.add(self.volume)
        if width >= 1020:
            self.date = label("", "date")
            bar.pack_start(self.date, False, False, 0)
        self.clock = label("", "clock")
        bar.pack_start(self.clock, False, False, 0)

    def set_status(self, online, volume):
        if self.network is not None:
            self.network.set_text("Net" if online else "Offline")
            self.network.set_tooltip_text("Network available" if online else "No default network route")
            self.volume.set_text(volume)
            self.volume.set_visible(bool(volume))

    def set_mode(self, mode):
        if mode == "default":
            self.stack.set_visible_child_name("normal")
            return
        compact = self.bounds[2] < 520
        if mode == "power":
            actions = [("L", "Lock")] if not LIVE and Path("/etc/pam.d/i3lock").is_file() else []
            exit_label = "Reload desktop" if LIVE else "Log out"
            actions.extend((("R", "Restart"), ("P", "Off" if compact else "Power off"),
                            ("E", "Exit" if compact else exit_label), ("Esc", "" if compact else "Cancel")))
        elif mode == "resize":
            actions = (("← ↓ ↑ →", "Resize"), ("Esc" if compact else "Enter or Esc", "Done"))
        else:
            actions = ()
        if actions:
            gap = "   " if compact else "       "
            self.mode.set_markup(gap.join(f'<span foreground="#d8ff62">{key}</span> {action}'
                                          for key, action in actions))
        else:
            self.mode.set_text(mode)
        self.stack.set_visible_child_name("mode")

    def set_focus_title(self, title):
        if self.bounds[2] >= 420 and self.focus_title.get_text() != title:
            self.focus_title.set_text(title)
            self.focus_title.set_tooltip_text(title or None)

    def update_stats(self, load, memory):
        if self.chart:
            self.chart.history.append(load)
            self.chart.queue_draw()
            self.cpu.set_text(f"{load:.0%}")
        if self.mem:
            self.mem.set_text(f"{memory:.1f} GiB")
        now = datetime.now()
        time = now.strftime("%H:%M")
        if self.clock.get_text() != time:
            self.clock.set_text(time)
            self.clock.set_tooltip_text(now.strftime("%A, %d %B %Y"))
            if self.date:
                self.date.set_text(now.strftime("%a %d %b"))
