"""Android-style Quick Panel: tiles, sliders, detail pages and notifications."""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from datetime import datetime

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from .. import icons, util  # noqa: E402
from ..backends import bluetooth, network  # noqa: E402
from ..util import human_time  # noqa: E402
from . import common  # noqa: E402
from .toasts import notification_icon  # noqa: E402

WIDTH = 450
UPDATE_ID = "org.ouos.OUUpdateManager"


def scroller(child, max_h: int, min_h: int = 0) -> Gtk.ScrolledWindow:
    sw = Gtk.ScrolledWindow()
    sw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    sw.set_propagate_natural_height(True)
    sw.set_max_content_height(max_h)
    sw.set_min_content_height(min_h)
    sw.set_shadow_type(Gtk.ShadowType.NONE)
    sw.add(child)
    return sw


def round_button(icon: str, tip: str, cb) -> Gtk.Button:
    b = Gtk.Button()
    b.get_style_context().add_class("round")
    b.set_relief(Gtk.ReliefStyle.NONE)
    b.add(icons.Icon(icon, 18))
    b.set_tooltip_text(tip)
    b.connect("clicked", lambda *_: cb(b))
    return b


class Tile(Gtk.EventBox):
    def __init__(self, tid: str, on_toggle, on_more=None):
        super().__init__()
        self.tid = tid
        self.get_style_context().add_class("ou-tile")
        self.set_above_child(False)
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        box = Gtk.Box(spacing=9)
        box.set_border_width(9)
        self.add(box)
        bub = Gtk.Box()
        bub.get_style_context().add_class("bubble")
        bub.set_size_request(38, 38)
        self.icon = icons.Icon("wifi", 20)
        self.icon.set_halign(Gtk.Align.CENTER)
        self.icon.set_valign(Gtk.Align.CENTER)
        bub.pack_start(self.icon, True, True, 0)
        box.pack_start(bub, False, False, 0)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        col.set_valign(Gtk.Align.CENTER)
        self.title = Gtk.Label(xalign=0)
        self.title.get_style_context().add_class("tile-title")
        self.title.set_ellipsize(3)
        self.sub = Gtk.Label(xalign=0)
        self.sub.get_style_context().add_class("tile-sub")
        self.sub.set_ellipsize(3)
        col.pack_start(self.title, False, False, 0)
        col.pack_start(self.sub, False, False, 0)
        box.pack_start(col, True, True, 0)
        self.more = None
        if on_more:
            self.more = Gtk.Button()
            self.more.get_style_context().add_class("ou-tile-more")
            self.more.set_relief(Gtk.ReliefStyle.NONE)
            self.more.add(icons.Icon("chevron-right", 16))
            self.more.set_valign(Gtk.Align.CENTER)
            self.more.connect("clicked", lambda *_: on_more())
            box.pack_end(self.more, False, False, 0)
        self.connect("button-press-event", lambda _w, ev: (on_toggle() if ev.button == 1 else (on_more() if on_more else None), True)[1])
        self.show_all()

    def set_state(self, on: bool, title: str, sub: str, icon: str, available: bool = True):
        ctx = self.get_style_context()
        (ctx.add_class if on and available else ctx.remove_class)("on")
        (ctx.remove_class if available else ctx.add_class)("unavailable")
        self.title.set_text(title)
        self.sub.set_text(sub)
        self.sub.set_visible(bool(sub))
        self.icon.set_icon(icon)


class DetailPage(Gtk.Box):
    """Sub-page with a back button, a title, optional header widget and a scrolled body."""

    def __init__(self, panel, title: str, switch: bool = False, max_h: int = 360):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.panel = panel
        head = Gtk.Box(spacing=8)
        back = round_button("chevron-left", "Back", lambda _b: panel.show_page("main"))
        head.pack_start(back, False, False, 0)
        lab = Gtk.Label(label=title, xalign=0)
        lab.get_style_context().add_class("section-title")
        head.pack_start(lab, True, True, 0)
        self.switch = None
        if switch:
            self.switch = Gtk.Switch()
            self.switch.set_valign(Gtk.Align.CENTER)
            head.pack_end(self.switch, False, False, 0)
        self.head = head
        self.pack_start(head, False, False, 0)
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.pack_start(scroller(self.body, max_h, 120), True, True, 0)
        self.footer = Gtk.Box(spacing=6)
        self.pack_end(self.footer, False, False, 0)

    def clear(self):
        if getattr(self, "_spinner", None) is not None:
            self._spinner.stop()
            self._spinner = None
        for c in self.body.get_children():
            c.destroy()

    def message(self, text: str, busy: bool = False):
        """Replace the body with a message; busy adds a rotating spinner."""
        self.clear()
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.set_halign(Gtk.Align.CENTER)
        row.set_margin_top(24)
        row.set_margin_bottom(24)
        if busy:
            spinner = Gtk.Spinner()
            spinner.start()
            self._spinner = spinner
            row.pack_start(spinner, False, False, 0)
        lab = Gtk.Label(label=text)
        lab.get_style_context().add_class("dim")
        row.pack_start(lab, False, False, 0)
        row.show_all()
        self.body.pack_start(row, False, False, 0)

    def add_footer_button(self, label: str, cb, icon: str | None = None):
        b = Gtk.Button()
        b.get_style_context().add_class("flat-btn")
        b.set_relief(Gtk.ReliefStyle.NONE)
        row = Gtk.Box(spacing=6)
        if icon:
            row.pack_start(icons.Icon(icon, 16), False, False, 0)
        row.pack_start(Gtk.Label(label=label), False, False, 0)
        b.add(row)
        b.connect("clicked", lambda *_: cb())
        b.show_all()
        self.footer.pack_start(b, False, False, 0)
        return b


class QuickPanel(Gtk.Window):
    def __init__(self, shell):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.shell, self.cfg = shell, shell.cfg
        self.svc, self.center = shell.services, shell.notifier
        self.page = "main"
        self._updating = False
        self._block = 0
        self._hidden_at = 0.0
        self._drag = {"vol": False, "bri": False}
        self.tiles: dict[str, Tile] = {}
        self.set_title("OU Quick Panel")
        common.popup_hints(self)
        self.set_accept_focus(True)
        self.get_style_context().add_class("ou-qs")
        common.enable_rgba(self)
        self._pointer_inside = False
        self.connect("enter-notify-event", lambda *_: setattr(self, "_pointer_inside", True))
        self.connect("leave-notify-event", lambda *_: setattr(self, "_pointer_inside", False))
        self.connect("focus-out-event", self._focus_out)
        self.connect("key-press-event", lambda _w, ev: (self.close_panel(), True)[1] if ev.keyval == Gdk.KEY_Escape else False)
        self.connect("delete-event", lambda *_: (self.close_panel(), True)[1])

        self.stack = Gtk.Stack()
        self.stack.set_transition_duration(180)
        self.stack.set_interpolate_size(True)
        self.stack.set_vhomogeneous(False)
        self.stack.set_hhomogeneous(True)
        self.stack.set_size_request(WIDTH - 32, -1)
        self.stack.set_border_width(16)
        self.add(self.stack)

        self._build_main()
        self._build_wifi()
        self._build_lan()
        self._build_bt()
        self._build_sound()
        self.stack.show_all()

        for d in (self.svc.net, self.svc.bt, self.svc.audio, self.svc.power, self.svc.bright):
            d.connect("changed", lambda *_: self.refresh())
        self.center.connect("changed", lambda *_: self._rebuild_notifications())
        shell.tray.connect("item-added", lambda *_: self._refresh_updates())
        shell.tray.connect("item-changed", lambda *_: self._refresh_updates())
        shell.tray.connect("item-removed", lambda *_: self._refresh_updates())
        self.cfg.connect("changed", self._on_cfg)
        shell.appearance.connect("theme-changed", lambda *_: self.refresh())
        self._rebuild_tiles()
        self.refresh()
        self._rebuild_notifications()
        GLib.timeout_add_seconds(10, self._tick_clock)
        self._tick_clock()

    # ------------------------------------------------------------------ main page
    def _build_main(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        # header
        head = Gtk.Box(spacing=8)
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.big_clock = Gtk.Label(xalign=0)
        self.big_clock.get_style_context().add_class("big-clock")
        self.date_label = Gtk.Label(xalign=0)
        self.date_label.get_style_context().add_class("date")
        left.pack_start(self.big_clock, False, False, 0)
        left.pack_start(self.date_label, False, False, 0)
        head.pack_start(left, True, True, 0)
        hb = Gtk.Box(spacing=6)
        hb.set_valign(Gtk.Align.START)
        self.batt_chip = Gtk.Box(spacing=5)
        self.batt_icon = icons.Icon("battery:80", 18)
        self.batt_label = Gtk.Label()
        self.batt_chip.pack_start(self.batt_icon, False, False, 0)
        self.batt_chip.pack_start(self.batt_label, False, False, 0)
        self.batt_chip.set_valign(Gtk.Align.CENTER)
        self.batt_chip.set_no_show_all(True)
        hb.pack_start(self.batt_chip, False, False, 4)
        hb.pack_start(round_button("calendar", "Calendar", lambda _b: self._toggle_calendar()), False, False, 0)
        hb.pack_start(round_button("gear", "OU Settings", lambda _b: (self.close_panel(), common.open_settings())), False, False, 0)
        hb.pack_start(round_button("power", "Power", lambda b: common.power_menu(self.shell, b)), False, False, 0)
        head.pack_end(hb, False, False, 0)
        page.pack_start(head, False, False, 0)

        # the calendar lives in the main panel, merged with the clock; it is
        # a "peek": shown on demand and hidden again after two seconds
        self.main_calendar = Gtk.Calendar()
        self.main_calendar.set_margin_top(4)
        self.calendar_revealer = Gtk.Revealer()
        self.calendar_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
        self.calendar_revealer.add(self.main_calendar)
        self.calendar_revealer.set_reveal_child(False)
        page.pack_start(self.calendar_revealer, False, False, 0)


        self.grid = Gtk.Grid(column_spacing=6, row_spacing=6, column_homogeneous=True)
        page.pack_start(self.grid, False, False, 0)

        # sliders
        self.sliders = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.bri_row = Gtk.Box(spacing=12)
        self.bri_icon = icons.Icon("sun", 20)
        self.bri_scale = self._scale("bri")
        self.bri_row.pack_start(self.bri_icon, False, False, 0)
        self.bri_row.pack_start(self.bri_scale, True, True, 0)
        self.vol_row = Gtk.Box(spacing=12)
        self.vol_btn = Gtk.Button()
        self.vol_btn.set_relief(Gtk.ReliefStyle.NONE)
        self.vol_icon = icons.Icon("speaker", 20)
        self.vol_btn.add(self.vol_icon)
        self.vol_btn.get_style_context().add_class("ou-tile-more")
        self.vol_btn.connect("clicked", lambda *_: self.svc.toggle_mute())
        self.vol_scale = self._scale("vol")
        more = Gtk.Button()
        more.set_relief(Gtk.ReliefStyle.NONE)
        more.get_style_context().add_class("ou-tile-more")
        more.add(icons.Icon("chevron-right", 16))
        more.connect("clicked", lambda *_: self.show_page("sound"))
        self.vol_row.pack_start(self.vol_btn, False, False, 0)
        self.vol_row.pack_start(self.vol_scale, True, True, 0)
        self.vol_row.pack_start(more, False, False, 0)
        self.sliders.pack_start(self.bri_row, False, False, 0)
        self.sliders.pack_start(self.vol_row, False, False, 0)
        page.pack_start(self.sliders, False, False, 2)

        self.updates_slot = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(self.updates_slot, False, False, 0)

        # notifications
        self.notif_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        nh = Gtk.Box()
        t = Gtk.Label(label="Notifications", xalign=0)
        t.get_style_context().add_class("section-title")
        nh.pack_start(t, True, True, 0)
        self.clear_btn = Gtk.Button(label="Clear all")
        self.clear_btn.get_style_context().add_class("flat-btn")
        self.clear_btn.set_relief(Gtk.ReliefStyle.NONE)
        self.clear_btn.connect("clicked", lambda *_: self.center.clear_all())
        nh.pack_end(self.clear_btn, False, False, 0)
        self.notif_wrap.pack_start(nh, False, False, 0)
        self.notif_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.notif_wrap.pack_start(self.notif_list, False, False, 0)
        page.pack_start(self.notif_wrap, False, False, 0)

        self.main_scroll = scroller(page, 600)
        self.stack.add_named(self.main_scroll, "main")

    def _scale(self, key: str) -> Gtk.Scale:
        s = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100 if key == "bri" else 100, 1)
        s.set_draw_value(False)
        s.set_hexpand(True)
        s.set_size_request(-1, 28)
        s.connect("value-changed", lambda w: self._slider_changed(key, w.get_value()))
        s.connect("button-press-event", lambda *_: self._drag.__setitem__(key, True) or False)
        s.connect("button-release-event", lambda *_: GLib.timeout_add(400, lambda: self._drag.__setitem__(key, False) or False) and False)
        return s

    def _slider_changed(self, key: str, value: float):
        if self._updating:
            return
        if key == "vol":
            self.svc.set_volume(int(value))
            self._set_vol_icon(int(value), self.svc.audio.state.get("muted"))
        else:
            self.svc.set_brightness(int(value))

    def _set_vol_icon(self, v, muted):
        self.vol_icon.set_icon("speaker-muted" if muted or v == 0 else "speaker-low" if v < 40 else "speaker")

    # ------------------------------------------------------------------ tiles
    def _tile_defs(self):
        svc, appearance = self.svc, self.shell.appearance
        return {
            "wifi": ("Wi-Fi", "wifi", "wifi", svc.toggle_wifi),
            "lan": ("Ethernet", "ethernet", "lan", svc.toggle_eth),
            "bluetooth": ("Bluetooth", "bluetooth", "bt", svc.toggle_bt),
            "sound": ("Sound", "speaker", "sound", svc.toggle_mute),
            "ssh": ("SSH", "ssh", None, svc.toggle_ssh),
            "tailscale": ("Tailscale", "tailscale", None, svc.toggle_tailscale),
            "night": ("Night mode", "moon", None, self._toggle_night),
            "dnd": ("Do not disturb", "bell-off", None, lambda: self.center.set_dnd(not self.center.dnd)),
            "airplane": ("Airplane", "plane", None, svc.toggle_airplane),
            "screenshot": ("Screenshot", "camera", self._screenshot_with_panel, self._screenshot),
            "lock": ("Lock screen", "lock", None, lambda: (self.close_panel(), util.in_thread(__import__("oudesktop.backends.power", fromlist=["x"]).lock))),
            "sudo": ("Sudo", "lock", None, self._toggle_sudo),
            "login": ("Login bypass", "lock", None, self._toggle_login_bypass),
        }

    def _sudo_active(self) -> bool:
        now = time.monotonic()
        if now - getattr(self, "_sudo_checked", 0.0) < 5:
            return getattr(self, "_sudo_state", False)
        self._sudo_checked = now
        try:
            ok = subprocess.run(["sudo", "-n", "true"], stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, timeout=3).returncode == 0
        except (OSError, subprocess.SubprocessError):
            ok = False
        self._sudo_state = ok
        return ok

    def _toggle_login_bypass(self):
        value = not bool(self.cfg.get("security.skip_login_on_blank", False))
        self.cfg.set("security.skip_login_on_blank", value)
        if value:
            subprocess.Popen(["pkill", "-x", "light-locker"])
        elif shutil.which("light-locker"):
            subprocess.Popen(["light-locker"])

    def _toggle_sudo(self):
        if self._sudo_active():
            subprocess.Popen(["sudo", "-k"])
            self._sudo_checked = 0.0
        else:
            auth = shutil.which("ou-sudo-auth")
            if auth:
                subprocess.Popen(["x-terminal-emulator"], env=dict(os.environ, SHELL=auth))
            else:
                common.open_settings("account")
        self.close_panel()

    def _rebuild_tiles(self):
        for c in self.grid.get_children():
            c.destroy()
        self.tiles.clear()
        defs = self._tile_defs()
        i = 0
        for tid in self.cfg.get("quick.tiles", []):
            if tid not in defs:
                continue
            title, icon, page, toggle = defs[tid]
            tile = Tile(tid, toggle, (lambda p=page: self.show_page(p)) if isinstance(page, str) else page)
            tile.set_size_request(-1, 56)
            self.tiles[tid] = tile
            self.grid.attach(tile, i % 2, i // 2, 1, 1)
            i += 1
        self.grid.show_all()

    def _toggle_night(self):
        night = self.shell.appearance.is_night()
        self.cfg.set("appearance.mode", "day" if night else "night")

    def _screenshot(self):
        # the shell freezes the screen first (so this panel can be in the
        # capture) and closes the panel afterwards
        self.shell.take_screenshot("gui")

    def _screenshot_with_panel(self):
        # Right-click on the Screenshot tile: capture INCLUDING this panel.
        # A Gdk root grab never steals focus, so the popup stays open —
        # unlike xfce4-screenshooter, whose dialog closes the panel first.
        GLib.timeout_add(600, self._capture_with_panel)

    def _capture_with_panel(self):
        try:
            root = Gdk.get_default_root_window()
            pb = Gdk.pixbuf_get_from_window(root, 0, 0,
                                            root.get_width(), root.get_height())
            pics = util.user_dir("PICTURES", "~/Pictures")
            os.makedirs(pics, exist_ok=True)
            path = os.path.join(
                pics, datetime.now().strftime("Screenshot_%Y-%m-%d_%H-%M-%S.png"))
            pb.savev(path, "png", [], [])
        except Exception as e:
            util.log(f"screenshot with panel failed: {e}")
            return False
        self.close_panel()
        if util.have("notify-send"):
            util.spawn(["notify-send", "Screenshot saved", path])
        return False

    def refresh(self):
        s = self.svc
        net, bt, au, pw, br = s.net.state, s.bt.state, s.audio.state, s.power.state, s.bright.state
        t = self.tiles
        if "wifi" in t:
            ok = net["available"] and net["wifi_present"]
            sig = net.get("wifi_signal", 0)
            icon = "wifi-off" if not net["wifi_on"] else "wifi"
            sub = ("Unavailable" if not ok else "Off" if not net["wifi_on"] else net["wifi_ssid"] or "Not connected")
            t["wifi"].set_state(ok and net["wifi_on"], "Wi-Fi", sub, icon, ok)
        if "lan" in t:
            ok = net["available"] and net["eth_present"]
            st = net.get("eth_state")
            sub = ("Unavailable" if not ok else net["eth_ip"] or "Connected" if st == "connected" else "No cable" if st == "unavailable" else "Disconnected")
            t["lan"].set_state(ok and st == "connected", "Ethernet", sub, "ethernet", ok)
        if "bluetooth" in t:
            ok = bt["available"]
            sub = ("Unavailable" if not ok else "Off" if not bt["powered"] else (bt["names"][0] if bt["names"] else "On"))
            if ok and bt["connected"] > 1:
                sub = f"{bt['connected']} devices"
            t["bluetooth"].set_state(ok and bt["powered"], "Bluetooth", sub, "bluetooth", ok)
        if "sound" in t:
            ok = au["available"]
            v = au.get("volume", 0)
            sub = "Unavailable" if not ok else ("Muted" if au["muted"] else f"{au.get('default_desc', '')}".strip() or f"{v}%")
            icon = {"bluetooth": "headphones", "headphones": "headphones", "hdmi": "display"}.get(au.get("kind"), "speaker")
            t["sound"].set_state(ok and not au["muted"], "Sound", sub, "speaker-muted" if au["muted"] else icon, ok)
        if "night" in t:
            night = self.shell.appearance.is_night()
            t["night"].set_state(night, "Night mode", self.shell.appearance.theme.replace("-", " "), "moon")
        if "dnd" in t:
            t["dnd"].set_state(self.center.dnd, "Do not disturb", "On" if self.center.dnd else "Off", "bell-off")
        if "airplane" in t:
            t["airplane"].set_state(pw["airplane"], "Airplane", "On" if pw["airplane"] else "Off", "plane")
        if "screenshot" in t:
            t["screenshot"].set_state(False, "Screenshot", "Capture screen", "camera")
        if "lock" in t:
            t["lock"].set_state(False, "Lock", "Lock screen", "lock")
        if "ssh" in t:
            ok = self.svc.net.state.get("ssh_on", False)
            t["ssh"].set_state(ok, "SSH", "Active" if ok else "Inactive", "ssh", True)
        if "tailscale" in t:
            ok = self.svc.net.state.get("tailscale_on", False)
            ip = self.svc.net.state.get("tailscale_ip", "")
            sub = ip if ok and ip else ("Connected" if ok else "Disconnected")
            t["tailscale"].set_state(ok, "Tailscale", sub, "tailscale", True)
        if "sudo" in t:
            active = self._sudo_active()
            t["sudo"].set_state(active, "Sudo", "Password remembered" if active else "Locked",
                                "lock", True)
        if "login" in t:
            on = bool(self.cfg.get("security.skip_login_on_blank", False))
            t["login"].set_state(on, "Login bypass",
                                 "Password skipped" if on else "Password asked", "lock", True)

        self._updating = True
        try:
            show_vol = self.cfg.get("quick.show_volume", True) and au["available"]
            show_bri = self.cfg.get("quick.show_brightness", True) and br["available"]
            self.vol_row.set_visible(show_vol)
            self.bri_row.set_visible(show_bri)
            self.sliders.set_visible(show_vol or show_bri)
            if not self._drag["vol"]:
                self.vol_scale.set_value(au.get("volume", 0))
            if not self._drag["bri"]:
                self.bri_scale.set_value(br.get("percent", 100))
            self._set_vol_icon(au.get("volume", 0), au.get("muted"))
        finally:
            self._updating = False
        bat = pw["battery"]
        self.batt_chip.set_visible(bool(bat["present"]))
        if bat["present"]:
            self.batt_icon.set_icon("battery:%d%s" % (bat["percent"], ":c" if bat["charging"] else ""))
            self.batt_label.set_text("%d%%" % bat["percent"])
        self._refresh_updates()
        if self.page == "wifi":
            self._wifi_sync_header()
        elif self.page == "bt":
            self._bt_sync_header()
        elif self.page == "lan":
            self._lan_refresh()
        elif self.page == "sound":
            self._sound_refresh()

    def _on_cfg(self, _c, section):
        if section == "quick":
            self._rebuild_tiles()
            self.refresh()
            self._rebuild_notifications()

    def _tick_clock(self):
        fmt = "%I:%M %p" if "%I" in self.cfg.get("panel.clock_format", "") else "%H:%M"
        self.big_clock.set_text(time.strftime(fmt))
        self.date_label.set_text(time.strftime("%A, %d %B %Y"))
        return True

    # ------------------------------------------------------------------ updates card (ou-update-manager)
    def _refresh_updates(self):
        for c in self.updates_slot.get_children():
            c.destroy()
        if not self.cfg.get("quick.show_updates", True):
            return
        item = self.shell.tray.find(UPDATE_ID)
        if item is None:
            if util.have("ou-update-manager") or util.DEMO:
                self.updates_slot.pack_start(self._updates_missing_card(), False, False, 0)
                self.updates_slot.show_all()
            return
        icon = item.icon_name
        cls = {"oum-ok": "update-ok", "oum-updates": "update-ok", "oum-warn": "update-warn", "oum-critical": "update-critical"}.get(icon, "update-ok")
        lines = [l for l in item.title.replace("OU Update Manager:", "").replace("OU Update Manager", "System").split("\n") if l.strip()]
        head = lines[0].strip() if lines else "Update Manager"
        detail = " · ".join(l.strip() for l in lines[1:])
        card = Gtk.Box(spacing=12)
        card.set_border_width(12)
        frame = Gtk.EventBox()
        frame.get_style_context().add_class("ou-card")
        frame.get_style_context().add_class(cls)
        frame.add(card)
        pb = item.pixbuf(40, self.get_scale_factor())
        img = Gtk.Image()
        if pb:
            img.set_from_pixbuf(pb)
            img.set_pixel_size(40)
        card.pack_start(img, False, False, 0)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        top = Gtk.Label(label="System updates", xalign=0)
        top.get_style_context().add_class("app-name")
        h = Gtk.Label(label=head[:1].upper() + head[1:], xalign=0)
        h.get_style_context().add_class("summary")
        h.set_line_wrap(True)
        col.pack_start(top, False, False, 0)
        col.pack_start(h, False, False, 0)
        if detail:
            d = Gtk.Label(label=detail, xalign=0)
            d.get_style_context().add_class("body")
            d.get_style_context().add_class("dim")
            d.set_line_wrap(True)
            col.pack_start(d, False, False, 0)
        row = Gtk.Box(spacing=6)
        row.set_margin_top(6)
        for label, fn in (("Open", lambda: (self.close_panel(), util.spawn(["ou-update-manager"]))),
                          ("Check now", lambda: item.run_menu_entry("check for updates")),
                          ("Install safe", lambda: (self.close_panel(), item.run_menu_entry("safe")))):
            if label == "Install safe" and "Install" not in "".join(item.title) and cls == "update-ok" and "available" not in item.title:
                continue
            b = Gtk.Button(label=label)
            b.get_style_context().add_class("action")
            b.connect("clicked", lambda _b, f=fn: f())
            row.pack_start(b, False, False, 0)
        col.pack_start(row, False, False, 0)
        card.pack_start(col, True, True, 0)
        self.updates_slot.pack_start(frame, False, False, 0)
        self.updates_slot.show_all()

    def _updates_missing_card(self):
        frame = Gtk.EventBox()
        frame.get_style_context().add_class("ou-card")
        box = Gtk.Box(spacing=12)
        box.set_border_width(12)
        frame.add(box)
        box.pack_start(icons.Icon("shield-ok", 28), False, False, 0)
        lab = Gtk.Label(label="OU Update Manager is not running", xalign=0)
        lab.get_style_context().add_class("summary")
        box.pack_start(lab, True, True, 0)
        b = Gtk.Button(label="Start")
        b.get_style_context().add_class("action")
        b.connect("clicked", lambda *_: util.spawn(["ou-update-manager", "--tray"]))
        box.pack_end(b, False, False, 0)
        return frame

    # ------------------------------------------------------------------ notifications
    def _rebuild_notifications(self):
        for c in self.notif_list.get_children():
            c.destroy()
        show = self.cfg.get("quick.show_notifications", True)
        self.notif_wrap.set_visible(show)
        if not show:
            return
        items = self.center.items
        self.clear_btn.set_visible(bool(items))
        if self.center.dnd:
            lab = Gtk.Label(label="Do not disturb is on. New notifications are silenced.", xalign=0)
            lab.get_style_context().add_class("dim")
            lab.set_line_wrap(True)
            self.notif_list.pack_start(lab, False, False, 0)
        if not items:
            empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            empty.set_margin_top(14)
            empty.set_margin_bottom(14)
            ic = icons.Icon("bell", 28)
            ic.set_opacity(.45)
            empty.pack_start(ic, False, False, 0)
            l = Gtk.Label(label="No notifications")
            l.get_style_context().add_class("dim")
            empty.pack_start(l, False, False, 0)
            self.notif_list.pack_start(empty, False, False, 0)
        for n in items[:30]:
            self.notif_list.pack_start(self._notif_card(n), False, False, 0)
        self.notif_list.show_all()

    def _notif_card(self, n) -> Gtk.Widget:
        frame = Gtk.EventBox()
        ctx = frame.get_style_context()
        ctx.add_class("ou-card")
        if n.urgency >= 2:
            ctx.add_class("critical")
        frame.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        def pressed(_w, ev):
            if ev.button == 1 and any(k == "default" for k, _ in n.actions):
                self.center.invoke(n.id, "default")
                self.close_panel()
            return False
        frame.connect("button-press-event", pressed)
        outer = Gtk.Box(spacing=10)
        outer.set_border_width(12)
        frame.add(outer)
        outer.pack_start(notification_icon(n, 36), False, False, 0)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        meta = Gtk.Label(label=f"{n.app} · {human_time(n.time)}", xalign=0)
        meta.get_style_context().add_class("app-name")
        col.pack_start(meta, False, False, 0)
        s = Gtk.Label(label=n.summary, xalign=0)
        s.get_style_context().add_class("summary")
        s.set_line_wrap(True)
        s.set_max_width_chars(34)
        col.pack_start(s, False, False, 0)
        if n.body:
            b = Gtk.Label(xalign=0)
            b.set_markup(n.body)
            b.get_style_context().add_class("body")
            b.set_line_wrap(True)
            b.set_max_width_chars(38)
            b.set_lines(3)
            b.set_ellipsize(3)
            col.pack_start(b, False, False, 0)
        acts = [(k, l) for k, l in n.actions if k != "default"]
        if acts:
            row = Gtk.Box(spacing=6)
            row.set_margin_top(6)
            for key, label in acts[:3]:
                ab = Gtk.Button(label=label)
                ab.get_style_context().add_class("action")
                ab.connect("clicked", lambda _b, k=key, i=n.id: self.center.invoke(i, k))
                row.pack_start(ab, False, False, 0)
            col.pack_start(row, False, False, 0)
        outer.pack_start(col, True, True, 0)
        x = Gtk.Button()
        x.get_style_context().add_class("dismiss")
        x.set_relief(Gtk.ReliefStyle.NONE)
        x.add(icons.Icon("close", 14))
        x.set_valign(Gtk.Align.START)
        x.connect("clicked", lambda *_: self.center.close(n.id))
        outer.pack_end(x, False, False, 0)
        return frame

    # ------------------------------------------------------------------ Wi-Fi page
    def _build_wifi(self):
        p = DetailPage(self, "Wi-Fi", switch=True)
        self.wifi_page = p
        p.switch.connect("notify::active", self._wifi_switch)
        p.add_footer_button("Rescan", lambda: self._wifi_load(True), "refresh")
        p.add_footer_button("Network settings", lambda: (self.close_panel(), self._open_netsettings()), "gear")
        self.stack.add_named(p, "wifi")
        self._wifi_rows = {}

    def _open_netsettings(self):
        for c in (["nm-connection-editor"], ["xfce4-settings-manager"]):
            if util.have(c[0]):
                util.spawn(c)
                return

    def _wifi_sync_header(self):
        on = self.svc.net.state["wifi_on"]
        self._updating = True
        self.wifi_page.switch.set_active(on)
        self._updating = False
        if not on and self._wifi_rows != "off":
            self.wifi_page.message("Wi-Fi is turned off")
            self._wifi_rows = "off"

    def _wifi_switch(self, sw, _p):
        if self._updating or sw.get_active() == self.svc.net.state["wifi_on"]:
            return
        self.svc.toggle_wifi()
        if sw.get_active():
            GLib.timeout_add(1800, lambda: (self._wifi_load(True), False)[1])
            self.wifi_page.message("Searching for networks…", busy=True)

    def _wifi_load(self, rescan=False):
        if not self.svc.net.state["wifi_on"]:
            return
        if rescan or not self.wifi_page.body.get_children():
            self.wifi_page.message("Searching for networks…", busy=True)
        util.in_thread(network.wifi_list, rescan, done=self._wifi_populate)

    def _wifi_populate(self, nets):
        if self.page != "wifi":
            return
        p = self.wifi_page
        p.clear()
        if nets is None:
            p.message("Could not search for networks")
            return
        self._wifi_rows = {}
        if not nets:
            p.message("No networks found")
            return
        for n in nets:
            row = self._wifi_row(n)
            p.body.pack_start(row, False, False, 0)
        p.body.show_all()

    def _wifi_row(self, n) -> Gtk.Widget:
        wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        eb = Gtk.EventBox()
        eb.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        ctx = eb.get_style_context()
        ctx.add_class("net-row")
        if n["in_use"]:
            ctx.add_class("active")
        row = Gtk.Box(spacing=12)
        row.set_border_width(8)
        eb.add(row)
        sig = n["signal"]
        row.pack_start(icons.Icon("wifi:%d" % (3 if sig >= 66 else 2 if sig >= 40 else 1), 20), False, False, 0)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        l = Gtk.Label(label=n["ssid"], xalign=0)
        l.set_ellipsize(3)
        col.pack_start(l, False, False, 0)
        state = "Connected" if n["in_use"] else ("Saved" if n["known"] else ("Secured" if n["secure"] else "Open"))
        sl = Gtk.Label(label=state, xalign=0)
        sl.get_style_context().add_class("dim")
        sl.get_style_context().add_class("tile-sub")
        col.pack_start(sl, False, False, 0)
        row.pack_start(col, True, True, 0)
        if n["secure"]:
            row.pack_end(icons.Icon("lock", 14), False, False, 0)
        if n["in_use"]:
            row.pack_end(icons.Icon("check", 16), False, False, 4)
        wrap.pack_start(eb, False, False, 0)
        rev = Gtk.Revealer()
        pw = Gtk.Box(spacing=6)
        pw.set_border_width(6)
        entry = Gtk.Entry()
        entry.set_visibility(False)
        entry.set_placeholder_text("Password")
        go = Gtk.Button(label="Connect")
        go.get_style_context().add_class("pill")
        pw.pack_start(entry, True, True, 0)
        pw.pack_start(go, False, False, 0)
        rev.add(pw)
        wrap.pack_start(rev, False, False, 0)
        status = Gtk.Label(xalign=0)
        status.get_style_context().add_class("dim")
        wrap.pack_start(status, False, False, 0)

        def connect(password=None):
            status.set_text("Connecting…")
            status.show()
            def work():
                return network.wifi_connect(n["ssid"], password, n["known"])
            def done(res):
                ok, msg = res if res else (False, "failed")
                if ok:
                    self.svc.net.poke()
                    self._wifi_load(False)
                else:
                    status.set_text(msg[:80] or "Could not connect")
                    if n["secure"]:
                        rev.set_reveal_child(True)
            util.in_thread(work, done=done)

        def pressed(_w, ev):
            if ev.button != 1:
                return False
            if n["in_use"]:
                util.in_thread(network.wifi_disconnect, self.svc.net.state["wifi_dev"], done=lambda _: (self.svc.net.poke(), self._wifi_load(False)))
            elif n["secure"] and not n["known"]:
                rev.set_reveal_child(not rev.get_reveal_child())
                entry.grab_focus()
            else:
                connect()
            return True
        eb.connect("button-press-event", pressed)
        entry.connect("activate", lambda *_: connect(entry.get_text()))
        go.connect("clicked", lambda *_: connect(entry.get_text()))
        return wrap

    # ------------------------------------------------------------------ LAN page
    def _build_lan(self):
        p = DetailPage(self, "Ethernet", switch=True)
        self.lan_page = p
        p.switch.connect("notify::active", lambda sw, _p: None if self._updating or sw.get_active() == (self.svc.net.state["eth_state"] == "connected") else self.svc.toggle_eth())
        p.add_footer_button("Network settings", lambda: (self.close_panel(), self._open_netsettings()), "gear")
        self.stack.add_named(p, "lan")

    def _lan_refresh(self):
        n = self.svc.net.state
        self._updating = True
        self.lan_page.switch.set_active(n["eth_state"] == "connected")
        self.lan_page.switch.set_sensitive(n["eth_present"])
        self._updating = False
        p = self.lan_page
        p.clear()
        if not n["eth_present"]:
            p.message("No Ethernet adapter found")
            return
        rows = [("Interface", n["eth_dev"]), ("Status", {"connected": "Connected", "disconnected": "Disconnected", "unavailable": "Cable unplugged"}.get(n["eth_state"], n["eth_state"])),
                ("Connection", n.get("eth_conn") or "—"), ("IP address", n["eth_ip"] or "—")]
        for k, v in rows:
            r = Gtk.Box()
            r.set_border_width(8)
            a = Gtk.Label(label=k, xalign=0)
            a.get_style_context().add_class("dim")
            b = Gtk.Label(label=v, xalign=1)
            b.set_selectable(True)
            r.pack_start(a, True, True, 0)
            r.pack_end(b, False, False, 0)
            p.body.pack_start(r, False, False, 0)
        p.body.show_all()

    # ------------------------------------------------------------------ Bluetooth page
    def _build_bt(self):
        p = DetailPage(self, "Bluetooth", switch=True)
        self.bt_page = p
        p.switch.connect("notify::active", lambda sw, _p: None if self._updating or sw.get_active() == self.svc.bt.state["powered"] else (self.svc.toggle_bt(), GLib.timeout_add(1500, lambda: (self._bt_load(), False)[1])))
        self.bt_scan_btn = p.add_footer_button("Scan for devices", self._bt_scan, "refresh")
        p.add_footer_button("Settings", lambda: (self.close_panel(), [util.spawn([c]) for c in ("blueman-manager",) if util.have(c)]), "gear")
        self.stack.add_named(p, "bt")

    def _bt_sync_header(self):
        self._updating = True
        self.bt_page.switch.set_active(self.svc.bt.state["powered"])
        self._updating = False

    def _bt_load(self):
        st = self.svc.bt.state
        if not st["available"]:
            self.bt_page.message("No Bluetooth adapter found")
            return
        if not st["powered"]:
            self.bt_page.message("Bluetooth is turned off")
            return
        if not self.bt_page.body.get_children():
            self.bt_page.message("Loading devices…", busy=True)
        util.in_thread(bluetooth.devices, done=self._bt_populate)

    def _bt_scan(self):
        if not self.svc.bt.state["powered"]:
            return
        self.bt_scan_btn.set_sensitive(False)
        self.bt_page.message("Scanning for devices…", busy=True)
        def done(_):
            self.bt_scan_btn.set_sensitive(True)
            self._bt_load()
        util.in_thread(bluetooth.scan, 8, done=done)

    def _bt_populate(self, devs):
        if self.page != "bt":
            return
        p = self.bt_page
        p.clear()
        if devs is None:
            p.message("Could not read Bluetooth devices")
            return
        if not devs:
            p.message("No devices yet. Tap “Scan for devices”.")
            return
        icon_map = {"audio-headphones": "headphones", "audio-headset": "headphones", "audio-card": "speaker"}
        for d in devs:
            eb = Gtk.EventBox()
            eb.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
            ctx = eb.get_style_context()
            ctx.add_class("net-row")
            if d["connected"]:
                ctx.add_class("active")
            row = Gtk.Box(spacing=12)
            row.set_border_width(8)
            eb.add(row)
            row.pack_start(icons.Icon(icon_map.get(d["icon"], "bluetooth"), 20), False, False, 0)
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            l = Gtk.Label(label=d["name"], xalign=0)
            l.set_ellipsize(3)
            col.pack_start(l, False, False, 0)
            st = "Connected" if d["connected"] else ("Paired" if d["paired"] else "Not paired")
            if d.get("battery") is not None:
                st += f" · {d['battery']}%"
            sl = Gtk.Label(label=st, xalign=0)
            sl.get_style_context().add_class("dim")
            sl.get_style_context().add_class("tile-sub")
            col.pack_start(sl, False, False, 0)
            row.pack_start(col, True, True, 0)
            if d["connected"]:
                row.pack_end(icons.Icon("check", 16), False, False, 0)
            def pressed(_w, ev, d=d, sl=sl):
                if ev.button != 1:
                    return False
                sl.set_text("Disconnecting…" if d["connected"] else "Connecting…")
                fn = (bluetooth.disconnect if d["connected"] else bluetooth.connect if d["paired"] else bluetooth.pair_and_connect)
                util.in_thread(fn, d["mac"], done=lambda _: (self.svc.bt.poke(), self._bt_load()))
                return True
            eb.connect("button-press-event", pressed)
            p.body.pack_start(eb, False, False, 0)
        p.body.show_all()

    # ------------------------------------------------------------------ Sound page
    def _build_sound(self):
        p = DetailPage(self, "Sound output")
        self.sound_page = p
        p.add_footer_button("Sound settings", lambda: (self.close_panel(), [util.spawn([c]) for c in ("pavucontrol",) if util.have(c)]), "gear")
        self.stack.add_named(p, "sound")

    def _sound_refresh(self):
        au = self.svc.audio.state
        p = self.sound_page
        p.clear()
        if not au["available"] or not au["sinks"]:
            p.message("No sound output found")
            return
        icon_map = {"bluetooth": "headphones", "headphones": "headphones", "hdmi": "display", "usb": "speaker", "speaker": "speaker"}
        for s in au["sinks"]:
            eb = Gtk.EventBox()
            eb.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
            ctx = eb.get_style_context()
            ctx.add_class("net-row")
            if s["is_default"]:
                ctx.add_class("active")
            row = Gtk.Box(spacing=12)
            row.set_border_width(8)
            eb.add(row)
            row.pack_start(icons.Icon(icon_map.get(s["kind"], "speaker"), 20), False, False, 0)
            l = Gtk.Label(label=s["desc"], xalign=0)
            l.set_ellipsize(3)
            row.pack_start(l, True, True, 0)
            vl = Gtk.Label(label="Muted" if s["mute"] else f"{s['vol']}%")
            vl.get_style_context().add_class("dim")
            row.pack_start(vl, False, False, 0)
            if s["is_default"]:
                row.pack_end(icons.Icon("check", 16), False, False, 0)
            eb.connect("button-press-event", lambda _w, ev, n=s["name"]: (self.svc.set_default_sink(n), True)[1] if ev.button == 1 else False)
            p.body.pack_start(eb, False, False, 0)
        p.body.show_all()

    def _sync_calendar(self):
        now = time.localtime()
        self.main_calendar.select_month(now.tm_mon - 1, now.tm_year)
        self.main_calendar.select_day(now.tm_mday)

    def _toggle_calendar(self) -> None:
        self._sync_calendar()
        self.calendar_revealer.set_reveal_child(not self.calendar_revealer.get_reveal_child())

    # ------------------------------------------------------------------ show / hide
    def _avail_height(self) -> int:
        g = common.geometry()
        return max(300, g.height - int(self.cfg.get("panel.height", 34)) - 40)

    def show_page(self, page: str):
        order = ["main", "wifi", "lan", "bt", "sound"]
        old = self.page
        self.page = page
        self.stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT if order.index(page) > order.index(old) and old == "main" else
                                       Gtk.StackTransitionType.SLIDE_RIGHT if page == "main" else Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_visible_child_name(page)
        avail = self._avail_height() - 40
        self.main_scroll.set_max_content_height(avail)
        if page == "wifi":
            self.wifi_page.clear()
            self._wifi_rows = {}
            self._wifi_sync_header()
            self._wifi_load(False)
        elif page == "bt":
            self._bt_sync_header()
            self._bt_load()
        elif page == "lan":
            self._lan_refresh()
        elif page == "sound":
            self._sound_refresh()
        elif page == "main":
            self._sync_calendar()
        self.shell.panel.set_quick_active(page) if self.is_visible() else None
        GLib.idle_add(self._reposition)

    def _reposition(self):
        g = common.geometry()
        w = max(self.get_allocated_width(), WIDTH)
        h = max(self.get_allocated_height(), 100)
        panel_h = int(self.cfg.get("panel.height", 34)) if self.cfg.get("panel.enabled", True) else 0
        x = g.x + g.width - w - 10
        if self.cfg.get("panel.position") == "bottom":
            y = g.y + g.height - panel_h - h - 8
        else:
            y = g.y + panel_h + 8
        self.move(x, y)
        return False

    def open_panel(self, page: str = "main"):
        if getattr(self.shell, "toasts", None):
            self.shell.toasts.dismiss_all()
        self.shell.services.set_fast(True)
        self.shell.services.poke_all()
        self.page = "main"
        self.stack.set_visible_child_name("main")
        self._rebuild_notifications()
        self._tick_clock()
        self.main_scroll.set_max_content_height(self._avail_height() - 40)
        self.show()
        self.show_page(page)
        self.shell.panel.set_quick_active(self.page)
        self._reposition()
        self.present()
        common.fade_in(self)
        GLib.idle_add(self._reposition)

    def close_panel(self):
        if not self.is_visible():
            return
        self.calendar_revealer.set_reveal_child(False)
        self._hidden_at = time.monotonic()
        self.hide()
        self.shell.panel.set_quick_active(None)
        self.shell.services.set_fast(False)

    def toggle(self, page: str = "main"):
        if self.is_visible():
            if self.page == page:
                self.close_panel()
            else:
                self.show_page(page)
            return
        if time.monotonic() - self._hidden_at < 0.25:
            return
        self.open_panel(page)

    def block_close(self, on: bool):
        self._block += 1 if on else -1

    def _focus_out(self, _w, _ev):
        def check():
            if not self.is_visible() or self._block > 0:
                return False
            if self.is_active() or self.has_toplevel_focus():
                return False
            # focus may be inside a popup menu opened from this window
            if Gtk.grab_get_current() is not None:
                return False
            # or the pointer is still on the panel (e.g. clicking the calendar):
            # a transient focus-out must not hide what the user is using
            if self._pointer_inside:
                return False
            self.close_panel()
            return False
        GLib.timeout_add(300, check)
        return False
