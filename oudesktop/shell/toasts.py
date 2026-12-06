"""Heads-up notification popups that stack in a screen corner."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from .. import icons  # noqa: E402
from . import common  # noqa: E402

WIDTH = 380
GAP = 10


def notification_icon(n, size: int) -> Gtk.Image:
    """Image for a Notification: its pixbuf hint, icon name / file, or a generic bell."""
    img = Gtk.Image()
    if n.image is not None:
        w = n.image.get_width() or 1
        img.set_from_pixbuf(n.image.scale_simple(size, int(size * n.image.get_height() / w), 2))
    elif n.icon and n.icon.startswith("/"):
        try:
            from gi.repository import GdkPixbuf
            img.set_from_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_size(n.icon, size, size))
        except GLib.Error:
            img.set_from_icon_name("dialog-information", Gtk.IconSize.DIALOG)
    elif n.icon.startswith("file://"):
        from gi.repository import Gio, GdkPixbuf
        try:
            img.set_from_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_size(Gio.File.new_for_uri(n.icon).get_path(), size, size))
        except GLib.Error:
            img.set_from_icon_name("dialog-information", Gtk.IconSize.DIALOG)
    else:
        name = n.icon or (n.desktop_entry or "").replace(".desktop", "") or "dialog-information"
        theme = Gtk.IconTheme.get_default()
        if not theme.has_icon(name):
            name = "dialog-information"
        img.set_from_icon_name(name, Gtk.IconSize.DIALOG)
    img.set_pixel_size(size)
    return img


class Toast(Gtk.Window):
    def __init__(self, manager, n):
        super().__init__(type=Gtk.WindowType.POPUP)
        self.manager, self.n, self.nid = manager, n, n.id
        self.set_accept_focus(False)
        self.set_resizable(False)
        self.set_default_size(WIDTH, -1)
        self.set_size_request(WIDTH, -1)
        self.set_skip_taskbar_hint(True)
        self.set_keep_above(True)
        ctx = self.get_style_context()
        ctx.add_class("ou-toast")
        if n.urgency >= 2:
            ctx.add_class("critical")
        common.enable_rgba(self)
        self._timer = 0
        self._hover = False

        eb = Gtk.EventBox()
        eb.add_events(Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK | Gdk.EventMask.BUTTON_PRESS_MASK)
        eb.connect("enter-notify-event", lambda *_: self._set_hover(True))
        eb.connect("leave-notify-event", lambda *_: self._set_hover(False))
        eb.connect("button-press-event", self._clicked)
        self.add(eb)
        outer = Gtk.Box(spacing=12)
        outer.set_border_width(12)
        eb.add(outer)
        outer.pack_start(notification_icon(n, 44), False, False, 0)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        outer.pack_start(col, True, True, 0)
        app = Gtk.Label(label=n.app, xalign=0)
        app.get_style_context().add_class("app-name")
        col.pack_start(app, False, False, 0)
        summ = Gtk.Label(label=n.summary, xalign=0)
        summ.set_line_wrap(True)
        summ.set_max_width_chars(30)
        summ.set_ellipsize(3)
        summ.get_style_context().add_class("summary")
        col.pack_start(summ, False, False, 0)
        if n.body:
            body = Gtk.Label(xalign=0)
            body.set_markup(n.body)
            body.set_line_wrap(True)
            body.set_max_width_chars(32)
            body.set_lines(4)
            body.set_ellipsize(3)
            body.get_style_context().add_class("body")
            col.pack_start(body, False, False, 2)
        acts = [(k, l) for k, l in n.actions if k != "default"]
        if acts:
            row = Gtk.Box(spacing=6)
            for key, label in acts[:3]:
                b = Gtk.Button(label=label)
                b.get_style_context().add_class("action")
                b.connect("clicked", lambda _b, k=key: manager.center.invoke(self.nid, k))
                row.pack_start(b, False, False, 0)
            col.pack_start(row, False, False, 6)
        self.show_all()
        self._arm()

    def _arm(self):
        n = self.n
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
        if n.urgency >= 2 or n.timeout == 0:
            return
        ms = n.timeout if n.timeout > 0 else int(self.manager.cfg.get("notifications.timeout", 6)) * 1000
        self._timer = GLib.timeout_add(ms, self._expire)

    def _expire(self):
        self._timer = 0
        if self._hover:
            self._arm()
            return False
        self.manager.center.popup_expired(self.nid)
        return False

    def _set_hover(self, on):
        self._hover = on

    def _clicked(self, _w, ev):
        if ev.button == 1:
            if any(k == "default" for k, _ in self.n.actions):
                self.manager.center.invoke(self.nid, "default")
            else:
                self.manager.center.popup_expired(self.nid)
        elif ev.button == 3:
            self.manager.center.close(self.nid)
        return True

    def dispose(self):
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
        self.destroy()


class ToastManager:
    def __init__(self, shell):
        self.shell, self.cfg, self.center = shell, shell.cfg, shell.notifier
        self.toasts: dict[int, Toast] = {}
        self.center.connect("added", self._on_added)
        self.center.connect("popup-closed", self._on_closed)
        self.center.connect("removed", self._on_closed)
        self.cfg.connect("changed", lambda _c, s: s == "notifications" and self.layout())

    def _on_added(self, _c, n):
        old = self.toasts.pop(n.id, None)
        if old:
            old.dispose()
        quick = getattr(self.shell, "quick", None)
        if not n.popup or (quick is not None and quick.is_visible()):
            self.layout()          # the Quick Panel already shows it
            return
        self.toasts[n.id] = Toast(self, n)
        while len(self.toasts) > 4:
            self.center.popup_expired(next(iter(self.toasts)))
        self.layout()

    def dismiss_all(self):
        """Hide every heads-up (they stay in the Quick Panel history)."""
        for nid in list(self.toasts):
            self.center.popup_expired(nid)

    def _on_closed(self, _c, nid):
        t = self.toasts.pop(nid, None)
        if t:
            t.dispose()
        self.layout()

    def layout(self):
        g = common.geometry()
        pos = self.cfg.get("notifications.position", "top-right")
        panel_h = int(self.cfg.get("panel.height", 34)) if self.cfg.get("panel.enabled", True) else 0
        at_bottom_panel = self.cfg.get("panel.position") == "bottom"
        top_inset = panel_h + 10 if not at_bottom_panel else 10
        bottom_inset = panel_h + 10 if at_bottom_panel else 10
        right = "right" in pos
        from_top = "top" in pos
        y = g.y + top_inset if from_top else g.y + g.height - bottom_inset
        for nid in list(self.toasts):
            t = self.toasts[nid]
            _, nat = t.get_preferred_height()
            h = max(nat, 70)
            tw = max(t.get_preferred_width()[1], WIDTH)
            x = g.x + g.width - tw - 12 if right else g.x + 12
            if from_top:
                t.move(x, y)
                y += h + GAP
            else:
                y -= h
                t.move(x, y)
                y -= GAP
