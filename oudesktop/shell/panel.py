"""The top (or bottom) panel: OU menu button, tasklist, tray, status cluster, clock."""

from __future__ import annotations

import os
import time

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Wnck", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Wnck  # noqa: E402

from .. import icons, tiling, util  # noqa: E402
from . import common  # noqa: E402
from .aipanel import AiPanel  # noqa: E402
from .workspaces import WorkspaceSwitcher  # noqa: E402

TASK_TYPES = (Wnck.WindowType.NORMAL, Wnck.WindowType.DIALOG, Wnck.WindowType.UTILITY)


class TaskButton(Gtk.Button):
    def __init__(self, win: Wnck.Window, panel: "Panel"):
        super().__init__()
        self.win, self.panel = win, panel
        self.get_style_context().add_class("task")
        self.set_relief(Gtk.ReliefStyle.NONE)
        box = Gtk.Box(spacing=6)
        self.img = Gtk.Image()
        self.label = Gtk.Label()
        self.label.set_ellipsize(3)  # end
        self.label.set_max_width_chars(20)
        self.label.set_width_chars(8)
        box.pack_start(self.img, False, False, 0)
        box.pack_start(self.label, True, True, 0)
        self.add(box)
        self.connect("button-press-event", self._press)
        self.update()
        win.connect("name-changed", lambda *_: self.update())
        win.connect("icon-changed", lambda *_: self.update_icon())
        win.connect("state-changed", lambda *_: self.update())

    def update_icon(self):
        pb = self.win.get_mini_icon()
        if pb is not None:
            scale = max(1, self.get_scale_factor())
            self.img.set_from_pixbuf(pb.scale_simple(16 * scale, 16 * scale, GdkPixbuf.InterpType.BILINEAR)
                                     if pb.get_width() != 16 * scale else pb)
            self.img.set_pixel_size(16)

    def update(self):
        self.label.set_text(self.win.get_name() or "")
        self.set_tooltip_text(self.win.get_name())
        self.update_icon()
        ctx = self.get_style_context()
        active = self.win.is_active()
        for cls, on in (("active", active), ("urgent", self.win.needs_attention() and not active)):
            (ctx.add_class if on else ctx.remove_class)(cls)
        self.label.set_opacity(0.6 if self.win.is_minimized() else 1.0)

    def _press(self, _w, ev):
        if ev.button == 1:
            t = ev.time or Gtk.get_current_event_time()
            if self.win.is_active() and not self.win.is_minimized():
                self.win.minimize()
            else:
                ws = self.win.get_workspace()
                if ws is not None and ws != self.win.get_screen().get_active_workspace():
                    ws.activate(t)
                self.win.activate(t)
            return True
        if ev.button == 2:
            self.win.close(ev.time)
            return True
        if ev.button == 3:
            menu = Wnck.ActionMenu.new(self.win)
            menu.get_style_context().add_class("ou-menu")
            menu.attach_to_widget(self, None)
            util.hold_menu(self, menu)
            menu.popup_at_widget(self, Gdk.Gravity.SOUTH_WEST if not self.panel.at_bottom else Gdk.Gravity.NORTH_WEST,
                                 Gdk.Gravity.NORTH_WEST if not self.panel.at_bottom else Gdk.Gravity.SOUTH_WEST, ev)
            return True
        return False


class TrayButton(Gtk.Button):
    def __init__(self, item, panel):
        super().__init__()
        self.item, self.panel = item, panel
        self.get_style_context().add_class("tray-item")
        self.set_relief(Gtk.ReliefStyle.NONE)
        self.img = Gtk.Image()
        self.add(self.img)
        self.connect("button-press-event", self._press)
        self.connect("scroll-event", lambda _w, ev: (item.scroll(1 if ev.direction == Gdk.ScrollDirection.DOWN else -1), True)[1])
        self.refresh()

    def refresh(self):
        pb = self.item.pixbuf(18, self.get_scale_factor())
        if pb:
            self.img.set_from_pixbuf(pb)
            self.img.set_pixel_size(18)
        title, text = self.item.tooltip
        self.set_tooltip_text(text or self.item.title)
        self.set_visible(self.item.status != "Passive")

    def _menu(self, ev):
        self.item.popup_menu(self, ev, up=self.panel.at_bottom)

    def _fallback(self, ev):
        # libappindicator items expose only a menu, so use their Open/Show
        # entry as the left-click action (falling back to the menu itself).
        self.item.open_from_menu(self, ev, up=self.panel.at_bottom)

    def _press(self, _w, ev):
        if ev.button == 1:
            # StatusNotifierItem: Activate is the left-click action unless the
            # item declares itself a menu (ItemIsMenu).
            if self.item.item_is_menu or not self.item.menu_path:
                if self.item.menu_path:
                    self._menu(ev)
                else:
                    self.item.activate(int(ev.x_root), int(ev.y_root))
            else:
                self.item.activate(int(ev.x_root), int(ev.y_root),
                                   on_error=lambda: self._fallback(ev))
        elif ev.button == 2:
            self.item.secondary_activate(int(ev.x_root), int(ev.y_root))
        elif ev.button == 3:
            if self.item.menu_path:
                self._menu(ev)
            else:
                self.item._call("ContextMenu", int(ev.x_root), int(ev.y_root))
        return True


class Panel(Gtk.Window):
    def __init__(self, shell):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.shell, self.cfg = shell, shell.cfg
        self.at_bottom = False
        self.tasks: dict[int, TaskButton] = {}
        self.tray_buttons: dict[str, TrayButton] = {}
        self.set_title("OU Panel")
        self.set_role("ou-panel")
        self.set_decorated(False)
        self.set_type_hint(Gdk.WindowTypeHint.DOCK)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.stick()
        self.set_resizable(False)
        self.get_style_context().add_class("ou-panel")
        common.enable_rgba(self)
        self._build()
        self.connect("map-event", lambda *_: GLib.idle_add(self._set_struts))
        self.get_screen().connect("monitors-changed", lambda *_: self.apply_config())
        self.get_screen().connect("size-changed", lambda *_: self.apply_config())
        self.cfg.connect("changed", lambda _c, s: s == "panel" and self.apply_config())
        self.shell.appearance.connect("theme-changed", lambda *_: self._update_status())

        svc = shell.services
        for d in (svc.net, svc.bt, svc.audio, svc.power):
            d.connect("changed", lambda *_: self._update_status())
        shell.notifier.connect("changed", lambda *_: self._update_badge())
        shell.tray.connect("item-added", lambda _t, it: self._tray_add(it))
        shell.tray.connect("item-changed", lambda _t, it: self._tray_changed(it))
        shell.tray.connect("item-removed", lambda _t, it: self._tray_remove(it))
        for it in shell.tray.items.values():
            if it.ready:
                self._tray_add(it)

        self._init_wnck()
        self.apply_config()
        self._update_status()
        self._clock_tick()
        GLib.timeout_add_seconds(1, self._clock_tick)

    # -- layout ------------------------------------------------------------------
    def _build(self):
        root = Gtk.Box(spacing=2)
        root.set_margin_start(6)
        root.set_margin_end(6)
        self.add(root)

        self.menu_btn = Gtk.Button()
        self.menu_btn.get_style_context().add_class("menu-button")
        self.menu_btn.set_relief(Gtk.ReliefStyle.NONE)
        mb = Gtk.Box(spacing=7)
        logo = os.path.join(util.DATA_DIR, "ou-logo.png")
        self.logo_img = Gtk.Image()
        try:
            self._logo_pb = GdkPixbuf.Pixbuf.new_from_file_at_size(logo, 48, 48)
            self.logo_img.set_from_pixbuf(self._logo_pb)
        except GLib.Error:
            self._logo_pb = None
            self.logo_img.set_from_icon_name("start-here", Gtk.IconSize.MENU)
        self.menu_label = Gtk.Label()
        mb.pack_start(self.logo_img, False, False, 0)
        mb.pack_start(self.menu_label, False, False, 0)
        self.menu_btn.add(mb)
        self.menu_btn.connect("clicked", lambda *_: self.shell.toggle_launcher())
        self.menu_btn.connect("button-press-event", self._menu_btn_press)
        root.pack_start(self.menu_btn, False, False, 0)

        self.ws_box = WorkspaceSwitcher(self.shell)
        root.pack_start(self.ws_box, False, False, 0)

        self.task_box = Gtk.Box(spacing=2)
        self.task_box.set_margin_start(8)
        root.pack_start(self.task_box, True, True, 0)

        self.tray_box = Gtk.Box(spacing=0)
        root.pack_end(self.tray_box, False, False, 0)  # placeholder reorder below
        root.remove(self.tray_box)

        right = Gtk.Box(spacing=0)
        self.tray_box = Gtk.Box(spacing=0)
        right.pack_start(self.tray_box, False, False, 0)

        self.ai_btn = Gtk.Button()
        self.ai_btn.set_relief(Gtk.ReliefStyle.NONE)
        ai_label = Gtk.Label()
        ai_label.set_markup('<span foreground="#ffffff" weight="bold">AI</span>')
        self.ai_btn.add(ai_label)
        self.ai_btn.set_tooltip_text("AI agents")
        self.ai_btn.connect("clicked", lambda *_: self.toggle_ai())
        right.pack_start(self.ai_btn, False, False, 0)
        self.ai_panel = AiPanel(self.shell)

        self.status_btn = Gtk.ToggleButton()
        self.status_btn.set_relief(Gtk.ReliefStyle.NONE)
        self.status_btn.get_style_context().add_class("status-cluster")
        sb = Gtk.Box(spacing=9)
        self.i_net = icons.Icon("wifi:3", 16)
        self.i_bt = icons.Icon("bluetooth", 16)
        self.i_vol = icons.Icon("speaker", 16)
        self.i_bat = icons.Icon("battery:100", 18)
        self.l_bat = Gtk.Label()
        self.l_bat.get_style_context().add_class("batt")
        for w in (self.i_net, self.i_bt, self.i_vol, self.i_bat, self.l_bat):
            sb.pack_start(w, False, False, 0)
        self.status_btn.add(sb)
        self.status_btn.connect("button-press-event", lambda _w, ev: (self.shell.toggle_quick("main"), True)[1])
        right.pack_start(self.status_btn, False, False, 0)

        self.clock_btn = Gtk.ToggleButton()
        self.clock_btn.set_relief(Gtk.ReliefStyle.NONE)
        cb = Gtk.Box(spacing=8)
        self.i_dnd = icons.Icon("bell-off", 14)
        self.clock_label = Gtk.Label()
        self.clock_label.get_style_context().add_class("clock")
        cb.pack_start(self.i_dnd, False, False, 0)
        cb.pack_start(self.clock_label, False, False, 0)
        self.clock_btn.add(cb)
        self.clock_btn.connect("button-press-event", lambda _w, ev: (self.shell.toggle_quick("main"), True)[1])
        right.pack_start(self.clock_btn, False, False, 0)

        self.power_btn = Gtk.Button()
        self.power_btn.set_relief(Gtk.ReliefStyle.NONE)
        self.power_btn.add(icons.Icon("power", 16))
        self.power_btn.set_tooltip_text("Power")
        self.power_btn.connect(
            "button-press-event",
            lambda w, ev: (common.power_menu(self.shell, w), True)[1] if ev.button == 1 else False,
        )
        right.pack_start(self.power_btn, False, False, 0)
        root.pack_end(right, False, False, 0)
        self.right_box = right
        root.show_all()
        self.i_dnd.set_no_show_all(True)

    def toggle_ai(self):
        if self.ai_panel.get_visible():
            self.ai_panel.hide()
            return
        self.ai_panel.refresh()
        self.ai_panel.position_near(self)
        self.ai_panel.show_all()
        self.ai_panel.present()

    def _menu_btn_press(self, _w, ev):
        if ev.button == 3:
            m = Gtk.Menu()
            m.get_style_context().add_class("ou-menu")
            layout = Gtk.MenuItem(label="Window Layout")
            layout.set_submenu(tiling.layout_menu(self.cfg))
            m.append(layout)
            m.append(Gtk.SeparatorMenuItem())
            for label, fn in (("OU Settings", lambda: common.open_settings()),
                              ("Appearance", lambda: common.open_settings("appearance")),
                              ("Panel preferences", lambda: common.open_settings("panel"))):
                mi = Gtk.MenuItem(label=label)
                mi.connect("activate", lambda _w, f=fn: f())
                m.append(mi)
            m.show_all()
            m.attach_to_widget(self.menu_btn, None)
            util.hold_menu(self.menu_btn, m)
            m.popup_at_widget(self.menu_btn, Gdk.Gravity.SOUTH_WEST, Gdk.Gravity.NORTH_WEST, ev)
            return True
        return False

    def apply_config(self):
        c = self.cfg.section("panel")
        if not c.get("enabled", True):
            self.hide()
            return
        g = common.geometry()
        h = int(c.get("height", 34))
        self.at_bottom = c.get("position", "top") == "bottom"
        ctx = self.get_style_context()
        ctx.remove_class("top" if self.at_bottom else "bottom")
        ctx.add_class("bottom" if self.at_bottom else "top")
        self.set_size_request(g.width, h)
        self.resize(g.width, h)
        self.move(g.x, g.y + g.height - h if self.at_bottom else g.y)
        self.menu_label.set_text(c.get("menu_label", "Applications"))
        self.menu_label.set_visible(bool(c.get("menu_label")))
        self.logo_img.set_visible(bool(c.get("menu_icon", True)))
        if self._logo_pb:
            px = max(16, min(h - 12, 26))
            self.logo_img.set_from_pixbuf(self._logo_pb.scale_simple(px, px, GdkPixbuf.InterpType.BILINEAR))
        self.ws_box.set_visible(bool(c.get("show_workspaces", True)))
        self.task_box.set_visible(bool(c.get("show_tasklist", True)))
        self.tray_box.set_visible(bool(c.get("show_tray", True)))
        self.status_btn.set_visible(bool(c.get("show_status", True)))
        self.i_bat.set_visible(bool(c.get("show_battery", True)))
        self.show()
        self._clock_tick()
        self._update_status()
        if self.get_realized():
            GLib.idle_add(self._set_struts)

    def _set_struts(self):
        h = self.get_allocated_height() or int(self.cfg.get("panel.height", 34))
        sw, sh = common.screen_size()
        g = common.geometry()
        if self.cfg.get("panel.position") == "bottom":
            common.set_struts(self, bottom=sh - (g.y + g.height) + h)
        else:
            common.set_struts(self, top=g.y + h)
        return False

    # -- clock / badge ------------------------------------------------------------
    def _clock_tick(self):
        fmt = self.cfg.get("panel.clock_format", "%a %d %b  %H:%M")
        self.clock_label.set_text(time.strftime(fmt))
        return True

    def _update_badge(self):
        self.i_dnd.set_visible(self.shell.notifier.dnd)

    # -- status cluster -------------------------------------------------------------
    def _update_status(self):
        svc = self.shell.services
        net, bt, au, pw = svc.net.state, svc.bt.state, svc.audio.state, svc.power.state
        if net.get("eth_state") == "connected":
            self.i_net.set_icon("ethernet")
            self.i_net.show()
        elif net.get("wifi_present") or net.get("available"):
            if not net.get("wifi_on"):
                self.i_net.set_icon("wifi-off")
            else:
                sig = net.get("wifi_signal", 0)
                self.i_net.set_icon("wifi:%d" % (3 if sig >= 66 else 2 if sig >= 40 else 1 if net.get("wifi_ssid") else 0))
            self.i_net.show()
        else:
            self.i_net.hide()
        self.i_bt.set_visible(bool(bt.get("available") and bt.get("powered")))
        self.i_bt.set_opacity(1.0 if bt.get("connected") else 0.55)
        if au.get("available"):
            v = au.get("volume", 0)
            self.i_vol.set_icon("speaker-muted" if au.get("muted") or v == 0 else "speaker-low" if v < 40 else "speaker")
            self.i_vol.show()
        else:
            self.i_vol.hide()
        bat = pw.get("battery", {})
        show_bat = bool(bat.get("present")) and self.cfg.get("panel.show_battery", True)
        self.i_bat.set_visible(show_bat)
        self.l_bat.set_visible(show_bat)
        if show_bat:
            self.i_bat.set_icon("battery:%d%s" % (bat["percent"], ":c" if bat.get("charging") else ""))
            self.l_bat.set_text("%d%%" % bat["percent"])
        self._update_badge()

    def set_quick_active(self, page: str | None):
        self.status_btn.set_active(page in ("main", "wifi", "lan", "bt", "sound"))
        self.clock_btn.set_active(page == "main")

    # -- tray -------------------------------------------------------------------------
    def _tray_add(self, item):
        if item.key in self.tray_buttons:
            return
        btn = TrayButton(item, self)
        self.tray_buttons[item.key] = btn
        self.tray_box.pack_start(btn, False, False, 0)
        btn.show_all()
        btn.set_visible(item.status != "Passive")

    def _tray_changed(self, item):
        btn = self.tray_buttons.get(item.key)
        if btn:
            btn.refresh()
        else:
            self._tray_add(item)

    def _tray_remove(self, item):
        btn = self.tray_buttons.pop(item.key, None)
        if btn:
            btn.destroy()

    # -- tasklist (libwnck) ---------------------------------------------------------------
    def _init_wnck(self):
        Wnck.set_client_type(Wnck.ClientType.PAGER)
        self.wscreen = Wnck.Screen.get_default()
        if self.wscreen is None:
            return
        self.wscreen.force_update()
        self.wscreen.connect("window-opened", lambda _s, w: self._win_opened(w))
        self.wscreen.connect("window-closed", lambda _s, w: self._win_closed(w))
        self.wscreen.connect("active-window-changed", lambda *_: [b.update() for b in self.tasks.values()])
        self.wscreen.connect("active-workspace-changed", lambda *_: self._sync_workspace())
        for w in self.wscreen.get_windows():
            self._win_opened(w)

    def _wanted(self, w) -> bool:
        return w.get_window_type() in TASK_TYPES and not w.is_skip_tasklist()

    def _win_opened(self, w):
        if not self._wanted(w) or w.get_xid() in self.tasks:
            return
        btn = TaskButton(w, self)
        self.tasks[w.get_xid()] = btn
        self.task_box.pack_start(btn, False, False, 0)
        btn.show_all()
        w.connect("workspace-changed", lambda *_: self._sync_workspace())

    def _win_closed(self, w):
        btn = self.tasks.pop(w.get_xid(), None)
        if btn:
            btn.destroy()

    def _sync_workspace(self):
        ws = self.wscreen.get_active_workspace()
        for xid, btn in self.tasks.items():
            btn.set_visible(btn.win.is_on_workspace(ws) if ws else True)
