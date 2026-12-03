"""Helpers shared by the shell windows."""

from __future__ import annotations

import os
import subprocess

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
try:
    gi.require_version("GdkX11", "3.0")
    from gi.repository import GdkX11
except (ValueError, ImportError):  # pragma: no cover
    GdkX11 = None
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from .. import util  # noqa: E402
from ..backends import power  # noqa: E402


def primary_monitor() -> Gdk.Monitor:
    display = Gdk.Display.get_default()
    return display.get_primary_monitor() or display.get_monitor(0)


def geometry() -> Gdk.Rectangle:
    return primary_monitor().get_geometry()


def screen_size() -> tuple[int, int]:
    """Size of the whole X screen (struts are relative to it, not to one monitor)."""
    display = Gdk.Display.get_default()
    w = h = 0
    for i in range(display.get_n_monitors()):
        g = display.get_monitor(i).get_geometry()
        w, h = max(w, g.x + g.width), max(h, g.y + g.height)
    return w, h


def enable_rgba(win: Gtk.Window) -> bool:
    screen = win.get_screen()
    visual = screen.get_rgba_visual()
    if visual is not None and screen.is_composited():
        win.set_visual(visual)   # NOT app-paintable: GTK must still paint the CSS background
        return True
    return False


def set_struts(win: Gtk.Window, left=0, right=0, top=0, bottom=0, span=None) -> None:
    """Reserve screen space (EWMH _NET_WM_STRUT_PARTIAL) so maximised windows avoid the bar."""
    gdkwin = win.get_window()
    if gdkwin is None or GdkX11 is None or not isinstance(gdkwin, GdkX11.X11Window):
        return
    g = geometry()
    sw, sh = screen_size()
    x0, x1 = (span if span else (g.x, g.x + g.width - 1))
    y0, y1 = (span if span else (g.y, g.y + g.height - 1))
    vals = [left, right, top, bottom,
            y0 if left else 0, y1 if left else 0, y0 if right else 0, y1 if right else 0,
            x0 if top else 0, x1 if top else 0, x0 if bottom else 0, x1 if bottom else 0]
    xid = gdkwin.get_xid()
    if util.have("xprop"):
        util.run(["xprop", "-id", str(xid), "-f", "_NET_WM_STRUT_PARTIAL", "32c", "-set", "_NET_WM_STRUT_PARTIAL",
                  ",".join(str(v) for v in vals)])
        util.run(["xprop", "-id", str(xid), "-f", "_NET_WM_STRUT", "32c", "-set", "_NET_WM_STRUT",
                  ",".join(str(v) for v in vals[:4])])


def pointer_position() -> tuple[int, int]:
    seat = Gdk.Display.get_default().get_default_seat()
    _screen, x, y = seat.get_pointer().get_position()
    return x, y


def popup_hints(win: Gtk.Window, hint=Gdk.WindowTypeHint.UTILITY) -> None:
    """Undecorated, focusable, always-on-top, hidden from taskbar/pager."""
    win.set_decorated(False)
    win.set_skip_taskbar_hint(True)
    win.set_skip_pager_hint(True)
    win.set_keep_above(True)
    win.set_type_hint(hint)
    win.stick()
    win.set_resizable(False)


def fade_in(win: Gtk.Window, ms: int = 140) -> None:
    if not win.get_screen().is_composited():
        win.set_opacity(1.0)
        return
    steps = max(1, ms // 16)
    state = {"i": 0}
    win.set_opacity(0.0)
    def tick():
        state["i"] += 1
        win.set_opacity(min(1.0, state["i"] / steps))
        return state["i"] < steps
    GLib.timeout_add(16, tick)


def confirm(parent, title: str, text: str, ok_label: str) -> bool:
    dlg = Gtk.MessageDialog(transient_for=parent, modal=True, message_type=Gtk.MessageType.QUESTION,
                            buttons=Gtk.ButtonsType.NONE, text=title)
    dlg.format_secondary_text(text)
    dlg.add_button("Cancel", Gtk.ResponseType.CANCEL)
    dlg.add_button(ok_label, Gtk.ResponseType.OK)
    dlg.set_keep_above(True)
    resp = dlg.run()
    dlg.destroy()
    return resp == Gtk.ResponseType.OK


def open_settings(page: str = "") -> None:
    argv = ["ou-settings"] + ([page] if page else [])
    if not util.spawn(argv):
        local = os.path.join(util.ROOT_DIR, "bin", "ou-settings")
        util.spawn([local] + ([page] if page else []))


def power_menu(shell, widget: Gtk.Widget, up: bool = False) -> None:
    menu = Gtk.Menu()
    menu.get_style_context().add_class("ou-menu")
    def add(label, fn):
        mi = Gtk.MenuItem(label=label)
        mi.connect("activate", lambda *_: fn())
        menu.append(mi)
    add("Lock screen", lambda: util.in_thread(power.lock))
    add("Suspend", lambda: util.in_thread(power.suspend))
    menu.append(Gtk.SeparatorMenuItem())
    add("Log out…", lambda: confirm(None, "Log out?", "Your open applications will be closed.", "Log out") and shell.logout())
    add("Restart…", lambda: confirm(None, "Restart?", "The computer will restart now.", "Restart") and util.in_thread(power.reboot))
    add("Shut down…", lambda: confirm(None, "Shut down?", "The computer will power off now.", "Shut down") and util.in_thread(power.poweroff))
    menu.show_all()
    menu.attach_to_widget(widget, None)
    menu.connect("deactivate", lambda m: GLib.idle_add(m.destroy))
    anchor, own = ((Gdk.Gravity.NORTH_EAST, Gdk.Gravity.SOUTH_EAST) if up else (Gdk.Gravity.SOUTH_EAST, Gdk.Gravity.NORTH_EAST))
    menu.popup_at_widget(widget, anchor, own, None)


def load_gicon_image(gicon, size: int) -> Gtk.Image:
    img = Gtk.Image.new_from_gicon(gicon, Gtk.IconSize.DIALOG)
    img.set_pixel_size(size)
    return img


def app_image(appinfo, size: int) -> Gtk.Image:
    icon = appinfo.get_icon() if appinfo else None
    if icon is None:
        img = Gtk.Image.new_from_icon_name("application-x-executable", Gtk.IconSize.DIALOG)
    else:
        img = Gtk.Image.new_from_gicon(icon, Gtk.IconSize.DIALOG)
    img.set_pixel_size(size)
    return img
