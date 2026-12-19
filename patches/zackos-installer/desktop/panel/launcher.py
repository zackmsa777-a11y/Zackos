"""A searchable app menu for the active panel, backed by XDG desktop entries."""
import math

import cairo
from gi.repository import Gdk, Gio, GLib, Gtk, Pango

from panelbar import Glyph, HEIGHT, Motion, label, styled

PREFERRED = ("org.zackos.Installer.desktop", "firefox.desktop", "thunar.desktop", "kitty.desktop")
SHORTCUTS = {"firefox.desktop": "Super+B", "thunar.desktop": "Super+F2", "kitty.desktop": "Super+Enter"}
ROW_HEIGHT = 48
FALLBACK = {
    "org.zackos.Installer.desktop": ("System installer", "zackos"),
    "firefox.desktop": ("Web browser", "web-browser-symbolic"),
    "thunar.desktop": ("File manager", "folder"),
    "thunar-bulk-rename.desktop": ("Rename files", "edit"),
    "thunar-settings.desktop": ("File manager settings", "settings"),
    "rxvt-unicode.desktop": ("Terminal emulator", "terminal"),
    "kitty.desktop": ("ZackOS terminal", "utilities-terminal"),
    "xterm.desktop": ("Terminal emulator", "terminal"),
}


def app_icon(app, fallback):
    if fallback in ("zackos", "terminal", "folder", "settings", "edit"):
        return styled(Glyph(fallback, 24), "app-icon")
    theme = Gtk.IconTheme.get_default()
    icon = app.get_icon()
    if not icon or not theme.lookup_by_gicon(icon, 24, Gtk.IconLookupFlags.USE_BUILTIN):
        if not theme.has_icon(fallback):
            return styled(Glyph("grid", 24), "app-icon")
        icon = Gio.ThemedIcon.new(fallback)
    image = Gtk.Image.new_from_gicon(icon, Gtk.IconSize.LARGE_TOOLBAR)
    image.set_pixel_size(24)
    return image


class AppRow(Gtk.ListBoxRow):
    """Keep the icon, labels and searchable metadata for the life of an XDG entry."""
    def __init__(self, app, position):
        super().__init__()
        self.app = app
        self.order = position
        app_id, name = app.get_id(), app.get_name()
        if app_id == "thunar.desktop" and name == "Thunar File Manager":
            name = "Thunar"
        self.name = name.casefold()
        generic, icon = FALLBACK.get(app_id, ("", "application-x-executable-symbolic"))
        subtitle = generic or getattr(app, "get_generic_name", lambda: "")() or app.get_description() or ""
        if subtitle.casefold() == self.name:
            subtitle = app.get_description() or ""
        keywords = getattr(app, "get_keywords", lambda: [])() or []
        self.tokens = " ".join((name, subtitle, app.get_executable() or "", *keywords)).casefold()
        self.set_can_focus(False)
        self.set_size_request(-1, ROW_HEIGHT)
        self.get_accessible().set_name("Launch " + name)
        self.get_accessible().set_description(app.get_description() or subtitle)
        content = Gtk.Box(spacing=12)
        content.add(app_icon(app, icon))
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        text.set_valign(Gtk.Align.CENTER)
        for string, css in ((name, "app-name"), (subtitle, "subtitle")):
            if string:
                line = label(string, css)
                line.set_xalign(0)
                line.set_single_line_mode(True)
                line.set_ellipsize(Pango.EllipsizeMode.END)
                text.add(line)
        content.pack_start(text, True, True, 0)
        self.set_has_tooltip(True)
        self.connect("query-tooltip", self.show_overflow, text)
        if app_id in SHORTCUTS:
            content.add(label(SHORTCUTS[app_id], "shortcut"))
        self.add(content)

    def show_overflow(self, _row, _x, _y, _keyboard, tooltip, text):
        lines = text.get_children()
        if any(line.get_layout().is_ellipsized() for line in lines):
            tooltip.set_text("\n".join(line.get_text() for line in lines))
            return True
        return False


def shape(width, height, radius):
    """Round the popup and clip its reveal on X11, including uncomposited displays."""
    radius = min(radius, height // 2, width // 2)
    region = cairo.Region(cairo.RectangleInt(0, radius, width, max(1, height - 2*radius)))
    for y in range(radius):
        inset = math.ceil(radius - math.sqrt(radius*radius - (radius-y-.5)**2))
        for row in (y, height - y - 1):
            region.union(cairo.RectangleInt(inset, row, width-2*inset, 1))
    return region


class Launcher(Gtk.Window):
    def __init__(self):
        super().__init__(type=Gtk.WindowType.POPUP)
        self.set_title("ZackOS Applications")
        self.set_wmclass("zackos-launcher", "ZackOSLauncher")
        self.set_type_hint(Gdk.WindowTypeHint.POPUP_MENU)
        self.set_decorated(False)
        self.set_resizable(False)
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.connect("button-press-event", self.outside_click)
        self.connect("key-press-event", self.key_pressed)
        self.motion = Motion(self)
        self.progress = 0
        self.opened = False
        self.panel = None
        self.catalog, self.results = [], []
        self.dirty = True
        self.monitor = Gio.AppInfoMonitor.get()
        self.monitor.connect("changed", self.catalog_changed)

        outer = styled(Gtk.Box(orientation=Gtk.Orientation.VERTICAL), "launcher")
        self.add(outer)
        heading = styled(Gtk.Box(spacing=8), "heading")
        outer.add(heading)
        self.search = styled(Gtk.SearchEntry(), "search")
        # GTK 3 hides its native placeholder as soon as the entry gains focus.
        search_area = Gtk.Overlay()
        search_area.add(self.search)
        self.placeholder = label("Search applications", "placeholder")
        self.placeholder.set_halign(Gtk.Align.START)
        search_area.add_overlay(self.placeholder)
        search_area.set_overlay_pass_through(self.placeholder, True)
        self.search.get_accessible().set_name("Search applications")
        self.search.connect("changed", lambda _entry: self.filter())
        self.search.connect("activate", lambda _entry: self.launch_selected())
        heading.pack_start(search_area, True, True, 0)
        escape = styled(Gtk.Button(label="Esc"), "keycap")
        escape.set_valign(Gtk.Align.CENTER)
        escape.get_accessible().set_name("Close applications")
        escape.set_tooltip_text("Close applications")
        escape.connect("clicked", lambda _button: self.close_menu())
        heading.add(escape)

        self.scroll = Gtk.ScrolledWindow()
        self.scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        outer.pack_start(self.scroll, True, True, 0)
        self.apps = styled(Gtk.ListBox(), "applications")
        self.apps.set_sort_func(lambda a, b: a.order - b.order)
        empty = label("No applications found", "empty")
        empty.show()
        self.apps.set_placeholder(empty)
        self.apps.connect("row-activated", lambda _list, row: self.launch(row.app))
        self.scroll.add(self.apps)
        footer = styled(Gtk.Box(spacing=14), "footer")
        self.count = label("", "count")
        self.count.set_ellipsize(Pango.EllipsizeMode.END)
        footer.pack_start(self.count, True, True, 0)
        self.count.set_xalign(0)
        footer.add(label("↑ ↓  Select", "hint"))
        footer.add(label("↵  Open", "hint"))
        outer.add(footer)
        outer.show_all()

    def catalog_changed(self, _monitor):
        self.dirty = True
        if self.opened:
            self.filter()

    def filter(self):
        if self.dirty:
            for row in self.catalog:
                row.destroy()
            apps = [app for app in Gio.AppInfo.get_all() if app.should_show()]
            apps.sort(key=lambda app: (
                PREFERRED.index(app.get_id()) if app.get_id() in PREFERRED else len(PREFERRED),
                app.get_name().casefold()))
            self.catalog = [AppRow(app, index) for index, app in enumerate(apps)]
            for row in self.catalog:
                self.apps.add(row)
            self.apps.show_all()
            self.dirty = False
        query = self.search.get_text()
        self.placeholder.set_visible(not query)
        terms = query.casefold().split()
        query = " ".join(terms)
        self.results = []
        for row in self.catalog:
            match = all(term in row.tokens for term in terms)
            row.set_visible(match)
            if match:
                self.results.append(row)
        # Prefer an exact or prefix name match over a keyword hit. Preserve the
        # default order within each group and leave the widgets in place.
        if query:
            self.results.sort(key=lambda row: (row.name != query, not row.name.startswith(query)))
        if any(row.order != index for index, row in enumerate(self.results)):
            for index, row in enumerate(self.results):
                row.order = index
            self.apps.invalidate_sort()
        total = len(self.results)
        self.count.set_text(f"{total} app" + ("" if total == 1 else "s"))
        self.count.set_tooltip_text(None)
        self.choose(0)

    def choose(self, index):
        if not self.results:
            self.apps.unselect_all()
            return
        self.selected = max(0, min(index, len(self.results) - 1))
        row = self.results[self.selected]
        self.apps.select_row(row)
        if self.selected:
            rect = row.get_allocation()
            self.scroll.get_vadjustment().clamp_page(rect.y, rect.y + rect.height)
        else:
            self.scroll.get_vadjustment().set_value(0)

    def launch_selected(self):
        if self.results:
            self.launch(self.results[self.selected].app)

    def launch(self, app):
        context = self.get_display().get_app_launch_context()
        context.set_timestamp(Gtk.get_current_event_time())
        try:
            app.launch([], context)
        except GLib.Error as error:
            self.count.set_text("Could not open " + app.get_name())
            self.count.set_tooltip_text(error.message)
            return
        self.close_menu()

    def key_pressed(self, _window, event):
        key = event.keyval
        shortcut = event.state & (Gdk.ModifierType.MOD4_MASK | Gdk.ModifierType.SUPER_MASK)
        if key == Gdk.KEY_Escape or (shortcut and key in (Gdk.KEY_d, Gdk.KEY_D)):
            self.close_menu()
        elif key in (Gdk.KEY_Down, Gdk.KEY_Up) and self.results:
            self.choose(self.selected + (1 if key == Gdk.KEY_Down else -1))
            self.search.grab_focus_without_selecting()
        else:
            return False
        return True

    def outside_click(self, _window, event):
        x, y = self.get_position()
        width, height = self.get_size()
        if not (x <= event.x_root < x+width and y <= event.y_root < y+height):
            self.close_menu()
            return True
        return False

    def set_progress(self, progress):
        self.progress = progress
        width, height = self.get_size()
        visible = max(1, round(height*progress))
        self.get_window().shape_combine_region(shape(width, visible, 9), 0, 0)

    def open_menu(self, panel):
        if self.panel:
            self.panel.apps.get_style_context().remove_class("open")
            self.panel.apps.set_has_tooltip(True)
        self.panel = panel
        panel.apps.set_has_tooltip(False)
        panel.apps.get_style_context().add_class("open")
        self.set_transient_for(panel)
        x, y, width, height = panel.bounds
        self.move(x+8, y+HEIGHT+6)
        if self.search.get_text():
            self.search.set_text("")  # The changed signal also filters the list.
        else:
            self.filter()
        available = height - HEIGHT - 14
        # Fit the bundled apps and the live installer without a lone hidden row.
        rows = min(9, max(2, len(self.catalog)), max(1, (available - 96) // ROW_HEIGHT))
        self.set_size_request(min(400, width-16), min(96 + rows * ROW_HEIGHT, available))
        self.opened = True
        self.realize()
        self.set_progress(0)
        self.show()
        self.search.grab_focus()
        self.get_display().get_default_seat().grab(
            self.get_window(), Gdk.SeatCapabilities.ALL_POINTING | Gdk.SeatCapabilities.KEYBOARD,
            True, None, None, None)
        self.motion.run(150, self.set_progress)

    def close_menu(self):
        if not self.opened:
            return
        self.opened = False
        self.get_display().get_default_seat().ungrab()
        self.panel.apps.get_style_context().remove_class("open")
        self.panel.apps.set_has_tooltip(True)
        initial = self.progress
        self.motion.run(100, lambda f: self.set_progress(initial*(1-f)), self.hide)
