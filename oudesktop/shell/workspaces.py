"""Workspace switcher for the panel: numbered pills with window dots.

The virtual desktops themselves are the window manager's (xfwm4 via EWMH);
libwnck tells us how many there are, their names and which windows live on
each one, and lets us switch, rename, add and remove them.
"""

from __future__ import annotations

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Wnck", "3.0")
from gi.repository import Gdk, Gtk, Wnck  # noqa: E402

from .. import tiling, util  # noqa: E402
from . import common  # noqa: E402

MAX_DOTS = 3
TASK_TYPES = (Wnck.WindowType.NORMAL, Wnck.WindowType.DIALOG, Wnck.WindowType.UTILITY)


def workspace_label(name: str | None, number: int) -> str:
    """Text on a workspace pill: its custom name, or its 1-based number.

    xfwm4 names workspaces "Workspace 1", "Workspace 2"… by default; those are
    not interesting, so the pill stays a compact number until one is renamed.
    """
    text = (name or "").strip()
    if not text or text == f"Workspace {number + 1}":
        return str(number + 1)
    return text


def dot_count(windows: int, limit: int = MAX_DOTS) -> int:
    """Dots drawn for a workspace: one per window, capped (the tooltip has the exact count)."""
    return max(0, min(windows, limit))


class WorkspaceButton(Gtk.Button):
    def __init__(self, ws: Wnck.Workspace, switcher: "WorkspaceSwitcher"):
        super().__init__()
        self.ws, self.switcher = ws, switcher
        self.set_relief(Gtk.ReliefStyle.NONE)
        self.set_can_focus(False)
        self.get_style_context().add_class("workspace")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        self.num = Gtk.Label()
        self.num.get_style_context().add_class("ws-num")
        self.num.set_ellipsize(3)  # end
        self.num.set_max_width_chars(10)
        box.pack_start(self.num, False, False, 0)
        self.dots = Gtk.Box(spacing=2)
        self.dots.set_halign(Gtk.Align.CENTER)
        self.dots.set_size_request(-1, 3)
        box.pack_start(self.dots, False, False, 0)
        self.add(box)
        self.connect("button-press-event", self._press)
        self.connect("scroll-event", self._scroll)
        self.update()

    def update(self):
        label = workspace_label(self.ws.get_name(), self.ws.get_number())
        count = self.switcher.windows_on(self.ws)
        active = self.switcher.active_workspace()
        is_active = active is not None and active.get_number() == self.ws.get_number()
        ctx = self.get_style_context()
        for cls, on in (("active", is_active), ("empty", count == 0)):
            (ctx.add_class if on else ctx.remove_class)(cls)
        self.num.set_text(label)
        for child in self.dots.get_children():
            child.destroy()
        for _ in range(dot_count(count)):
            dot = Gtk.Box()
            dot.get_style_context().add_class("ws-dot")
            self.dots.pack_start(dot, False, False, 0)
        self.dots.show_all()
        windows = "%d window%s" % (count, "" if count == 1 else "s")
        pref = tiling.workspace_layout(self.switcher.shell.cfg, self.ws.get_number())
        layout = "" if pref == "auto" else " · layout: %s" % tiling.layout_label(pref)
        self.set_tooltip_text("%s · %s%s\nClick to switch, scroll to cycle, right-click for options"
                              % (label, windows, layout))
        self.show_all()

    def _press(self, _w, ev):
        if ev.button == 1:
            self.ws.activate(ev.time or Gtk.get_current_event_time())
            return True
        if ev.button == 3:
            self.switcher.menu(self, self.ws, ev)
            return True
        return False

    def _scroll(self, _w, ev):
        step = -1 if ev.direction == Gdk.ScrollDirection.UP else 1 if ev.direction == Gdk.ScrollDirection.DOWN else 0
        if not step:
            return False
        self.switcher.cycle(step)
        return True


class WorkspaceSwitcher(Gtk.Box):
    """Compact workspace pager: one pill per workspace."""

    def __init__(self, shell):
        super().__init__(spacing=2)
        self.shell = shell
        self.get_style_context().add_class("workspaces")
        self._buttons: list[WorkspaceButton] = []
        self._hooked: set[int] = set()
        self.screen: Wnck.Screen | None = None
        Wnck.set_client_type(Wnck.ClientType.PAGER)
        self.screen = Wnck.Screen.get_default()
        if self.screen is not None:
            self.screen.force_update()
            for sig, cb in (("workspace-created", self._changed),
                            ("workspace-destroyed", self._changed),
                            ("active-workspace-changed", self._changed),
                            ("window-manager-changed", self._changed),
                            ("window-opened", self._win_opened),
                            ("window-closed", self._win_closed)):
                self.screen.connect(sig, cb)
            for win in self.screen.get_windows():
                self._hook(win)
        self.rebuild()

    # -- model ---------------------------------------------------------------------
    def active_workspace(self):
        return self.screen.get_active_workspace() if self.screen else None

    def spaces(self) -> list[Wnck.Workspace]:
        return self.screen.get_workspaces() if self.screen else []

    def windows_on(self, ws: Wnck.Workspace) -> int:
        if self.screen is None:
            return 0
        return sum(1 for w in self.screen.get_windows()
                   if w.get_window_type() in TASK_TYPES and not w.is_skip_tasklist()
                   and w.is_on_workspace(ws))

    def cycle(self, step: int):
        spaces = self.spaces()
        active = self.active_workspace()
        numbers = [ws.get_number() for ws in spaces]
        if active is None or active.get_number() not in numbers or len(spaces) < 2:
            return
        target = spaces[(numbers.index(active.get_number()) + step) % len(spaces)]
        target.activate(Gtk.get_current_event_time())

    # -- view ----------------------------------------------------------------------
    def rebuild(self):
        for btn in self._buttons:
            btn.destroy()
        self._buttons = []
        for ws in self.spaces():
            btn = WorkspaceButton(ws, self)
            self._buttons.append(btn)
            self.pack_start(btn, False, False, 0)
            btn.show_all()

    def _changed(self, *_args):
        self.rebuild()

    def _hook(self, win: Wnck.Window):
        xid = win.get_xid()
        if xid in self._hooked:
            return
        self._hooked.add(xid)
        win.connect("workspace-changed", lambda *_: self.rebuild())

    def _win_opened(self, _screen, win: Wnck.Window):
        self._hook(win)
        self.rebuild()

    def _win_closed(self, _screen, win: Wnck.Window):
        self._hooked.discard(win.get_xid())
        self.rebuild()

    # -- actions -------------------------------------------------------------------
    def menu(self, widget: Gtk.Widget, ws: Wnck.Workspace, ev: Gdk.Event):
        if self.screen is None:
            return
        menu = Gtk.Menu()
        menu.get_style_context().add_class("ou-menu")
        rename = Gtk.MenuItem(label="Rename Workspace…")
        rename.connect("activate", lambda *_: self.rename(ws))
        menu.append(rename)
        layout = Gtk.MenuItem(label="Default Layout")
        layout.set_submenu(self._layout_menu(ws))
        menu.append(layout)
        menu.append(Gtk.SeparatorMenuItem())
        add = Gtk.MenuItem(label="Add Workspace")
        add.connect("activate", lambda *_: self.screen.change_workspace_count(self.screen.get_workspace_count() + 1))
        menu.append(add)
        remove = Gtk.MenuItem(label="Remove Last Workspace")
        remove.set_sensitive(self.screen.get_workspace_count() > 1)
        remove.connect("activate", lambda *_: self.remove_last())
        menu.append(remove)
        menu.show_all()
        menu.attach_to_widget(widget, None)
        util.hold_menu(widget, menu)
        up = bool(getattr(getattr(self.shell, "panel", None), "at_bottom", False))
        anchor, own = ((Gdk.Gravity.NORTH_WEST, Gdk.Gravity.SOUTH_WEST) if up
                       else (Gdk.Gravity.SOUTH_WEST, Gdk.Gravity.NORTH_WEST))
        menu.popup_at_widget(widget, anchor, own, ev)

    def _layout_menu(self, ws: Wnck.Workspace) -> Gtk.Menu:
        sub = Gtk.Menu()
        sub.get_style_context().add_class("ou-menu")
        current = tiling.workspace_layout(self.shell.cfg, ws.get_number())
        first = None
        for spec, label in tiling.LAYOUTS:
            item = Gtk.RadioMenuItem.new_with_label_from_widget(first, label)
            first = first or item
            if spec == current:
                item.set_active(True)
            item.connect("activate", lambda _w, s=spec: self._pick_layout(ws, s))
            sub.append(item)
        sub.show_all()
        return sub

    def _pick_layout(self, ws: Wnck.Workspace, spec: str):
        """Set a workspace's default layout, tiling it now when it is the active one."""
        tiling.set_workspace_layout(self.shell.cfg, ws.get_number(), spec)
        active = self.active_workspace()
        if active is not None and active.get_number() == ws.get_number():
            tiling.run(spec)
        self.rebuild()

    def rename(self, ws: Wnck.Workspace):
        parent = self.get_toplevel()
        dlg = Gtk.Dialog(title="Rename Workspace",
                         transient_for=parent if isinstance(parent, Gtk.Window) else None,
                         modal=True)
        dlg.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Rename", Gtk.ResponseType.OK)
        dlg.set_default_response(Gtk.ResponseType.OK)
        entry = Gtk.Entry()
        entry.set_text(ws.get_name() or "")
        entry.set_activates_default(True)
        dlg.get_content_area().add(entry)
        dlg.show_all()
        resp = dlg.run()
        text = entry.get_text().strip()
        dlg.destroy()
        if resp == Gtk.ResponseType.OK:
            ws.change_name(text)
            self.rebuild()

    def remove_last(self):
        if self.screen is None:
            return
        count = self.screen.get_workspace_count()
        if count <= 1:
            return
        last = self.screen.get_workspace(count - 1)
        windows = self.windows_on(last) if last is not None else 0
        if windows and not common.confirm(
                None, "Remove workspace?",
                "The %d open window%s on it will move to another workspace."
                % (windows, "" if windows == 1 else "s"),
                "Remove"):
            return
        self.screen.change_workspace_count(count - 1)
