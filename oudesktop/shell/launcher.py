"""Application launcher: full-width app drawer with search, categories and usage ranking."""

from __future__ import annotations

import time

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

from .. import appmanager, icons, util  # noqa: E402
from . import common  # noqa: E402

CATEGORIES = [
    ("All", None),
    ("Internet", {"Network", "WebBrowser", "Email", "InstantMessaging", "FileTransfer", "Chat"}),
    ("Office", {"Office", "WordProcessor", "Spreadsheet", "Presentation", "Calendar"}),
    ("Media", {"AudioVideo", "Audio", "Video", "Player", "Recorder"}),
    ("Graphics", {"Graphics", "Photography", "RasterGraphics"}),
    ("Develop", {"Development", "IDE"}),
    ("Games", {"Game"}),
    ("Utilities", {"Utility", "TextEditor", "Accessibility", "Archiving", "FileManager"}),
    ("System", {"System", "Settings", "PackageManager", "Monitor", "Security", "HardwareSettings"}),
]


class AppEntry:
    def __init__(self, app: Gio.DesktopAppInfo):
        self.app = app
        self.name = app.get_name() or ""
        cats = app.get_categories() or ""
        self.cats = {c for c in cats.split(";") if c}
        kw = " ".join(app.get_keywords() or [])
        self.hay = " ".join([self.name, app.get_generic_name() or "", kw, app.get_description() or "",
                             (app.get_id() or "").replace(".desktop", "")]).lower()


class Launcher(Gtk.Window):
    def __init__(self, shell):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.shell, self.cfg = shell, shell.cfg
        self.query = ""
        self.cat = None
        self.entries: list[AppEntry] = []
        self._hidden_at = 0.0
        self._busy = False
        self._cat_buttons: list[tuple[Gtk.Button, set | None]] = []
        self.set_title("OU Launcher")
        common.popup_hints(self)
        self.set_resizable(True)
        self.get_style_context().add_class("ou-launcher")
        common.enable_rgba(self)
        self.connect("key-press-event", self._key)
        self.connect("focus-out-event", self._focus_out)
        self.connect("delete-event", lambda *_: (self.close_launcher(), True)[1])
        self._app_monitor = Gio.AppInfoMonitor.get()
        self._app_monitor.connect("changed", lambda *_: self._load_apps())

        ev = Gtk.EventBox()
        ev.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        ev.connect("button-press-event", lambda _w, e: (self.close_launcher(), True)[1] if e.y < 0 else False)
        self.add(ev)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        root.set_border_width(24)
        ev.add(root)

        top = Gtk.Box()
        top.set_halign(Gtk.Align.CENTER)
        self.entry = Gtk.SearchEntry()
        self.entry.set_size_request(560, -1)
        self.entry.set_placeholder_text("Search applications…")
        self.entry.get_style_context().add_class("search")
        self.entry.connect("search-changed", self._on_search)
        self.entry.connect("activate", lambda *_: self._launch_first())
        self.entry.connect("key-press-event", self._entry_key)
        top.pack_start(self.entry, True, True, 0)
        root.pack_start(top, False, False, 6)

        self.chips = Gtk.Box(spacing=8)
        self.chips.set_halign(Gtk.Align.CENTER)
        for name, cats in CATEGORIES:
            b = Gtk.Button(label=name)
            b.get_style_context().add_class("chip")
            b.set_can_focus(False)
            b.connect("clicked", lambda _b, c=cats: self._set_cat(c))
            self.chips.pack_start(b, False, False, 0)
            self._cat_buttons.append((b, cats))
        root.pack_start(self.chips, False, False, 0)

        self.flow = Gtk.FlowBox()
        self.flow.set_selection_mode(Gtk.SelectionMode.NONE)
        self.flow.set_homogeneous(True)
        self.flow.set_min_children_per_line(3)
        self.flow.set_max_children_per_line(int(self.cfg.get("launcher.columns", 7)))
        self.flow.set_row_spacing(6)
        self.flow.set_column_spacing(6)
        self.flow.set_valign(Gtk.Align.START)
        self.flow.set_filter_func(self._filter)
        self.flow.set_sort_func(self._sort)
        self.flow.set_activate_on_single_click(True)
        sw = Gtk.ScrolledWindow()
        sw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sw.add(self.flow)
        sw.set_margin_start(40)
        sw.set_margin_end(40)
        root.pack_start(sw, True, True, 0)
        self.empty = Gtk.Label(label="No applications found")
        self.empty.get_style_context().add_class("dim")
        root.pack_start(self.empty, False, False, 0)

        bottom = Gtk.Box(spacing=10)
        bottom.set_margin_bottom(70)
        user = Gtk.Box(spacing=8)
        user.pack_start(icons.Icon("user", 18), False, False, 0)
        ul = Gtk.Label(label=GLib.get_real_name() if GLib.get_real_name() not in ("", "Unknown") else GLib.get_user_name())
        user.pack_start(ul, False, False, 0)
        bottom.pack_start(user, False, False, 0)
        for icon, tip, fn in (("power", "Power", lambda b: common.power_menu(self.shell, b, up=True)),
                              ("lock", "Lock screen", lambda b: (self.close_launcher(), util.in_thread(__import__("oudesktop.backends.power", fromlist=["x"]).lock))),
                              ("gear", "OU Settings", lambda b: (self.close_launcher(), common.open_settings()))):
            btn = Gtk.Button()
            btn.get_style_context().add_class("power")
            btn.set_relief(Gtk.ReliefStyle.NONE)
            btn.set_tooltip_text(tip)
            btn.add(icons.Icon(icon, 18))
            btn.connect("clicked", lambda b, f=fn: f(b))
            bottom.pack_end(btn, False, False, 0)
        root.pack_end(bottom, False, False, 0)
        self._load_apps()
        self._sync_chips()

    # -- data -------------------------------------------------------------------------------
    def _load_apps(self):
        for c in self.flow.get_children():
            c.destroy()
        self.entries = []
        seen = set()
        for app in Gio.AppInfo.get_all():
            if not isinstance(app, Gio.DesktopAppInfo) or not app.should_show():
                continue
            if app.get_id() in seen:
                continue
            seen.add(app.get_id())
            self.entries.append(AppEntry(app))
        for e in self.entries:
            child = Gtk.FlowBoxChild()
            child.entry = e
            b = Gtk.Button()
            b.get_style_context().add_class("app")
            b.set_relief(Gtk.ReliefStyle.NONE)
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            box.pack_start(common.app_image(e.app, 56), False, False, 0)
            lab = Gtk.Label(label=e.name)
            lab.set_line_wrap(True)
            lab.set_max_width_chars(14)
            lab.set_lines(2)
            lab.set_ellipsize(3)
            lab.set_justify(Gtk.Justification.CENTER)
            box.pack_start(lab, False, False, 0)
            b.add(box)
            b.set_tooltip_text(e.app.get_description() or e.name)
            b.connect("clicked", lambda _b, ent=e: self.launch(ent))
            b.connect("button-press-event", self._app_press, e)
            child.add(b)
            self.flow.add(child)
        self.flow.show_all()
        self.flow.invalidate_filter()

    def _usage(self, e: AppEntry) -> int:
        return int(self.cfg.get("launcher.usage", {}).get(e.app.get_id(), 0))

    def _filter(self, child) -> bool:
        e = child.entry
        if self.cat is not None and not (e.cats & self.cat):
            return False
        q = self.query
        return not q or all(tok in e.hay for tok in q.split())

    def _sort(self, a, b) -> int:
        ea, eb = a.entry, b.entry
        if self.query:
            qa = ea.name.lower().startswith(self.query)
            qb = eb.name.lower().startswith(self.query)
            if qa != qb:
                return -1 if qa else 1
        ua, ub = self._usage(ea), self._usage(eb)
        if ua != ub and self.cat is None and not self.query:
            return -1 if ua > ub else 1
        na, nb = ea.name.lower(), eb.name.lower()
        return (na > nb) - (na < nb)

    def _visible(self):
        return [c for c in self.flow.get_children() if c.get_child_visible() and self._filter(c)]

    def _refilter(self):
        self.flow.invalidate_filter()
        self.flow.invalidate_sort()
        self.empty.set_visible(not self._visible())

    def _on_search(self, entry):
        self.query = entry.get_text().strip().lower()
        self._refilter()

    def _set_cat(self, cats):
        self.cat = cats
        self._sync_chips()
        self._refilter()

    def _sync_chips(self):
        for b, cats in self._cat_buttons:
            ctx = b.get_style_context()
            (ctx.add_class if cats == self.cat else ctx.remove_class)("sel")

    # -- actions ----------------------------------------------------------------------------------
    def launch(self, e: AppEntry):
        self.close_launcher()
        try:
            e.app.launch([], Gdk.Display.get_default().get_app_launch_context())
        except GLib.Error as exc:
            util.log("launch failed:", exc.message)
            return
        usage = dict(self.cfg.get("launcher.usage", {}))
        usage[e.app.get_id()] = usage.get(e.app.get_id(), 0) + 1
        self.cfg.set("launcher.usage", usage)

    def _app_menu(self, entry: AppEntry) -> Gtk.Menu:
        """The right-click menu for an app tile."""
        filename = entry.app.get_filename() or ""
        target = appmanager.uninstall_argv_for_desktop(filename)
        menu = Gtk.Menu()
        menu.get_style_context().add_class("ou-menu")
        title = Gtk.MenuItem(label=entry.name)
        title.set_sensitive(False)
        menu.append(title)
        menu.append(Gtk.SeparatorMenuItem())
        if target:
            ident, argv = target
            item = Gtk.MenuItem(label="Uninstall program…")
            item.connect("activate", lambda *_: self._uninstall(entry.name, ident, argv))
            menu.append(item)
        else:
            item = Gtk.MenuItem(label="No package to uninstall")
            item.set_sensitive(False)
            menu.append(item)
        return menu

    def _app_press(self, widget, event, entry: AppEntry):
        """Right-click on an app tile: offer to uninstall it."""
        if event.button != 3:
            return False
        menu = self._app_menu(entry)
        menu.show_all()
        menu.attach_to_widget(widget, None)
        util.hold_menu(widget, menu)
        menu.popup_at_pointer(event)
        return True

    def _uninstall(self, name: str, ident: str, argv: list[str]):
        if not common.confirm(
            self,
            f"Uninstall {name}?",
            f"“{ident}” will be removed. Your personal files are kept.",
            "Uninstall",
        ):
            return
        self._busy = True

        def done(_code):
            self._busy = False
            self._load_apps()
            self._refilter()

        appmanager.CommandDialog(self, f"Uninstalling {name}", argv, on_done=done)

    def _launch_first(self):
        vis = self._visible()
        if vis:
            vis.sort(key=lambda c: (not c.entry.name.lower().startswith(self.query), -self._usage(c.entry), c.entry.name.lower()))
            self.launch(vis[0].entry)

    def _entry_key(self, _w, ev):
        if ev.keyval in (Gdk.KEY_Down, Gdk.KEY_Tab):
            vis = self._visible()
            if vis:
                vis[0].get_child().grab_focus()
            return True
        return False

    def _key(self, _w, ev):
        if ev.keyval == Gdk.KEY_Escape:
            if self.entry.get_text():
                self.entry.set_text("")
            else:
                self.close_launcher()
            return True
        focus = self.get_focus()
        if focus is not self.entry and ev.string and ev.string.isprintable() and not (ev.state & Gdk.ModifierType.CONTROL_MASK):
            self.entry.grab_focus()
            self.entry.set_position(-1)
        return False

    # -- show / hide -----------------------------------------------------------------------------------
    def open_launcher(self):
        g = common.geometry()
        panel_h = int(self.cfg.get("panel.height", 34)) if self.cfg.get("panel.enabled", True) else 0
        top = self.cfg.get("panel.position", "top") == "top"
        self.entry.set_text("")
        self.cat, self.query = None, ""
        self._sync_chips()
        self._load_apps()  # rescan: apps may have been installed while the shell was running
        self.flow.set_max_children_per_line(int(self.cfg.get("launcher.columns", 7)))
        self._refilter()
        h = g.height - panel_h
        self.set_size_request(g.width, h)
        self.resize(g.width, h)
        self.move(g.x, g.y + (panel_h if top else 0))
        self.show_all()
        self.empty.set_visible(not self._visible())
        self.present()
        self.entry.grab_focus()
        common.fade_in(self, 120)

    def close_launcher(self):
        if self.is_visible():
            self._hidden_at = time.monotonic()
            self.hide()

    def toggle(self):
        if self.is_visible():
            self.close_launcher()
        elif time.monotonic() - self._hidden_at > 0.25:
            self.open_launcher()

    def _focus_out(self, *_):
        def check():
            if (self.is_visible() and not self._busy and not self.has_toplevel_focus()
                    and Gtk.grab_get_current() is None):
                self.close_launcher()
            return False
        GLib.timeout_add(150, check)
        return False
