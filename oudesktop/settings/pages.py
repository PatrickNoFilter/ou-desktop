"""OU Settings pages."""

from __future__ import annotations

import configparser
import glob
import os

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk  # noqa: E402

from .. import __version__, theme, util  # noqa: E402
from ..config import TILE_IDS  # noqa: E402
from .widgets import Page, combo, entry, info_button, reorder_list, scale, switch  # noqa: E402

PAGE_ORDER = [
    ("appearance", "Appearance", "preferences-desktop-theme"),
    ("wallpaper", "Wallpaper", "preferences-desktop-wallpaper"),
    ("panel", "Panel", "preferences-desktop"),
    ("dock", "Dock", "view-app-grid-symbolic"),
    ("desktop", "Desktop Icons", "user-desktop"),
    ("quick", "Quick Settings", "preferences-system"),
    ("notifications", "Notifications", "preferences-system-notifications"),
    ("windows", "Windows", "preferences-system-windows"),
    ("startup", "Startup", "system-run"),
    ("about", "About & Health", "help-about"),
]

TILE_LABELS = {"wifi": "Wi-Fi", "lan": "Ethernet (LAN)", "bluetooth": "Bluetooth", "sound": "Sound", "night": "Night mode",
               "dnd": "Do not disturb", "airplane": "Airplane mode", "screenshot": "Screenshot", "lock": "Lock screen"}

CLOCK_PRESETS = [("%a %d %b  %H:%M", "Mon 30 Nov  14:32"), ("%H:%M", "14:32"), ("%I:%M %p", "02:32 PM"),
                 ("%a %H:%M:%S", "Mon 14:32:07"), ("%d/%m/%Y  %H:%M", "30/11/2026  14:32"), ("%A, %d %B  %H:%M", "Monday, 30 November  14:32")]


def build_pages(cfg) -> dict[str, Gtk.Widget]:
    return {
        "appearance": appearance(cfg), "wallpaper": wallpaper(cfg), "panel": panel(cfg), "dock": dock(cfg),
        "desktop": desktop(cfg), "quick": quick(cfg), "notifications": notifications(cfg),
        "windows": windows(cfg), "startup": startup(cfg), "about": about(cfg),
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
    s.row("Files in ~/Desktop", switch(cfg, "desktop.show_files", True))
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
