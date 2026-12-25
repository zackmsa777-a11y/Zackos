"""ZackOS graphical installer for the live i3 session."""
from concurrent.futures import ThreadPoolExecutor
import json
import math
from pathlib import Path
import socket
import sys
import time

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import accounts
from providers.profile import DEFAULT_INITS, DESKTOPS, INITS, LIBCS, PLASMA, desktops_for

STEPS = ("Welcome", "Destination", "Account", "Review")


def window_size(monitor):
    area = monitor.get_workarea()
    # The panel can show up after GTK measures the screen. i3 centers us on the
    # whole display, so leave a panel's worth of room above and below.
    panel_height = 30
    height = min(area.height, monitor.get_geometry().height - 2 * panel_height)
    return min(680, area.width - 24), min(476, height - 24)


def request(action, **fields):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(4)
        sock.connect("/run/zackos-install.sock")
        sock.sendall((json.dumps({"action": action, **fields}) + "\n").encode())
        with sock.makefile("rb") as stream:
            result = json.loads(stream.readline(130000))
    if "error" in result:
        raise ValueError(result["error"])
    return result


def style(widget, name):
    widget.get_style_context().add_class(name)
    return widget


def column(spacing=0):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)


def label(text, name, wrap=False):
    w = style(Gtk.Label(label=text, xalign=0), name)
    w.set_line_wrap(wrap)
    w.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    if wrap:
        w.set_max_width_chars(48)
    return w


def button(text, name, callback):
    w = style(Gtk.Button(label=text), name)
    w.connect("clicked", lambda _: callback())
    return w


def icon(name, size):
    image = Gtk.Image.new_from_icon_name(name + "-symbolic", Gtk.IconSize.BUTTON)
    image.set_pixel_size(size)
    return image


def choices(values, initial):
    w = Gtk.ComboBoxText()
    for key, value in values.items():
        w.append(key, value)
    w.set_active_id(initial)
    return w


class Wizard(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Install ZackOS")
        self.set_wmclass("zackos-installer", "ZackInstaller")
        self.set_decorated(False)
        self.set_position(Gtk.WindowPosition.CENTER)
        display = Gdk.Display.get_default()
        width, height = window_size(display.get_primary_monitor() or display.get_monitor(0))
        self.compact = width < 680 or height < 476
        self.set_default_size(width, height)
        self.page = 0
        self.disk = None
        self.phase = "ready"
        self.auto_at = None
        self.started_here = False
        self.fields = {}
        self.worker = ThreadPoolExecutor(max_workers=1)
        self.closed = self.polling = self.submitting = False
        self.last_log = None
        shell = style(column(), "shell")
        if self.compact:
            style(shell, "compact")
        self.add(shell)
        header = style(Gtk.Box(spacing=8), "wizard-header")
        mark = GdkPixbuf.Pixbuf.new_from_file_at_scale(
            str(HERE.parent / "desktop/login/avatar.png"), 22, 22, True)
        header.add(Gtk.Image.new_from_pixbuf(mark))
        header.pack_start(label("ZackOS Installer", "title"), True, True, 0)
        self.step = label("", "step")
        header.pack_end(self.step, False, False, 0)
        shell.add(header)
        self.scroll = Gtk.ScrolledWindow()
        self.scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.scroll.set_overlay_scrolling(False)
        shell.pack_start(self.scroll, True, True, 0)
        body = style(column(), "body")
        self.scroll.add(body)
        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.NONE)
        self.stack.set_homogeneous(False)
        body.pack_start(self.stack, True, True, 0)
        self.pages = [self.welcome(), self.destination(), self.account(), self.review(), self.progress_page()]
        for n, page in enumerate(self.pages):
            self.stack.add_named(page, str(n))
        self.notice = label("", "error", True)
        self.errors = Gtk.ScrolledWindow()
        self.errors.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.errors.set_propagate_natural_height(True)
        self.errors.set_max_content_height(84)
        self.errors.add(self.notice)
        shell.add(self.errors)
        self.footer = style(Gtk.Box(spacing=10), "footer")
        shell.pack_end(self.footer, False, False, 0)
        self.back = button("Back", "quiet", self.previous)
        self.forward = button("Continue", "primary", self.next)
        self.footer.pack_start(self.back, False, False, 0)
        self.footer.pack_end(self.forward, False, False, 0)
        shell.show_all()
        self.go(0)
        self.show()
        self.poll()
        self.poll_id = GLib.timeout_add_seconds(1, self.tick)
        # Closing now could cancel a queued install before the service even sees it.
        self.connect("delete-event", lambda *_: self.submitting)
        self.connect("key-press-event", self.key_press)
        self.connect("destroy", self.shutdown)

    def shutdown(self, *_):
        self.closed = True
        GLib.source_remove(self.poll_id)
        self.worker.shutdown(wait=False, cancel_futures=True)

    def send(self, action, callback, **fields):
        # The worker talks to the socket. Only GTK's main loop can update the window.
        def deliver(future):
            if not self.closed:
                try:
                    result = future.result()
                except (OSError, ValueError) as exc:
                    callback(None, str(exc))
                else:
                    callback(result, None)
            return False

        task = self.worker.submit(request, action, **fields)
        task.add_done_callback(lambda future: GLib.idle_add(deliver, future))

    def message(self, text=""):
        self.notice.set_text(text)
        self.errors.set_visible(bool(text))
        self.errors.get_vadjustment().set_value(0)

    def heading(self, title, subtitle):
        box = column(5)
        box.add(label(title, "heading", True))
        box.subtitle = label(subtitle, "lede", True)
        box.add(box.subtitle)
        return box

    def welcome(self):
        box = column(20)
        box.set_valign(Gtk.Align.CENTER)
        box.add(self.heading("Try or install ZackOS", "You are running the live system. Choose an option to continue."))
        actions = column(10)
        for title, detail, symbol, callback in (
            ("Install ZackOS", "Choose a disk and account. Install i3 or OxWM offline.",
             "drive-harddisk", self.next),
            ("Try ZackOS", "Use the desktop without installing. Reopen setup from Applications.",
             "video-display", self.previous),
        ):
            action = style(Gtk.Button(), "choice")
            action.get_accessible().set_name(title)
            action.get_accessible().set_description(detail)
            line = Gtk.Box(spacing=14)
            line.add(icon(symbol, 24))
            text = column(3)
            text.add(label(title, "choice-title"))
            text.add(label(detail, "lede", True))
            line.pack_start(text, True, True, 0)
            action.add(line)
            action.connect("clicked", lambda _, fn=callback: fn())
            actions.add(action)
        self.install_choice = actions.get_children()[0]
        box.add(actions)
        return box

    def destination(self):
        box = column(8 if self.compact else 12)
        box.add(self.heading("Choose a disk", "You’ll confirm before ZackOS erases the entire disk."))
        top = Gtk.Box()
        top.pack_start(label("Available disks", "legend"), True, True, 0)
        self.refresh = button("Refresh", "quiet", self.load_disks)
        top.add(self.refresh)
        box.add(top)
        self.disklist = style(Gtk.ListBox(), "disk-list")
        self.disklist.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.disklist.connect("row-selected", self.disk_chosen)
        self.disklist.connect("key-press-event", self.disk_key)
        self.disklist.get_accessible().set_name("Available disks")
        self.disk_hint = label("", "details", True)
        self.disk_hint.set_justify(Gtk.Justification.CENTER)
        self.disk_hint.set_halign(Gtk.Align.CENTER)
        self.disklist.set_placeholder(self.disk_hint)
        self.disk_hint.show()
        area = Gtk.ScrolledWindow()
        area.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        area.set_min_content_height(86 if self.compact else 104)
        area.add(self.disklist)
        box.pack_start(area, True, True, 0)
        opts = Gtk.Box(spacing=12, homogeneous=True)
        self.desktop = choices(DESKTOPS, "i3")
        self.init_choices = DEFAULT_INITS.copy()
        self.init = choices(INITS["glibc"], self.init_choices["glibc"])
        self.libc = choices(LIBCS, "glibc")
        for text, field in (("Desktop", self.desktop), ("Init system", self.init), ("C library", self.libc)):
            field.get_accessible().set_name(text)
            col = column(6)
            col.add(label(text, "legend"))
            col.add(field)
            opts.pack_start(col, True, True, 0)
        box.add(opts)
        self.source_hint = label("", "details", True)
        box.add(self.source_hint)
        for field in (self.desktop, self.init):
            field.connect("changed", self.source_changed)
        self.libc.connect("changed", self.library_changed)
        self.source_changed()
        return box

    def library_changed(self, *_):
        libc = self.libc.get_active_id()
        desktop = self.desktop.get_active_id()
        self.desktop.remove_all()
        for key, label in desktops_for(libc).items():
            self.desktop.append(key, label)
        self.desktop.set_active_id(PLASMA[libc] if desktop in PLASMA.values() else desktop)
        self.init.remove_all()
        for key, label in INITS[libc].items():
            self.init.append(key, label)
        self.init.set_active_id(self.init_choices[libc])
        self.source_changed()

    def account_help(self):
        if self.libc.get_active_id() == "musl":
            if self.desktop.get_active_id() == "none":
                return "For administration, sign in as root on a separate console (Alt+F2)."
            return "Use your login password for sudo. The root account has a separate password."
        return "Use your login password for sudo and the root password for su."

    def source_changed(self, field=None):
        if field is self.init and self.init.get_active_id() is not None:
            self.init_choices[self.libc.get_active_id()] = self.init.get_active_id()
        if hasattr(self, "account_hint"):
            self.account_hint.set_text(self.account_help())
        if self.libc.get_active_id() == "musl":
            self.source_hint.set_text("Installed from the ISO. No internet connection needed.")
            return
        desktop = self.desktop.get_active_id()
        online = desktop == "plasma-x11" or (desktop == "none" and self.init.get_active_id() == "runit")
        self.source_hint.set_text("Internet access required to download packages." if online
                                  else "No internet connection needed.")

    def load_disks(self):
        self.forward.set_sensitive(False)
        if not self.refresh.get_sensitive():
            return
        prior = self.disk
        for row in self.disklist.get_children():
            row.destroy()
        self.disk = None
        self.refresh.set_sensitive(False)
        self.disk_hint.set_text("Looking for available disks…")
        self.message()
        self.send("disks", lambda result, error: self.show_disks(result, error, prior))

    def show_disks(self, result, error, prior):
        self.refresh.set_sensitive(True)
        if self.page != 1:
            return
        if self.get_focus() is None:
            self.refresh.grab_focus()
        if error:
            self.disk_hint.set_text("Couldn’t read disks. Choose Refresh to try again.")
            self.message(error)
            return
        self.disk_hint.set_text("No writable disks found. Attach an unused disk and choose Refresh.")
        disks = result["disks"]
        for d in disks:
            row = Gtk.ListBoxRow()
            row.disk = d
            line = Gtk.Box(spacing=14)
            line.add(icon("drive-harddisk", 21))
            left = column(3)
            model = label(d["model"], "disk-name")
            model.set_ellipsize(Pango.EllipsizeMode.END)
            model.set_tooltip_text(d["model"])
            left.add(model)
            left.add(label(d["path"], "disk-path"))
            line.pack_start(left, True, True, 0)
            line.add(label(f'{d["bytes"]/1024**3:.1f} GiB', "disk-name"))
            row.add(line)
            self.disklist.add(row)
            if prior and prior["path"] == d["path"] and prior["identity"] == d["identity"]:
                self.disklist.select_row(row)
        self.disklist.show_all()

    def disk_key(self, _list, event):
        # Tab should leave the disk list without changing which disk gets erased.
        if event.keyval not in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab):
            return False
        if event.state & Gdk.ModifierType.SHIFT_MASK:
            self.refresh.grab_focus()
        else:
            field = self.desktop if self.desktop.get_sensitive() else self.libc
            field.child_focus(Gtk.DirectionType.TAB_FORWARD)
        return True

    def disk_chosen(self, _list, row):
        self.disk = row.disk if row else None
        if self.page == 1:
            self.forward.set_sensitive(self.disk is not None)

    def account(self):
        box = column(8 if self.compact else 17)
        heading = self.heading("Create your account", self.account_help())
        self.account_hint = heading.subtitle
        box.add(heading)
        grid = Gtk.Grid(column_spacing=16, row_spacing=6 if self.compact else 14, column_homogeneous=True)
        for index, (key, title, default, secret) in enumerate((
            ("username", "Username", "zack", False), ("hostname", "Computer name", "zackos", False),
            ("user_password", "Your password", "", True), ("user_confirm", "Confirm your password", "", True),
            ("root_password", "Root password", "", True), ("root_confirm", "Confirm root password", "", True))):
            field = Gtk.Entry(text=default)
            field.set_visibility(not secret)
            field.set_max_length(512 if secret else 253)
            field.set_width_chars(10)
            field.set_hexpand(True)
            field.get_accessible().set_name(title)
            field.connect("activate", self.advance_field)
            field.connect("changed", self.account_changed)
            col = column(4 if self.compact else 6)
            col.add(label(title, "legend", True))
            col.pack_end(field, False, False, 0)
            grid.attach(col, index % 2, index // 2, 1, 1)
            self.fields[key] = field
        box.add(grid)
        return box

    def account_changed(self, _field):
        if self.page == 2 and self.errors.get_visible():
            self.message()

    def advance_field(self, field):
        entries = list(self.fields.values())
        if field is entries[-1]:
            self.next()
        else:
            entries[entries.index(field)+1].grab_focus()

    def review(self):
        box = column(12 if self.compact else 17)
        box.add(self.heading("Review installation", "Check the device name and size before you install."))
        self.summary = style(column(8), "review-box")
        box.add(self.summary)
        self.erase = style(Gtk.CheckButton(), "erase")
        self.erase.connect("toggled", lambda w: self.forward.set_sensitive(w.get_active()) if self.page == 3 else None)
        box.add(self.erase)
        self.auto = Gtk.CheckButton(label="Restart when installation finishes")
        self.auto.set_active(True)
        box.add(self.auto)
        return box

    def update_review(self):
        for child in self.summary.get_children():
            self.summary.remove(child)
        disk = self.disk
        for name, value in (
            ("Disk", f'{disk["model"]}  ·  {disk["bytes"]/1024**3:.1f} GiB'),
            ("Device", disk["path"]),
            ("System", "  ·  ".join(field.get_active_text() for field in (self.desktop, self.init, self.libc))),
            ("Account", f'{self.fields["username"].get_text()}@{self.fields["hostname"].get_text()}'),
        ):
            row = Gtk.Box(spacing=12)
            key = label(name, "details")
            key.set_size_request(86, -1)
            row.add(key)
            row.pack_start(label(value, "fact-value", True), True, True, 0)
            self.summary.add(row)
        self.summary.show_all()
        self.erase.set_label("Erase all data on " + self.disk["path"])
        self.erase.set_active(False)

    def progress_page(self):
        box = column(18)
        box.set_valign(Gtk.Align.CENTER)
        self.result_title = label("Installing ZackOS", "heading", True)
        self.activity = label("", "lede", True)
        self.meter = Gtk.ProgressBar()
        box.add(self.result_title)
        box.add(self.activity)
        self.progress = column(9)
        self.progress.add(self.meter)
        self.stage = label("", "details")
        self.elapsed = label("", "details")
        row = Gtk.Box(spacing=6)
        row.pack_start(self.stage, True, True, 0)
        row.pack_end(self.elapsed, False, False, 0)
        self.progress.add(row)
        box.add(self.progress)
        self.countdown = label("", "fact-value", True)
        box.add(self.countdown)
        self.detail_text = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        view = Gtk.ScrolledWindow()
        view.set_size_request(-1, 100)
        view.add(self.detail_text)
        self.details = Gtk.Expander(label="Installation details")
        self.details.add(view)
        box.add(self.details)
        return box

    def go(self, page):
        self.page = page
        self.message()
        self.footer.set_visible(page != 0)
        self.stack.set_visible_child_name(str(page))
        self.scroll.get_vadjustment().set_value(0)
        self.step.set_text(f"Step {page+1} of {len(STEPS)}" if page < len(STEPS) else "")
        self.back.set_label("Back")
        self.forward.set_visible(True)
        self.forward.set_sensitive(True)
        self.forward.set_label(("", "Continue", "Review", "Install ZackOS", "Restart now")[page])
        ctx = self.forward.get_style_context()
        if page == 3:
            ctx.add_class("destructive")
        else:
            ctx.remove_class("destructive")
        if page == 0:
            self.install_choice.grab_focus()
        elif page == 1:
            self.load_disks()
        elif page == 2:
            self.fields["username"].grab_focus()
        elif page == 3:
            self.update_review()
            self.forward.set_sensitive(False)
            # Focus Back. A long disk name can push the erase checkbox out of sight.
            self.back.grab_focus()
        elif page == 4:
            self.forward.hide()
            self.back.set_label("Return to desktop")
            self.back.grab_focus()

    def values(self):
        values = {key: field.get_text() for key, field in self.fields.items()}
        def password(value):
            accounts.check_password(value, self.libc.get_active_id())

        for key, check in (("username", accounts.check_username), ("hostname", accounts.check_hostname),
                           ("user_password", password), ("root_password", password)):
            try:
                check(values[key])
            except ValueError:
                self.fields[key].grab_focus()
                raise
        for kind, name in (("user", "account"), ("root", "root")):
            if values[kind+"_password"] != values.pop(kind+"_confirm"):
                self.fields[kind+"_confirm"].grab_focus()
                raise ValueError(f"Enter matching {name} passwords.")
        return values

    def next(self):
        if self.submitting:
            return
        if self.page == 4:
            if self.phase == "done" and self.forward.is_sensitive():
                self.auto_at = None
                self.countdown.set_text("Restarting…")
                self.countdown.show()
                self.footer.set_sensitive(False)
                self.send("reboot", self.reboot_requested)
            elif self.phase == "failed":
                self.go(1)
            return
        if self.page == 1 and not self.disk:
            return
        if self.page in (2, 3):
            try:
                fields = self.values()
            except ValueError as exc:
                self.message(str(exc))
                return
        if self.page == 3:
            if not self.erase.get_active():
                return
            self.submitting = True
            self.footer.set_sensitive(False)
            self.stack.set_sensitive(False)
            self.forward.set_label("Checking disk…")
            self.message()
            self.send("install", self.install_requested, disk=self.disk["path"],
                      identity=self.disk["identity"], erase=True,
                      desktop=self.desktop.get_active_id(), init=self.init.get_active_id(),
                      libc=self.libc.get_active_id(), **fields)
        else:
            self.go(self.page+1)

    def install_requested(self, result, error):
        self.submitting = False
        self.footer.set_sensitive(True)
        self.stack.set_sensitive(True)
        if error or not result.get("started"):
            self.started_here = False
            self.forward.set_label("Install ZackOS")
            self.erase.set_active(False)
            self.back.grab_focus()
            self.message(error or "Installation did not start. Check the destination and try again.")
        else:
            self.started_here = True
            self.phase = "working"
            self.go(4)
            self.result_title.set_text("Installing ZackOS")
            self.activity.set_text("Checking the destination…")
            self.update_progress(0, 0)
            self.details.set_expanded(False)
            self.details.hide()
            self.countdown.hide()
            self.clear_secrets()
        self.poll()

    def clear_secrets(self):
        for name, field in self.fields.items():
            if name.endswith(("password", "confirm")):
                field.set_text("")

    def reboot_requested(self, result, error):
        if error:
            self.message(error)
            self.countdown.hide()
            self.footer.set_sensitive(True)
        else:
            self.message()

    def key_press(self, _window, event):
        if event.keyval != Gdk.KEY_Escape:
            return False
        if self.auto_at is not None:
            self.auto_at = None
            self.countdown.set_text("Automatic restart canceled.")
            self.back.grab_focus()
        elif self.page != 4:
            self.previous()
        else:
            return False
        return True

    def previous(self):
        if self.submitting:
            return
        if self.page == 3:
            self.erase.set_active(False)
        if self.page in (0, 4):
            self.auto_at = None
            self.close()
        else:
            self.go(self.page-1)

    def tick(self):
        if self.auto_at is not None:
            remaining = max(0, math.ceil(self.auto_at-time.monotonic()))
            self.countdown.set_text("Restarting in 1 second." if remaining == 1
                                    else f"Restarting in {remaining} seconds.")
            if not remaining:
                self.next()
        elif self.phase == "working" or (self.page != 4 and time.monotonic() >= self.next_check):
            self.poll()
        return True

    def poll(self):
        if not self.polling and not self.submitting:
            self.polling = True
            self.next_check = time.monotonic() + 5
            self.send("status", self.show_status)

    def update_progress(self, step, seconds):
        # Copying the desktop takes much longer than writing GRUB. A step count
        # would make a lousy percentage.
        step = min(4, max(0, step))
        self.meter.set_fraction(step / 5)
        self.stage.set_text(f"Stage {step + 1} of 5")
        minutes, seconds = divmod(seconds, 60)
        self.elapsed.set_text(f"Elapsed {minutes:02}:{seconds:02}")
        self.progress.show()

    def show_status(self, state, error):
        self.polling = False
        if self.submitting:
            return
        if error:
            if self.page == 4:
                self.message("Waiting for the installation service…")
            return
        phase = state["phase"]
        if phase == "ready":
            if self.phase == "working":
                self.started_here = False
                self.result_title.set_text("Installation status unavailable")
                self.activity.set_text("The service restarted. Check the disk before trying another installation.")
                self.progress.hide()
                self.message()
            return
        if phase == "failed" and self.phase == "failed" and self.page != 4:
            return
        if self.page != 4:
            self.go(4)
            self.clear_secrets()
        self.message()
        if phase == "done" and self.phase != "done" and self.started_here and self.auto.get_active():
            self.auto_at = time.monotonic()+20
        if phase != self.phase and phase in ("done", "failed"):
            self.back.grab_focus()
        self.phase = phase
        self.back.set_label("Stay in live session" if phase == "done" else "Return to desktop")
        self.forward.set_visible(phase != "working")
        self.result_title.set_text({"working": "Installing ZackOS", "done": "ZackOS is ready",
                                    "failed": "Installation stopped"}[phase])
        message = state["message"]
        if phase == "done":
            self.forward.set_label("Restart now")
            username = state.get("username") or self.fields["username"].get_text()
            message = (f"Restart and sign in as {username}." if self.started_here or state.get("username")
                       else "Restart to boot your installed system.")
        elif phase == "failed":
            self.forward.set_label("Review destination")
        self.activity.set_text(message)
        self.countdown.set_visible(self.auto_at is not None)
        if self.auto_at is not None:
            self.tick()
        if phase == "working":
            self.update_progress(state["step"], state.get("elapsed_seconds", 0))
        else:
            self.progress.hide()
        log = state.get("log", [])
        self.details.set_visible(bool(log))
        if log != self.last_log:
            self.last_log = log
            self.detail_text.get_buffer().set_text("\n".join(log))


class Application(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="org.zackos.Installer", flags=Gio.ApplicationFlags.FLAGS_NONE)

    def do_activate(self):
        window = self.get_active_window()
        if not window:
            css = Gtk.CssProvider()
            css.load_from_path(str(HERE/"installer.css"))
            Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            window = Wizard(self)
        window.present()


if __name__ == "__main__":
    sys.exit(Application().run(sys.argv))
