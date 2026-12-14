"""OU Settings pages."""

from __future__ import annotations

import configparser
import glob
import json
import os
import shlex
import shutil
import subprocess

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk  # noqa: E402

from .. import __version__, accounts, autologin, power, theme, tiling, util  # noqa: E402
from ..config import TILE_IDS  # noqa: E402
from .widgets import Page, combo, entry, info_button, reorder_list, scale, switch  # noqa: E402

PAGE_ORDER = [
    ("appearance", "Appearance", "preferences-desktop-theme"),
    ("wallpaper", "Wallpaper", "preferences-desktop-wallpaper"),
    ("panel", "Panel", "video-display-settings"),
    ("dock", "Dock", "start-here"),
    ("desktop", "Desktop Icons", "user-desktop"),
    ("tiling", "Window Layout", "preferences-desktop-workspaces"),
    ("quick", "Quick Settings", "preferences-system"),
    ("notifications", "Notifications", "preferences-system-notifications"),
    ("windows", "Windows", "preferences-system-windows"),
    ("power", "Power Management", "system-suspend"),
    ("account", "Account", "user-home"),
    ("startup", "Startup", "system-software-install"),
    ("about", "About & Health", "help-browser"),
]

TILE_LABELS = {"wifi": "Wi-Fi", "lan": "Ethernet (LAN)", "bluetooth": "Bluetooth", "sound": "Sound", "night": "Night mode",
               "dnd": "Do not disturb", "airplane": "Airplane mode", "screenshot": "Screenshot", "lock": "Lock screen"}

CLOCK_PRESETS = [("%a %d %b  %H:%M", "Mon 30 Nov  14:32"), ("%H:%M", "14:32"), ("%I:%M %p", "02:32 PM"),
                 ("%a %H:%M:%S", "Mon 14:32:07"), ("%d/%m/%Y  %H:%M", "30/11/2026  14:32"), ("%A, %d %B  %H:%M", "Monday, 30 November  14:32")]


def build_pages(cfg) -> dict[str, Gtk.Widget]:
    return {
        "appearance": appearance(cfg), "wallpaper": wallpaper(cfg), "panel": panel(cfg), "dock": dock(cfg),
        "desktop": desktop(cfg), "tiling": window_layout(cfg), "quick": quick(cfg), "notifications": notifications(cfg),
        "windows": windows(cfg), "power": power_page(cfg), "account": account(cfg), "startup": startup(cfg), "about": about(cfg),
    }


# ---------------------------------------------------------------------------------------------
def appearance(cfg):
    p = Page("Appearance", "Pick the themes used by day and by night. The shell, window borders, apps and icons follow.")
    themes = [(t, t.replace("-", " ")) for t in theme.list_gtk_themes()]
    s = p.section("Mode")
    s.row("Day / Night", combo(cfg, "appearance.mode", [("day", "Always day"), ("night", "Always night"), ("schedule", "By schedule")], "day"),
          "Switch from the Quick Panel's Night mode tile at any time.")
    s.row("Day theme", combo(cfg, "appearance.theme_day", themes, "OU-Utopia"))
    s.row("Night theme", combo(cfg, "appearance.theme_night", themes, "Canopy-City-Blue"))
    sched = Gtk.Box(spacing=6)
    sched.pack_start(Gtk.Label(label="from"), False, False, 0)
    sched.pack_start(entry(cfg, "appearance.night_start", "19:00", 6), False, False, 0)
    sched.pack_start(Gtk.Label(label="to"), False, False, 0)
    sched.pack_start(entry(cfg, "appearance.night_end", "06:00", 6), False, False, 0)
    s.row("Night schedule", sched, "24-hour HH:MM. Used when Mode is “By schedule”.")

    s2 = p.section("Style")
    icons = [("", "Theme default")] + [(i, i) for i in theme.list_icon_themes()]
    s2.row("Icon theme", combo(cfg, "appearance.icon_theme", icons, ""))
    acc = Gtk.ColorButton()
    cur = cfg.get("appearance.accent", "")
    rgba = Gdk.RGBA()
    rgba.parse(cur or theme.palette_for(cfg.get("appearance.theme_day", "OU-Utopia"))["accent"])
    acc.set_rgba(rgba)
    acc.connect("color-set", lambda w: cfg.set("appearance.accent", "#%02x%02x%02x" % tuple(round(c * 255) for c in (w.get_rgba().red, w.get_rgba().green, w.get_rgba().blue))))
    reset = Gtk.Button(label="Reset")
    reset.connect("clicked", lambda *_: cfg.set("appearance.accent", ""))
    box = Gtk.Box(spacing=6)
    box.pack_start(acc, False, False, 0)
    box.pack_start(reset, False, False, 0)
    s2.row("Accent colour", box, "Colours the shell's active tiles, sliders and buttons.")
    s2.row("Corner radius", scale(cfg, "appearance.radius", 0, 28, 1, 16), "How round panels, tiles and cards are.")
    font = Gtk.FontButton()
    if cfg.get("appearance.font"):
        font.set_font(cfg.get("appearance.font"))
    font.connect("font-set", lambda w: cfg.set("appearance.font", w.get_font()))
    s2.row("Interface font", font)
    s2.row("Animations", switch(cfg, "appearance.animations", True), "Fades and dock slide.")

    s3 = p.section("Palette preview")
    prev = Gtk.Box(spacing=6)
    def refresh_prev(*_):
        for c in prev.get_children():
            c.destroy()
        from ..shell_theme_helper import active
        pal = theme.palette_for(active(cfg))
        for key in ("panel", "bg", "card", "accent", "accent_hi", "amber", "fg"):
            sw = Gtk.DrawingArea()
            sw.set_size_request(54, 34)
            col = Gdk.RGBA()
            col.parse(pal[key])
            sw.connect("draw", lambda w, cr, c=col: (cr.set_source_rgba(c.red, c.green, c.blue, 1), cr.rectangle(0, 0, 54, 34), cr.fill(), False)[3])
            sw.set_tooltip_text(f"{key}  {pal[key]}")
            prev.pack_start(sw, False, False, 0)
        prev.show_all()
    refresh_prev()
    cfg.connect("changed", lambda _c, sec: sec == "appearance" and refresh_prev())
    s3.add_widget(prev)
    return p


# ---------------------------------------------------------------------------------------------
def wallpaper(cfg):
    p = Page("Wallpaper", "Use the wallpaper that comes with the active theme, or choose your own.")
    s = p.section()
    s.row("Follow theme wallpaper", switch(cfg, "wallpaper.follow_theme", True), "OU Utopia → city by day, Canopy City → night.")
    s.row("Style", combo(cfg, "wallpaper.style", [("zoom", "Zoom (fill)"), ("fit", "Fit"), ("stretch", "Stretch"), ("center", "Centre"), ("tile", "Tile")], "zoom"))
    flow = Gtk.FlowBox()
    flow.set_selection_mode(Gtk.SelectionMode.SINGLE)
    flow.set_max_children_per_line(4)
    flow.set_homogeneous(True)
    flow.set_row_spacing(10)
    flow.set_column_spacing(10)
    paths = []
    def add_thumb(path):
        try:
            pb = GdkPixbuf.Pixbuf.new_from_file_at_size(path, 200, 112)
        except GLib.Error:
            return
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.pack_start(Gtk.Image.new_from_pixbuf(pb), False, False, 0)
        l = Gtk.Label(label=os.path.splitext(os.path.basename(path))[0])
        l.set_ellipsize(3)
        box.pack_start(l, False, False, 0)
        flow.add(box)
        paths.append(path)
    for path in theme.list_wallpapers():
        add_thumb(path)
    def chosen(_f, child):
        idx = child.get_index()
        cfg.set("wallpaper.path", paths[idx])
        cfg.set("wallpaper.follow_theme", False)
    flow.connect("child-activated", chosen)
    sec = p.section("Available wallpapers")
    sec.add_widget(flow)
    def browse():
        dlg = Gtk.FileChooserDialog(title="Choose a wallpaper", action=Gtk.FileChooserAction.OPEN)
        dlg.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Open", Gtk.ResponseType.OK)
        flt = Gtk.FileFilter()
        flt.set_name("Images")
        flt.add_mime_type("image/*")
        dlg.add_filter(flt)
        if dlg.run() == Gtk.ResponseType.OK:
            cfg.set("wallpaper.path", dlg.get_filename())
            cfg.set("wallpaper.follow_theme", False)
        dlg.destroy()
    p.box.pack_start(info_button("Choose a file…", browse), False, False, 0)
    return p


# ---------------------------------------------------------------------------------------------
def panel(cfg):
    p = Page("Panel", "The bar with the OU menu, open windows, tray and clock.")
    s = p.section("Layout")
    s.row("Show panel", switch(cfg, "panel.enabled", True))
    s.row("Position", combo(cfg, "panel.position", [("top", "Top"), ("bottom", "Bottom")], "top"))
    s.row("Height", scale(cfg, "panel.height", 26, 56, 1, 34))
    s.row("Opacity", scale(cfg, "panel.opacity", 0.4, 1.0, 0.02, 0.92, 2), "Needs a compositor (xfwm4 compositing).")
    s2 = p.section("Contents")
    s2.row("Menu button text", entry(cfg, "panel.menu_label", "Applications", 16))
    s2.row("OU logo on menu button", switch(cfg, "panel.menu_icon", True))
    s2.row("Workspace switcher", switch(cfg, "panel.show_workspaces", True),
           "Numbered workspace pills: click to switch, scroll to cycle, right-click to rename or add/remove.")
    s2.row("Window list", switch(cfg, "panel.show_tasklist", True))
    s2.row("System tray", switch(cfg, "panel.show_tray", True), "Update Manager, nm-applet, and any StatusNotifier app.")
    s2.row("Network / Bluetooth / sound icons", switch(cfg, "panel.show_status", True), "Click opens the Quick Panel.")
    s2.row("Battery", switch(cfg, "panel.show_battery", True))
    s3 = p.section("Clock")
    s3.row("Format", combo(cfg, "panel.clock_format", [(f, ex) for f, ex in CLOCK_PRESETS], "%a %d %b  %H:%M"))
    s3.row("Custom format (strftime)", entry(cfg, "panel.clock_format", "%a %d %b  %H:%M", 26), "e.g. %H:%M:%S for seconds.")
    return p


def dock(cfg):
    p = Page("Dock", "Floating launcher with your favourite and running apps.")
    s = p.section("Behaviour")
    s.row("Show dock", switch(cfg, "dock.enabled", True))
    s.row("Position", combo(cfg, "dock.position", [("bottom", "Bottom"), ("left", "Left"), ("right", "Right")], "bottom"))
    s.row("Hiding", combo(cfg, "dock.behavior", [("always", "Always visible (reserve space)"), ("intellihide", "Hide when a window overlaps"), ("autohide", "Hide when not in use")], "intellihide"),
          "Move the pointer to the screen edge to bring a hidden dock back.")
    s.row("Icon size", scale(cfg, "dock.icon_size", 28, 96, 2, 44))
    s.row("Opacity", scale(cfg, "dock.opacity", 0.3, 1.0, 0.02, 0.85, 2))
    s.row("Show running apps", switch(cfg, "dock.show_running", True), "Apps that are not pinned appear after a separator.")
    s2 = p.section("Pinned apps")
    labels, installed, seen = {}, [], set()
    for did in cfg.get("dock.pinned", []):
        try:
            app = Gio.DesktopAppInfo.new(did)
        except TypeError:
            app = None
        if app is not None and app.get_id() not in seen:     # drop alternates that are not installed
            seen.add(app.get_id())
            labels[did] = app.get_name()
            installed.append(did)
    if installed != list(cfg.get("dock.pinned", [])):
        cfg.set("dock.pinned", installed)
    lst = reorder_list(cfg, "dock.pinned", labels)
    s2.add_widget(lst)
    def add_app():
        dlg = Gtk.Dialog(title="Add app to dock", flags=Gtk.DialogFlags.MODAL)
        dlg.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Add", Gtk.ResponseType.OK)
        dlg.set_default_size(380, 460)
        store = Gtk.ListStore(str, str)
        for app in sorted((a for a in Gio.AppInfo.get_all() if a.should_show()), key=lambda a: a.get_name().lower()):
            store.append([app.get_name(), app.get_id()])
        tv = Gtk.TreeView(model=store, headers_visible=False)
        tv.append_column(Gtk.TreeViewColumn("App", Gtk.CellRendererText(), text=0))
        sw = Gtk.ScrolledWindow()
        sw.add(tv)
        dlg.get_content_area().pack_start(sw, True, True, 0)
        dlg.show_all()
        if dlg.run() == Gtk.ResponseType.OK:
            model, it = tv.get_selection().get_selected()
            if it:
                labels[model[it][1]] = model[it][0]     # label first: add_item rebuilds the list
                lst.add_item(model[it][1])
        dlg.destroy()
    s2.add_widget(info_button("Add app…", add_app))
    return p


def desktop(cfg):
    p = Page("Desktop Icons")
    s = p.section()
    s.row("Show desktop icons", switch(cfg, "desktop.show_icons", True))
    s.row("Icon size", scale(cfg, "desktop.icon_size", 32, 128, 4, 64))
    s.row("Home", switch(cfg, "desktop.show_home", True))
    s.row("File System", switch(cfg, "desktop.show_computer", True))
    s.row("Trash", switch(cfg, "desktop.show_trash", True))
    s.row("Devices", switch(cfg, "desktop.show_devices", True))
    s.row("Files in %s" % util.user_dir("DESKTOP", "~/Desktop"), switch(cfg, "desktop.show_files", True))
    return p


def window_layout(cfg):
    p = Page("Window Layout",
             "Tile the windows of the workspace into columns, rows or a grid. "
             "The same menu is on a right-click of the OU button and of the desktop.")
    s = p.section("Layout")
    s.row("Gap between windows", scale(cfg, "tiling.gap", 0, 40, 1, 8), "In pixels, around the outside too.")
    s.row("Columns on a normal screen", scale(cfg, "tiling.normal_columns", 1, 6, 1, 2), "Used by “Automatic”.")
    s.row("Columns on a wide screen", scale(cfg, "tiling.wide_columns", 1, 6, 1, 3))
    s.row("A screen counts as wide from", scale(cfg, "tiling.wide_min_width", 1280, 7680, 80, 2560), "In pixels.")
    s2 = p.section("Default layout per workspace")
    try:
        spaces = tiling.screen().get_workspaces()
    except (GLib.Error, AttributeError):
        spaces = []
    if spaces:
        for ws in spaces:
            s2.row(ws.get_name() or "Workspace %d" % (ws.get_number() + 1),
                   combo(cfg, "tiling.workspaces.%d" % ws.get_number(), tiling.LAYOUTS, "auto"),
                   "Used by “Automatic” on this workspace. The workspace pill menu sets the same value.")
    a = p.section("Actions")
    buttons = Gtk.Box(spacing=8)
    buttons.pack_start(info_button("Tile now", lambda: util.spawn(tiling.command() + ["auto"])), False, False, 0)
    buttons.pack_start(info_button("Restore window positions",
                                   lambda: util.spawn(tiling.command() + ["restore"])), False, False, 0)
    a.add_widget(buttons)
    p.box.pack_start(info_button("Register the keyboard shortcuts",
                                 lambda: util.spawn(["ou-shell", "--setup-defaults"])), False, False, 0)
    return p


def quick(cfg):
    p = Page("Quick Settings", "The Android-style panel that opens from the status icons in the panel.")
    s = p.section("Tiles (tick to show, arrows to reorder)")
    s.add_widget(reorder_list(cfg, "quick.tiles", TILE_LABELS, checkboxes=True, all_ids=TILE_IDS))
    s2 = p.section("Sections")
    s2.row("Brightness slider", switch(cfg, "quick.show_brightness", True))
    s2.row("Volume slider", switch(cfg, "quick.show_volume", True))
    s2.row("Update Manager card", switch(cfg, "quick.show_updates", True), "Shows the state reported by OU Update Manager's tray icon.")
    s2.row("Notification list", switch(cfg, "quick.show_notifications", True))
    s2.row("Opacity", scale(cfg, "quick.opacity", 0.5, 1.0, 0.02, 0.97, 2))
    return p


def notifications(cfg):
    p = Page("Notifications")
    s = p.section()
    s.row("Do not disturb", switch(cfg, "notifications.dnd", False), "Silences pop-ups; critical alerts still show.")
    s.row("Pop-up notifications", switch(cfg, "notifications.popups", True))
    s.row("Pop-up position", combo(cfg, "notifications.position", [("top-right", "Top right"), ("top-left", "Top left"), ("bottom-right", "Bottom right"), ("bottom-left", "Bottom left")], "top-right"))
    sp = Gtk.SpinButton.new_with_range(2, 30, 1)
    sp.set_value(int(cfg.get("notifications.timeout", 6)))
    sp.connect("value-changed", lambda w: cfg.set("notifications.timeout", int(w.get_value())))
    s.row("Seconds before a pop-up hides", sp)
    s.row("History size", scale(cfg, "notifications.max_history", 10, 200, 5, 60))
    def test():
        util.spawn(["notify-send", "-a", "OU Settings", "-i", "preferences-system", "Test notification", "This is how pop-ups look with your current theme."])
    p.box.pack_start(info_button("Send test notification", test), False, False, 0)
    return p


def windows(cfg):
    p = Page("Windows", "Window borders come from xfwm4 and are themed by the active OU theme.")
    s = p.section()
    layouts = [("O|HMC", "Right: hide · maximise · close"), ("CHM|O", "Left (macOS style)"), ("|HMC", "Right, no menu button"), ("O|C", "Right: close only")]
    s.row("Title-bar buttons", combo(cfg, "windows.button_layout", layouts, "O|HMC"))
    s.row("Border theme follows theme", switch(cfg, "windows.apply_xfwm_theme", True))
    s.row("Compositing (transparency, shadows)", switch(cfg, "windows.compositing", True), "Needed for translucent panel, dock and Quick Panel.")
    if util.have("xfwm4-settings"):
        p.box.pack_start(info_button("More window options…", lambda: util.spawn(["xfwm4-settings"])), False, False, 0)
    if util.have("xfwm4-tweaks-settings"):
        p.box.pack_start(info_button("Window Manager Tweaks…", lambda: util.spawn(["xfwm4-tweaks-settings"])), False, False, 0)
    return p


# ---------------------------------------------------------------------------------------------
# Account: the user, the profile picture, the password, and how you get in.
def _helper(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    candidate = os.path.join(util.ROOT_DIR, "bin", name)
    return candidate if os.path.isfile(candidate) else ""


def _run_helper(name: str, *args) -> dict:
    """Run a privileged helper, through pkexec when we are not root."""
    if util.NESTED:
        return {"error": "Not available in the nested preview."}
    helper = _helper(name)
    if not helper:
        return {"error": f"{name} is not installed. Re-run install.sh."}
    argv = [helper] + [str(a) for a in args]
    if os.geteuid() != 0:
        pkexec = shutil.which("pkexec")
        if not pkexec:
            return {"error": "pkexec (PolicyKit) is not installed."}
        try:
            if os.stat(helper).st_uid != 0:
                return {"error": f"{helper} is not installed system-wide. "
                                 "Run “sudo ./install.sh” and reopen Settings."}
        except OSError as exc:
            return {"error": f"Cannot inspect {helper}: {exc}"}
        argv.insert(0, pkexec)
    proc = util.run(argv, timeout=180)
    lines = [line for line in (proc.stdout or "").splitlines() if line.strip()]
    reply = {}
    if lines:
        try:
            reply = json.loads(lines[-1])
        except ValueError:
            reply = {}
    if proc.returncode != 0:
        detail = (reply.get("error") if isinstance(reply, dict) else "") or (proc.stderr or "").strip()
        return {"error": detail or "The change could not be applied."}
    return reply if isinstance(reply, dict) else {"error": f"Unexpected reply from {name}."}


def _value_label(text: str) -> Gtk.Label:
    label = Gtk.Label(label=text, xalign=1)
    label.set_selectable(True)
    return label


def _avatar_image(user: str, size: int = 72) -> Gtk.Image:
    """The face the greeter would show, falling back to the generic avatar."""
    current = accounts.faces(user)["current"]
    if current:
        try:
            pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(current, size, size, True)
            return Gtk.Image.new_from_pixbuf(pixbuf)
        except GLib.Error:
            pass
    image = Gtk.Image.new_from_icon_name("avatar-default", Gtk.IconSize.DIALOG)
    image.set_pixel_size(size)
    return image


def _show_error(parent, text: str, title: str = "Could not change your account") -> None:
    dlg = Gtk.MessageDialog(transient_for=parent.get_toplevel(), modal=True,
                            message_type=Gtk.MessageType.ERROR, buttons=Gtk.ButtonsType.CLOSE,
                            text=title)
    dlg.format_secondary_text(text)
    dlg.run()
    dlg.destroy()


def _password_state(info: dict) -> str:
    if info.get("pw") == "locked (disabled)":
        return "Locked — no password sign-in"
    if info.get("pw") == "locked":
        return "Locked — this account cannot sign in with a password"
    if info.get("pw") in ("set", "empty"):
        return "Set"
    return "Not readable for your user"


def _expiry_state(info: dict) -> str:
    age = info.get("age") or {}
    expires, days = age.get("expires_days"), age.get("changed_days")
    if expires is None:
        return "Unknown (needs administrator rights)"
    if expires == 0:
        return "Expires immediately (password already expired)"
    if expires >= 99999:
        return "Never expires"
    if days is None:
        return f"Valid for {expires} days"
    left = max(0, expires - days)
    return f"Expires on {age.get('expires_on', '')} ({left} days left)"


def _change_password(parent) -> None:
    if not _open_in_terminal("passwd"):
        _show_error(parent, "No terminal emulator was found (install xfce4-terminal or xterm).",
                    "Could not open the password tool")


def _open_in_terminal(command: str) -> bool:
    payload = "sh -c " + shlex.quote(command + "; printf '\\nPress Enter to close…'; read _")
    terminals = (
        ("xfce4-terminal", ["-e", payload]),
        ("x-terminal-emulator", ["-e", payload]),
        ("gnome-terminal", ["--", "sh", "-c", command + "; printf '\\nPress Enter to close…'; read _"]),
        ("konsole", ["-e", "sh", "-c", command + "; printf '\\nPress Enter to close…'; read _"]),
        ("xterm", ["-e", payload]),
    )
    for name, args in terminals:
        if shutil.which(name):
            return util.spawn([name] + args)
    return False


def _autologin_note(state: dict) -> str:
    if state.get("note"):
        return state["note"]
    if not state.get("supported"):
        return "Automatic login needs LightDM, the OU Linux login screen."
    if state.get("warning"):
        return state["warning"]
    if state.get("enabled"):
        return (f"On. This computer signs in as “{state.get('user', 'you')}” without asking "
                "for a password. The lock screen still requires it.")
    return "Off. The login screen asks for your password."


def _confirm_autologin(parent, user: str) -> bool:
    dlg = Gtk.MessageDialog(transient_for=parent.get_toplevel(), modal=True,
                            message_type=Gtk.MessageType.WARNING, buttons=Gtk.ButtonsType.NONE,
                            text="Turn on automatic login?")
    dlg.format_secondary_text(
        f"This computer will sign in as “{user}” without asking for a password. "
        "Anyone who can start it can use your files and accounts. "
        "The lock screen still asks for your password.")
    dlg.add_button("Cancel", Gtk.ResponseType.CANCEL)
    dlg.add_button("Turn on", Gtk.ResponseType.OK)
    dlg.set_default_response(Gtk.ResponseType.CANCEL)
    answer = dlg.run()
    dlg.destroy()
    return answer == Gtk.ResponseType.OK


def account(cfg):
    p = Page("Account", "Who you are on this computer, and how you get in.")
    info = accounts.info()
    state = autologin.status(info["user"])
    if util.NESTED:
        state = dict(state, supported=False, note="Not available in the nested preview.")

    head = Gtk.Box(spacing=16)
    avatar_box = Gtk.Box()
    avatar_box.pack_start(_avatar_image(info["user"]), False, False, 0)
    head.pack_start(avatar_box, False, False, 0)
    col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
    name_label = Gtk.Label(xalign=0)
    name_label.set_markup(f"<span size='x-large' weight='bold'>"
                          f"{GLib.markup_escape_text(info['name'])}</span>")
    col.pack_start(name_label, False, False, 0)
    sub = Gtk.Label(xalign=0,
                    label=f"{info['user']} · {'Administrator' if info['admin'] else 'Standard user'}"
                          f" · {info['hostname']}")
    sub.get_style_context().add_class("dim-label")
    col.pack_start(sub, False, False, 0)
    head.pack_start(col, True, True, 0)
    p.box.pack_start(head, False, False, 0)

    def refresh_avatar():
        for child in avatar_box.get_children():
            child.destroy()
        avatar_box.pack_start(_avatar_image(info["user"]), False, False, 0)
        avatar_box.show_all()

    # --- profile ------------------------------------------------------------------------------
    prof = p.section("Profile")
    name_row = Gtk.Box(spacing=8)
    name_entry = Gtk.Entry()
    name_entry.set_width_chars(28)
    name_entry.set_text(info["name"])
    name_entry.set_placeholder_text("Full name shown on the login screen")

    def save_display_name():
        text = name_entry.get_text().strip()
        if not text or not 0 < len(text) <= accounts.GECOS_MAX:
            _show_error(p, "The name must be between 1 and 128 characters.")
            return
        if any(ch in accounts._FORBIDDEN for ch in text):
            _show_error(p, "The name cannot contain quotes, braces, slashes or control characters.")
            return
        result = _run_helper("ou-account", "name", text)
        if result.get("error"):
            _show_error(p, result["error"])
            return
        info["name"], info["gecos"] = result.get("name", text), result.get("gecos", "")
        name_label.set_markup(f"<span size='x-large' weight='bold'>"
                              f"{GLib.markup_escape_text(info['name'])}</span>")

    save_name = info_button("Save", lambda: save_display_name())
    name_entry.connect("activate", lambda _e: save_display_name())
    name_row.pack_start(name_entry, True, True, 0)
    name_row.pack_start(save_name, False, False, 0)
    prof.row("Display name", name_row,
             "Shown on the login screen, in the panel menu and in Settings.")
    prof.row("Username", _value_label(info["user"]), "This is the name used on the command line.")
    prof.row("Account type", _value_label("Administrator" if info["admin"] else "Standard user"),
             "Administrators can install software and change system settings.")
    prof.row("Computer name", _value_label(info["hostname"]))

    def choose_picture():
        dlg = Gtk.FileChooserDialog(title="Choose a profile picture",
                                    action=Gtk.FileChooserAction.OPEN)
        dlg.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Use picture", Gtk.ResponseType.OK)
        flt = Gtk.FileFilter()
        flt.set_name("PNG images")
        flt.add_mime_type("image/png")
        flt.add_pattern("*.png")
        dlg.add_filter(flt)
        dlg.set_filename(os.path.expanduser("~"))
        chosen = dlg.get_filename() if dlg.run() == Gtk.ResponseType.OK else ""
        dlg.destroy()
        if not chosen:
            return
        if accounts.image_format(chosen) != "png":
            _show_error(p, "The profile picture must be a PNG.\n\n"
                           "Convert it first with “GIMP” or:  "
                           "mogrify -format png picture.jpeg",
                        "Not a PNG image")
            return
        result = _run_helper("ou-account", "face", chosen)
        if result.get("error"):
            _show_error(p, result["error"])
            return
        info["faces"] = result.get("faces", info["faces"])
        refresh_avatar()

    def remove_picture():
        dlg = Gtk.MessageDialog(transient_for=p.get_toplevel(), modal=True,
                                message_type=Gtk.MessageType.QUESTION,
                                buttons=Gtk.ButtonsType.NONE,
                                text="Remove your profile picture?")
        dlg.format_secondary_text("The login screen will show the generic avatar again.")
        dlg.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dlg.add_button("Remove", Gtk.ResponseType.OK)
        dlg.set_default_response(Gtk.ResponseType.CANCEL)
        answer = dlg.run()
        dlg.destroy()
        if answer != Gtk.ResponseType.OK:
            return
        result = _run_helper("ou-account", "face", "--clear")
        if result.get("error"):
            _show_error(p, result["error"])
            return
        info["faces"] = result.get("faces", info["faces"])
        refresh_avatar()

    picture_row = Gtk.Box(spacing=6)
    if util.NESTED:
        picture_row.pack_start(_value_label("Not available in the nested preview"), False, False, 0)
    else:
        picture_row.pack_start(info_button("Change…", choose_picture), False, False, 0)
        picture_row.pack_start(info_button("Remove", remove_picture), False, False, 0)
    prof.row("Profile picture", picture_row,
             "A PNG used by the login screen and the panel menu"
             + ("" if info["faces"]["current"] == info["faces"]["system"]
                else " (currently one from your home folder)") + ".")

    # --- password -----------------------------------------------------------------------------
    pw = p.section("Password")
    if util.NESTED:
        pw.row("Password", _value_label("Not available in the nested preview"))
    else:
        pw.row("Password", info_button("Change password…", lambda: _change_password(p)),
               "Opens passwd in a terminal. Your current password is required.")
    pw.row("State", _value_label(_password_state(info)),
           "A locked password does not stop automatic login or an SSH key.")
    expiry_label = _value_label(_expiry_state(info))
    pw.row("Expiry", expiry_label, "Read from your account's password settings.")

    if not util.NESTED:
        def never_expires():
            result = _run_helper("ou-account", "password-days", "never")
            if result.get("error"):
                _show_error(p, result["error"])
                return
            info["age"] = result.get("age", info.get("age", {}))
            expiry_label.set_text(_expiry_state(info))

        def expires_in(days):
            result = _run_helper("ou-account", "password-days", str(days))
            if result.get("error"):
                _show_error(p, result["error"])
                return
            info["age"] = result.get("age", info.get("age", {}))
            expiry_label.set_text(_expiry_state(info))

        expander = Gtk.Expander.new("Change the expiry")
        row = Gtk.Box(spacing=6)
        row.pack_start(info_button("Never expires", never_expires), False, False, 0)
        for days in (90, 180, 365):
            row.pack_start(info_button(f"{days} days", lambda d=days: expires_in(d)), False, False, 0)
        expander.add(row)
        pw.add_widget(expander)

    # --- sign in ------------------------------------------------------------------------------
    signin = p.section("Sign in")
    sw = Gtk.Switch()
    sw.set_active(bool(state.get("enabled")))
    if not state.get("supported") or util.NESTED:
        sw.set_sensitive(False)
    signin.row("Log in automatically", sw,
               "Skip the LightDM login screen and sign in to OU Desktop as this user.")
    dm_label = {"lightdm": "LightDM"}.get(state.get("dm", ""), state.get("dm") or "Not detected")
    signin.row("Login manager", _value_label(dm_label),
               "Automatic login is stored in /etc/lightdm/lightdm.conf.d/99-ou-autologin.conf."
               if state.get("supported") else "OU Settings can only change LightDM automatic login.")
    signin.row("Keyring", _value_label("Installed" if info.get("keyring") == "present"
                                       else "Not installed"),
               "Automatic login cannot unlock a keyring, so apps may still ask for the "
               "password that protects your saved keys.")

    # --- screen lock bypass ---------------------------------------------------
    lock_sec = p.section("Screen lock")
    skip_sw = Gtk.Switch()
    skip_sw.set_active(bool(cfg.get("security.skip_login_on_blank", False)))

    def skip_changed(w, _p):
        cfg.set("security.skip_login_on_blank", w.get_active())
        if w.get_active():
            subprocess.Popen(["pkill", "-x", "light-locker"])
        elif shutil.which("light-locker"):
            subprocess.Popen(["light-locker"])

    skip_sw.connect("notify::active", skip_changed)
    lock_sec.row("Skip the password after the screen turns off or locks", skip_sw,
                 "No login page after monitor off / lock screen. Also stops light-locker.")

    # --- administrator (sudo) credential window -------------------------------
    sudo_sec = p.section("Administrator access")
    timeout_cb = Gtk.ComboBoxText()
    for value, label in (("5", "5 minutes"), ("15", "15 minutes"), ("30", "30 minutes"),
                         ("60", "1 hour"), ("120", "2 hours"), ("-1", "Until reboot"),
                         ("0", "Always ask")):
        timeout_cb.append(value, label)
    timeout_cb.set_active_id(str(int(cfg.get("security.sudo_timeout", 60) or 60)))
    share_sw = switch(cfg, "security.sudo_global", True)

    def apply_sudo():
        minutes = int(cfg.get("security.sudo_timeout", 60) or 60)
        shared = "1" if cfg.get("security.sudo_global", True) else "0"
        subprocess.Popen(["pkexec", "ou-sudo", "set", str(minutes), shared],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def timeout_changed(w):
        if w.get_active_id():
            cfg.set("security.sudo_timeout", int(w.get_active_id()))
            apply_sudo()

    timeout_cb.connect("changed", timeout_changed)
    share_sw.connect("notify::active", lambda *_: apply_sudo())
    forget = Gtk.Button(label="Forget now")
    forget.connect("clicked", lambda *_: subprocess.Popen(["sudo", "-k"]))
    sudo_sec.row("Remember administrator password for", timeout_cb,
                 "How long sudo keeps your password. Applies to the terminal and to AI commands.")
    sudo_sec.row("Share the window between terminals", share_sw,
                 "Recommended: authenticate once and every terminal (and the AI) reuses it.")
    sudo_sec.row("Forget the saved password", forget,
                 "Clears the sudo timestamp immediately.")

    note = Gtk.Label(xalign=0)
    note.set_line_wrap(True)
    note.set_max_width_chars(78)
    note.get_style_context().add_class("dim-label")
    note.set_text(_autologin_note(state))
    p.box.pack_start(note, False, False, 0)

    guard = {"busy": False}

    def refresh_note():
        note.set_text(_autologin_note(state))

    def done(reply):
        guard["busy"] = True
        try:
            sw.set_sensitive(bool(state.get("supported")) and not util.NESTED)
            if not isinstance(reply, dict) or reply.get("error"):
                _show_error(p, (reply or {}).get("error", "The change could not be applied."),
                            "Could not change automatic login")
                sw.set_active(bool(state.get("enabled")))
                refresh_note()
                return
            state.update(reply)
            sw.set_active(bool(state.get("enabled")))
            refresh_note()
        finally:
            guard["busy"] = False

    def toggled(widget, _param):
        if guard["busy"]:
            return
        enable = widget.get_active()
        if enable and not _confirm_autologin(p, info["user"]):
            guard["busy"] = True
            widget.set_active(False)
            guard["busy"] = False
            return
        guard["busy"] = True
        widget.set_sensitive(False)
        note.set_text("Applying…")
        util.in_thread(_run_helper, "ou-autologin", "on" if enable else "off", done=done)

    sw.connect("notify::active", toggled)

    # --- recent logins ------------------------------------------------------------------------
    if info.get("last"):
        recent = p.section("Recent logins")
        for entry in info["last"]:
            recent.row(entry["time"], _value_label(f"{entry['line']} · {entry['host']}"))
    return p

# ---------------------------------------------------------------------------------------------
def _autostart_entries():
    user = os.path.join(GLib.get_user_config_dir(), "autostart")
    seen, out = {}, []
    for d, system in ((user, False), ("/etc/xdg/autostart", True)):
        for path in sorted(glob.glob(os.path.join(d, "*.desktop"))):
            name = os.path.basename(path)
            if name in seen:
                continue
            cp = configparser.RawConfigParser(strict=False)
            cp.optionxform = str
            try:
                cp.read(path, encoding="utf-8")
                e = cp["Desktop Entry"]
            except (configparser.Error, KeyError, UnicodeDecodeError):
                continue
            only = e.get("OnlyShowIn", "")
            if only and not ({"OU", "XFCE"} & set(only.split(";"))):
                continue
            enabled = e.get("Hidden", "false").lower() != "true" and e.get("X-GNOME-Autostart-enabled", "true").lower() != "false"
            seen[name] = True
            out.append(dict(file=name, name=e.get("Name", name), exec=e.get("Exec", ""), enabled=enabled, system=system, path=path))
    return out


def _set_autostart(entry, on: bool):
    user = os.path.join(GLib.get_user_config_dir(), "autostart")
    os.makedirs(user, exist_ok=True)
    dst = os.path.join(user, entry["file"])
    cp = configparser.RawConfigParser(strict=False)
    cp.optionxform = str
    cp.read(entry["path"], encoding="utf-8")
    cp["Desktop Entry"]["Hidden"] = "false" if on else "true"
    cp["Desktop Entry"]["X-GNOME-Autostart-enabled"] = "true" if on else "false"
    with open(dst, "w", encoding="utf-8") as fh:
        cp.write(fh, space_around_delimiters=False)


def _pkexec_power(kind: str, value: str):
    subprocess.Popen(["pkexec", "ou-power", kind, value],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _power_combo(current: str, options, on_change):
    cb = Gtk.ComboBoxText()
    for value, label in options:
        cb.append(value, label)
    if not cb.set_active_id(current):
        cb.set_active(0)
    cb.connect("changed", lambda w: w.get_active_id() and on_change(w.get_active_id()))
    return cb


def power_page(cfg):
    p = Page("Power Management", "Control screen blanking and what happens when the computer is left idle.")

    br = power.brightness()
    if br.get("available"):
        s0 = p.section("Brightness")
        slider = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)
        slider.set_value(float(br.get("percent", 50)))
        slider.set_digits(0)
        slider.set_value_pos(Gtk.PositionType.RIGHT)
        slider.set_size_request(220, -1)
        guard = {"busy": False}
        def on_brightness(w):
            if not guard["busy"]:
                power.set_brightness(int(round(w.get_value())))
        slider.connect("value-changed", on_brightness)
        def sync_brightness():
            if not slider.is_focus():
                cur = power.brightness()
                if cur.get("available") and abs(float(cur.get("percent", 0)) - slider.get_value()) >= 1:
                    guard["busy"] = True
                    slider.set_value(float(cur.get("percent", 0)))
                    guard["busy"] = False
            return True
        GLib.timeout_add_seconds(2, sync_brightness)
        s0.row("Screen brightness", slider,
               "Shared with the Quick Panel brightness slider - both read and write the same hardware.")

    s = p.section("Display")
    s.row("Turn off monitor after", scale(cfg, "power.monitor_off_min", 0, 120, 1, 10),
          "Minutes of inactivity before the screen sleeps. 0 keeps it on forever. "
          "Applied immediately and at every login.")
    if power.has_battery():
        s.row("On battery, turn off monitor after", scale(cfg, "power.monitor_off_min_battery", 0, 120, 1, 0),
              "0 = use the value above.")
    s.row("Dim before turning off", switch(cfg, "power.dim_before_off", False),
          "Fades the screen 45 seconds before it sleeps.")
    s.row("Dim level", scale(cfg, "power.dim_level", 5, 80, 5, 20), "Percent brightness while dimmed.")
    btn = Gtk.Button(label="Apply now")
    btn.connect("clicked", lambda *_: power.apply_display())
    s.row("Screen blanking", btn, "Re-applies the monitor timeout to this session.")

    s2 = p.section("Lock screen")
    s2.row("Lock after", scale(cfg, "power.lock_min", 0, 120, 1, 0),
           "Minutes of inactivity (0 = never). Uses light-locker.")
    s2.row("Also blank the screen when locking", switch(cfg, "power.blank_on_lock", True),
           "Turns the display off as soon as the screen is locked.")

    actions = [("nothing", "Do nothing"), ("lock", "Lock the screen"), ("suspend", "Suspend")]
    if power.can_hibernate():
        actions.append(("hibernate", "Hibernate"))
    actions.append(("shutdown", "Shut down"))

    s3 = p.section("Idle action")
    s3.row("When idle for", scale(cfg, "power.idle_min", 0, 240, 1, 0),
           "Minutes of inactivity (0 = never).")
    s3.row("Do this", combo(cfg, "power.idle_action", actions, "nothing"),
           "Runs once the idle time above is reached. Please save your work first.")

    if power.has_lid() or power.has_power_button():
        s4 = p.section("Hardware buttons")
        logind = power.read_logind()
        if power.has_lid():
            s4.row("When the lid is closed",
                   _power_combo(logind["lid"] or "suspend",
                                [("suspend", "Suspend")]
                                + ([("hibernate", "Hibernate")] if power.can_hibernate() else [])
                                + [("poweroff", "Shut down"), ("ignore", "Do nothing")],
                                lambda v: _pkexec_power("lid", v)),
                   "A lid switch was detected. Applies immediately (logind reload).")
        if power.has_power_button():
            s4.row("When the power button is pressed",
                   _power_combo(logind["powerkey"] or "poweroff",
                                [("poweroff", "Shut down"), ("suspend", "Suspend")]
                                + ([("hibernate", "Hibernate")] if power.can_hibernate() else [])
                                + [("ignore", "Do nothing")],
                                lambda v: _pkexec_power("powerkey", v)),
                   "An ACPI power button was detected. Applies immediately (logind reload).")

    if power.has_battery():
        s5 = p.section("Battery")
        s5.row("On battery, idle action after", scale(cfg, "power.idle_min_battery", 0, 240, 1, 0),
               "Minutes. 0 = use the idle time above.")
        s5.row("On battery, do this", combo(cfg, "power.idle_action_battery", actions, "nothing"),
               "Overrides the idle action while unplugged.")
        s5.row("Low battery warning at", scale(cfg, "power.battery_warn", 0, 50, 1, 15),
               "Percent. Shows a notification, at most every 10 minutes.")
        s5.row("Critical battery at", scale(cfg, "power.battery_critical", 0, 30, 1, 5), "Percent.")
        s5.row("Critical battery action",
               combo(cfg, "power.battery_action", actions, "suspend"),
               "Runs when the critical level is reached while on battery.")

    if power.has_ppd():
        s6 = p.section("CPU power profile")
        profiles = power.ppd_profiles()
        cb = Gtk.ComboBoxText()
        for prof in profiles:
            cb.append(prof, prof.replace("-", " ").title())
        cb.set_active_id(power.ppd_current())
        cb.connect("changed", lambda w: w.get_active_id() and power.ppd_set(w.get_active_id()))
        s6.row("Profile", cb, "Balanced, performance or power saver (power-profiles-daemon).")

    if power.charge_limit_paths():
        s7 = p.section("Battery care")
        box = Gtk.Box(spacing=6)
        limit = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 50, 100, 5)
        cur = power.charge_limit()
        if cur is not None:
            limit.set_value(cur)
        limit.set_value_pos(Gtk.PositionType.RIGHT)
        limit.set_size_request(180, -1)
        apply_btn = Gtk.Button(label="Apply")
        apply_btn.connect("clicked", lambda *_: subprocess.Popen(
            ["pkexec", "ou-power", "charge-limit", str(int(limit.get_value()))]))
        box.pack_start(limit, False, False, 0)
        box.pack_start(apply_btn, False, False, 0)
        s7.row("Charge limit", box,
               "Stops charging at this percentage to extend battery life.")

    note = Gtk.Label(xalign=0)
    note.set_line_wrap(True)
    note.set_markup("<small>Idle detection uses <tt>xprintidle</tt>. "
                    "Suspend and shut down go through systemd and may be blocked by "
                    "apps that hold an inhibitor (e.g. a video player). Idle actions are "
                    "skipped while an app holds an idle inhibitor.</small>")
    p.box.pack_start(note, False, False, 0)
    return p


def startup(cfg):
    p = Page("Startup", "Programs that start when you log in to OU Desktop.")
    s0 = p.section("OU components")
    s0.row("OU Update Manager in the tray", switch(cfg, "session.autostart_update_manager", True), "Starts `ou-update-manager --tray` with the session.")
    s = p.section("Applications")
    def populate():
        for c in s.list.get_children():
            c.destroy()
        for e in _autostart_entries():
            sw = Gtk.Switch()
            sw.set_active(e["enabled"])
            sw.connect("notify::active", lambda w, _p, e=e: _set_autostart(e, w.get_active()))
            s.row(e["name"], sw, e["exec"][:70] + ("   (system)" if e["system"] else ""))
        if not s.list.get_children():
            s.row("No autostart entries")
    populate()
    def add():
        dlg = Gtk.Dialog(title="Add startup program", flags=Gtk.DialogFlags.MODAL)
        dlg.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Add", Gtk.ResponseType.OK)
        grid = Gtk.Grid(column_spacing=10, row_spacing=10, margin=16)
        n, c = Gtk.Entry(), Gtk.Entry()
        n.set_width_chars(30)
        c.set_width_chars(30)
        grid.attach(Gtk.Label(label="Name", xalign=1), 0, 0, 1, 1)
        grid.attach(n, 1, 0, 1, 1)
        grid.attach(Gtk.Label(label="Command", xalign=1), 0, 1, 1, 1)
        grid.attach(c, 1, 1, 1, 1)
        dlg.get_content_area().add(grid)
        dlg.show_all()
        if dlg.run() == Gtk.ResponseType.OK and n.get_text().strip() and c.get_text().strip():
            user = os.path.join(GLib.get_user_config_dir(), "autostart")
            os.makedirs(user, exist_ok=True)
            fn = "ou-custom-" + "".join(ch for ch in n.get_text().lower() if ch.isalnum()) + ".desktop"
            with open(os.path.join(user, fn), "w", encoding="utf-8") as fh:
                fh.write(f"[Desktop Entry]\nType=Application\nName={n.get_text().strip()}\nExec={c.get_text().strip()}\nX-GNOME-Autostart-enabled=true\n")
            populate()
        dlg.destroy()
    p.box.pack_start(info_button("Add program…", add), False, False, 0)
    return p


def about(cfg):
    p = Page(f"OU Desktop {__version__}", "A lightweight X11 desktop shell for OU Linux. These are the pieces it relies on:")
    s = p.section("Component health")
    checks = [
        ("xfwm4", "Window manager (xfwm4)", "Required. Draws window borders."),
        ("xfsettingsd", "Settings daemon (xfsettingsd)", "Applies GTK theme / fonts live to running apps."),
        ("xfconf-query", "xfconf-query", "Used for border theme, button layout, shortcuts."),
        ("xprop", "xprop", "Reserves panel space so maximised windows don't cover it."),
        ("nmcli", "NetworkManager (nmcli)", "Wi-Fi and Ethernet tiles."),
        ("bluetoothctl", "BlueZ (bluetoothctl)", "Bluetooth tile."),
        ("pactl", "PulseAudio / PipeWire (pactl)", "Sound tile and volume slider."),
        ("brightnessctl", "brightnessctl", "Hardware brightness (falls back to software dimming)."),
        ("rfkill", "rfkill", "Airplane mode."),
        ("ou-update-manager", "OU Update Manager", "Tray icon and Updates card."),
        ("notify-send", "libnotify-bin (notify-send)", "Test notifications."),
        ("light-locker-command", "Screen locker", "light-locker (or xflock4 / loginctl) for the lock tile."),
        ("pavucontrol", "pavucontrol", "Opened by “Sound settings”."),
        ("nm-connection-editor", "nm-connection-editor", "Opened by “Network settings”."),
    ]
    for cmd, title, desc in checks:
        ok = util.have(cmd) or (cmd == "light-locker-command" and (util.have("xflock4") or util.have("xfce4-screensaver")))
        lab = Gtk.Label()
        lab.set_markup("<span foreground='#2aa866'>● found</span>" if ok else "<span foreground='#d9502e'>● missing</span>")
        s.row(title, lab, desc)
    s2 = p.section("Shell")
    def restart():
        util.run(["pkill", "-f", "bin/ou-shell"])
        GLib.timeout_add(1200, lambda: (util.spawn(["ou-shell"]) if util.run(["pgrep", "-f", "bin/ou-shell"]).returncode != 0 else None, False)[1])
    s2.add_widget(info_button("Restart shell", restart))
    return p
