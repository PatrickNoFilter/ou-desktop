"""Floating dock: pinned launchers + running apps, with intellihide / autohide."""

from __future__ import annotations

import os

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Wnck", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Wnck  # noqa: E402

from .. import util  # noqa: E402
from . import common  # noqa: E402

TASK_TYPES = (Wnck.WindowType.NORMAL, Wnck.WindowType.DIALOG, Wnck.WindowType.UTILITY)
MARGIN = 8


def app_new(desktop_id: str):
    """Gio.DesktopAppInfo.new() raises in PyGObject when the id does not exist."""
    try:
        return Gio.DesktopAppInfo.new(desktop_id)
    except TypeError:
        return None


def _keys_for(app: Gio.DesktopAppInfo) -> set[str]:
    keys = set()
    wm = app.get_startup_wm_class()
    if wm:
        keys.add(wm.lower())
    base = (app.get_id() or "").lower()
    if base.endswith(".desktop"):
        base = base[:-8]
    keys.add(base)
    keys.add(base.split(".")[-1])
    exe = app.get_executable()
    if exe:
        keys.add(os.path.basename(exe).lower())
    keys.discard("")
    return keys


class DockItem(Gtk.Button):
    def __init__(self, dock, entry):
        super().__init__()
        self.dock, self.entry = dock, entry
        self.set_relief(Gtk.ReliefStyle.NONE)
        self.set_can_focus(False)
        size = int(dock.cfg.get("dock.icon_size", 44))
        self.set_size_request(size + 10, size + 22)      # avoids a transient 1px allocation at startup
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        app = entry["app"]
        if app is not None:
            img = common.app_image(app, size)
        else:
            img = Gtk.Image()
            pb = entry["wins"][0].get_icon() if entry["wins"] else None
            if pb is not None:
                img.set_from_pixbuf(pb.scale_simple(size, size, 2))
            else:
                img.set_from_icon_name("application-x-executable", Gtk.IconSize.DIALOG)
                img.set_pixel_size(size)
        box.pack_start(img, False, False, 0)
        dots = Gtk.Box(spacing=3)
        dots.set_halign(Gtk.Align.CENTER)
        dots.set_size_request(-1, 6)
        n = min(len(entry["wins"]), 3)
        focused = any(w.is_active() for w in entry["wins"])
        for i in range(n):
            d = Gtk.Box()
            d.get_style_context().add_class("dot")
            if focused and i == 0:
                d.get_style_context().add_class("focused")
            dots.pack_start(d, False, False, 0)
        box.pack_start(dots, False, False, 0)
        self.add(box)
        name = app.get_name() if app else (entry["wins"][0].get_class_group_name() if entry["wins"] else "")
        self.set_tooltip_text(name)
        self.connect("button-press-event", self._press)

    def _press(self, _w, ev):
        if ev.button == 1:
            self.dock.activate_entry(self.entry, new=False, t=ev.time)
        elif ev.button == 2:
            self.dock.activate_entry(self.entry, new=True, t=ev.time)
        elif ev.button == 3:
            self.dock.item_menu(self, self.entry, ev)
        return True


class Dock(Gtk.Window):
    def __init__(self, shell):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.shell, self.cfg = shell, shell.cfg
        self.entries: list[dict] = []
        self._index: dict[str, Gio.DesktopAppInfo] = {}
        self._shown = True
        self._pos = 0.0           # 0 = fully shown, 1 = hidden
        self._anim = 0
        self._leave_since = 0.0
        self._last_rect = (0, 0, 0, 0)
        self.set_title("OU Dock")
        self.set_role("ou-dock")
        self.set_decorated(False)
        self.set_type_hint(Gdk.WindowTypeHint.DOCK)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.stick()
        self.set_resizable(False)
        self.set_accept_focus(False)
        self.get_style_context().add_class("ou-dock")
        common.enable_rgba(self)
        self.box = Gtk.Box(spacing=4)
        self.box.set_border_width(7)
        self.add(self.box)
        self.box.show()

        self.wscreen = Wnck.Screen.get_default()
        if self.wscreen:
            for sig in ("window-opened", "window-closed", "active-window-changed"):
                self.wscreen.connect(sig, lambda *_: self._queue_rebuild())
        self._rebuild_id = 0
        self._monitor = Gio.AppInfoMonitor.get()
        self._monitor.connect("changed", lambda *_: (self._index.clear(), self._queue_rebuild()))
        self.cfg.connect("changed", lambda _c, s: s == "dock" and self.apply_config())
        self.get_screen().connect("monitors-changed", lambda *_: self.apply_config())
        self.shell.appearance.connect("theme-changed", lambda *_: self._queue_rebuild())
        self.connect("size-allocate", lambda *_: self._place())
        GLib.timeout_add(220, self._poll)
        self.apply_config()

    # -- apps ---------------------------------------------------------------------
    def _app_index(self) -> dict:
        if not self._index:
            for app in Gio.AppInfo.get_all():
                if isinstance(app, Gio.DesktopAppInfo) and app.should_show():
                    for k in _keys_for(app):
                        self._index.setdefault(k, app)
        return self._index

    def _pinned_apps(self) -> list[Gio.DesktopAppInfo]:
        out, seen = [], set()
        for did in self.cfg.get("dock.pinned", []):
            app = app_new(did)
            if app is not None and app.get_id() not in seen:
                seen.add(app.get_id())
                out.append(app)
        return out

    def _task_windows(self):
        if not self.wscreen:
            return []
        return [w for w in self.wscreen.get_windows() if w.get_window_type() in TASK_TYPES and not w.is_skip_tasklist()]

    def _queue_rebuild(self):
        if not self._rebuild_id:
            self._rebuild_id = GLib.timeout_add(80, self._rebuild)

    def _rebuild(self):
        self._rebuild_id = 0
        for c in self.box.get_children():
            c.destroy()
        wins = self._task_windows()
        used = set()
        entries = []
        for app in self._pinned_apps():
            keys = _keys_for(app)
            mine = [w for w in wins if (w.get_class_group_name() or "").lower() in keys or (w.get_class_instance_name() or "").lower() in keys]
            used.update(w.get_xid() for w in mine)
            entries.append(dict(app=app, wins=mine, pinned=True, id=app.get_id()))
        if self.cfg.get("dock.show_running", True):
            groups: dict[str, list] = {}
            for w in wins:
                if w.get_xid() not in used:
                    groups.setdefault((w.get_class_group_name() or w.get_name()).lower(), []).append(w)
            if groups and entries:
                sep = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL if self._horizontal() else Gtk.Orientation.HORIZONTAL)
                self.box.pack_start(sep, False, False, 0)
            idx = self._app_index()
            for key, ws in groups.items():
                app = idx.get(key) or idx.get(key.split(".")[-1])
                entries.append(dict(app=app, wins=ws, pinned=False, id=app.get_id() if app else key))
        self.entries = entries
        # pinned first, then separator was inserted before running; rebuild order explicitly
        for c in self.box.get_children():
            self.box.remove(c)
        pinned = [e for e in entries if e["pinned"]]
        running = [e for e in entries if not e["pinned"]]
        for e in pinned:
            self.box.pack_start(DockItem(self, e), False, False, 0)
        if pinned and running:
            self.box.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL if self._horizontal() else Gtk.Orientation.HORIZONTAL), False, False, 0)
        for e in running:
            self.box.pack_start(DockItem(self, e), False, False, 0)
        self.box.show_all()
        self._place()
        return False

    def _horizontal(self) -> bool:
        return self.cfg.get("dock.position", "bottom") == "bottom"

    # -- actions ----------------------------------------------------------------------
    def activate_entry(self, entry, new: bool, t: int):
        wins, app = entry["wins"], entry["app"]
        if not wins or new:
            if app is not None:
                ctx = Gdk.Display.get_default().get_app_launch_context()
                try:
                    app.launch([], ctx)
                except GLib.Error as exc:
                    util.log("launch failed:", exc.message)
            return
        active = [w for w in wins if w.is_active()]
        if len(wins) == 1:
            w = wins[0]
            if w.is_active() and not w.is_minimized():
                w.minimize()
            else:
                w.activate(t or Gtk.get_current_event_time())
            return
        if active:
            i = wins.index(active[0])
            wins[(i + 1) % len(wins)].activate(t or Gtk.get_current_event_time())
        else:
            wins[0].activate(t or Gtk.get_current_event_time())

    def item_menu(self, widget, entry, ev):
        app = entry["app"]
        menu = Gtk.Menu()
        menu.get_style_context().add_class("ou-menu")
        def add(label, fn, sensitive=True):
            mi = Gtk.MenuItem(label=label)
            mi.set_sensitive(sensitive)
            mi.connect("activate", lambda *_: fn())
            menu.append(mi)
        if app:
            add(f"Open {app.get_name()}" if not entry["wins"] else "New window", lambda: self.activate_entry(entry, True, 0))
            for act in app.list_actions():
                add(app.get_action_name(act), lambda a=act: app.launch_action(a, Gdk.Display.get_default().get_app_launch_context()))
            menu.append(Gtk.SeparatorMenuItem())
            pinned = entry["pinned"]
            add("Unpin from dock" if pinned else "Pin to dock", lambda: self._toggle_pin(app, pinned))
        if entry["wins"]:
            add("Close" if len(entry["wins"]) == 1 else "Close all windows", lambda: [w.close(Gtk.get_current_event_time()) for w in entry["wins"]])
        menu.show_all()
        menu.attach_to_widget(widget, None)
        menu.connect("deactivate", lambda m: GLib.idle_add(m.destroy))
        horiz = self._horizontal()
        pos = self.cfg.get("dock.position", "bottom")
        anchor, own = ((Gdk.Gravity.NORTH, Gdk.Gravity.SOUTH) if pos == "bottom" else
                       (Gdk.Gravity.EAST, Gdk.Gravity.WEST) if pos == "left" else (Gdk.Gravity.WEST, Gdk.Gravity.EAST))
        menu.popup_at_widget(widget, anchor, own, ev)

    def _toggle_pin(self, app, pinned):
        aid = app.get_id()
        lst = list(self.cfg.get("dock.pinned", []))
        if pinned:
            lst = [x for x in lst if not (app_new(x) and app_new(x).get_id() == aid)]
        elif aid not in lst:
            lst.append(aid)
        self.cfg.set("dock.pinned", lst)

    # -- placement / hiding ---------------------------------------------------------------
    def apply_config(self):
        if not self.cfg.get("dock.enabled", True):
            self.hide()
            return
        horiz = self._horizontal()
        self.box.set_orientation(Gtk.Orientation.HORIZONTAL if horiz else Gtk.Orientation.VERTICAL)
        self.show()
        self._queue_rebuild()
        self._place()
        GLib.timeout_add(300, self._struts)

    def _struts(self):
        if not self.get_realized():
            return False
        pos = self.cfg.get("dock.position", "bottom")
        sw, sh = common.screen_size()
        g = common.geometry()
        w, h = self.get_allocated_width(), self.get_allocated_height()
        if self.cfg.get("dock.behavior") == "always" and self.cfg.get("dock.enabled", True):
            if pos == "bottom":
                common.set_struts(self, bottom=sh - (g.y + g.height) + h + 2 * MARGIN)
            elif pos == "left":
                common.set_struts(self, left=g.x + w + 2 * MARGIN)
            else:
                common.set_struts(self, right=sw - (g.x + g.width) + w + 2 * MARGIN)
        else:
            common.set_struts(self)
        return False

    def _rect_shown(self):
        g = common.geometry()
        panel_h = int(self.cfg.get("panel.height", 34)) if self.cfg.get("panel.enabled", True) else 0
        top_pan = self.cfg.get("panel.position", "top") == "top"
        w, h = max(self.get_allocated_width(), 60), max(self.get_allocated_height(), 40)
        pos = self.cfg.get("dock.position", "bottom")
        if pos == "bottom":
            x = g.x + (g.width - w) // 2
            y = g.y + g.height - h - MARGIN - (0 if top_pan else panel_h)
        elif pos == "left":
            x = g.x + MARGIN
            y = g.y + (g.height - h) // 2 + (panel_h // 2 if top_pan else -panel_h // 2)
        else:
            x = g.x + g.width - w - MARGIN
            y = g.y + (g.height - h) // 2 + (panel_h // 2 if top_pan else -panel_h // 2)
        return x, y, w, h

    def _place(self):
        x, y, w, h = self._rect_shown()
        self._last_rect = (x, y, w, h)
        g = common.geometry()
        pos = self.cfg.get("dock.position", "bottom")
        p = self._pos
        if pos == "bottom":
            y += int((g.y + g.height - y) * p)
        elif pos == "left":
            x -= int((x - g.x + w) * p)
        else:
            x += int((g.x + g.width - x) * p)
        self.move(x, y)
        GLib.timeout_add(250, self._struts) if not self._shown_once() else None

    def _shown_once(self):
        v = getattr(self, "_once", False)
        self._once = True
        return v

    def _animate(self, target: float):
        if self._anim:
            GLib.source_remove(self._anim)
        if not self.cfg.get("appearance.animations", True):
            self._pos = target
            self._place()
            return
        def step():
            d = target - self._pos
            if abs(d) < 0.06:
                self._pos = target
                self._anim = 0
                self._place()
                return False
            self._pos += d * 0.35
            self._place()
            return True
        self._anim = GLib.timeout_add(16, step)

    def _overlaps(self) -> bool:
        if not self.wscreen:
            return False
        x, y, w, h = self._last_rect
        ws = self.wscreen.get_active_workspace()
        for win in self.wscreen.get_windows():
            if win.get_window_type() != Wnck.WindowType.NORMAL or win.is_minimized() or win.is_skip_tasklist():
                continue
            if ws is not None and not win.is_on_workspace(ws):
                continue
            wx, wy, ww, wh = win.get_geometry()
            if wx < x + w and wx + ww > x and wy < y + h and wy + wh > y:
                return True
        return False

    def _poll(self):
        if not self.get_visible() and self.cfg.get("dock.enabled", True):
            return True
        mode = self.cfg.get("dock.behavior", "intellihide")
        want_hidden = False
        if mode != "always":
            px, py = common.pointer_position()
            x, y, w, h = self._last_rect
            g = common.geometry()
            pos = self.cfg.get("dock.position", "bottom")
            inside = x - 6 <= px <= x + w + 6 and y - 6 <= py <= y + h + 6
            if pos == "bottom":
                edge = py >= g.y + g.height - 2 and x - 60 <= px <= x + w + 60
            elif pos == "left":
                edge = px <= g.x + 1 and y - 60 <= py <= y + h + 60
            else:
                edge = px >= g.x + g.width - 2 and y - 60 <= py <= y + h + 60
            hovering = (inside and self._pos < 0.5) or edge
            hide_cond = (mode == "autohide") or (mode == "intellihide" and self._overlaps())
            want_hidden = hide_cond and not hovering
            import time
            if want_hidden:
                if self._pos < 0.5:
                    if not self._leave_since:
                        self._leave_since = time.monotonic()
                    if time.monotonic() - self._leave_since < 0.5:
                        want_hidden = False
                else:
                    self._leave_since = 0.0
            else:
                self._leave_since = 0.0
        target = 1.0 if want_hidden else 0.0
        if target != getattr(self, "_target", None):
            self._target = target
            self._animate(target)
        return True
