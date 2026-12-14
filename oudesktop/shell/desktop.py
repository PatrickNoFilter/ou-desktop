"""Desktop window: wallpaper, icons (Home, File System, Trash, ~/Desktop) and context menu."""

from __future__ import annotations

import os
import shutil

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk  # noqa: E402

from .. import theme, tiling, util  # noqa: E402
from . import common  # noqa: E402


class DesktopIcon(Gtk.EventBox):
    def __init__(self, desk, label, gicon, activate, menu_items=None, size=64):
        super().__init__()
        self.desk, self._activate, self._menu_items = desk, activate, menu_items or []
        self._menu = None
        self.set_can_focus(True)
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.KEY_PRESS_MASK)
        self.get_style_context().add_class("ou-desk-icon")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.set_border_width(6)
        self.add(box)
        img = Gtk.Image.new_from_gicon(gicon, Gtk.IconSize.DIALOG)
        img.set_pixel_size(size)
        lab = Gtk.Label(label=label)
        lab.set_line_wrap(True)
        lab.set_max_width_chars(12)
        lab.set_lines(2)
        lab.set_ellipsize(3)
        lab.set_justify(Gtk.Justification.CENTER)
        box.pack_start(img, False, False, 0)
        box.pack_start(lab, False, False, 0)
        self.connect("button-press-event", self._press)
        self.connect("key-press-event", lambda _w, ev: (self._activate(), True)[1] if ev.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) else False)
        self.show_all()

    def _press(self, _w, ev):
        self.grab_focus()
        if ev.button == 1 and ev.type == Gdk.EventType._2BUTTON_PRESS:
            self._activate()
        elif ev.button == 3:
            menu = Gtk.Menu()
            menu.get_style_context().add_class("ou-menu")
            for label, fn in [("Open", self._activate)] + self._menu_items:
                mi = Gtk.MenuItem(label=label)
                mi.connect("activate", lambda _w, f=fn: f())
                menu.append(mi)
            util.hold_menu(self, menu)
            menu.show_all()
            menu.attach_to_widget(self, None)
            menu.popup_at_pointer(ev)
        return True


class Desktop(Gtk.Window):
    def __init__(self, shell):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.shell, self.cfg = shell, shell.cfg
        self._cache = (None, None)
        self._pb = None
        self.set_title("OU Desktop")
        self.set_role("ou-desktop")
        self.set_decorated(False)
        self.set_type_hint(Gdk.WindowTypeHint.DESKTOP)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_accept_focus(True)
        self.stick()
        self.get_style_context().add_class("ou-desktop")
        self.overlay = Gtk.Overlay()
        self.add(self.overlay)
        self.canvas = Gtk.DrawingArea()
        self.canvas.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.canvas.connect("draw", self._draw)
        self.canvas.connect("button-press-event", self._canvas_press)
        self.overlay.add(self.canvas)
        self.fixed = Gtk.Fixed()
        self.overlay.add_overlay(self.fixed)
        self.overlay.set_overlay_pass_through(self.fixed, True)
        self.icons: list[Gtk.Widget] = []
        self._menu = None
        self.get_screen().connect("monitors-changed", lambda *_: self.apply_config())
        try:
            self._vol_mon = Gio.VolumeMonitor.get()
            self._vol_mon.connect("mount-added", lambda *_: self._queue_icons())
            self._vol_mon.connect("mount-removed", lambda *_: self._queue_icons())
        except Exception:
            self._vol_mon = None
        self.cfg.connect("changed", lambda _c, s: s in ("desktop", "wallpaper", "panel", "appearance") and self.apply_config())
        self.shell.appearance.connect("theme-changed", lambda *_: self.apply_config())
        self._dir, self._mon, self._icons_id = None, None, 0
        self.apply_config()

    def _desktop_dir(self) -> str:
        # user_dir() rejects a $HOME XDG_DESKTOP_DIR (the value a fresh image
        # leaves behind), so the desktop really is ~/Desktop, not the home folder.
        return util.user_dir("DESKTOP", "~/Desktop")

    def _watch_dir(self, path: str):
        if self._mon is not None:
            self._mon.cancel()
            self._mon = None
        self._dir = path
        if os.path.isdir(path):
            self._mon = Gio.File.new_for_path(path).monitor_directory(Gio.FileMonitorFlags.NONE, None)
            self._mon.connect("changed", lambda *_: self._queue_icons())

    # -- wallpaper ----------------------------------------------------------------------
    def wallpaper_path(self) -> str:
        w = self.cfg.section("wallpaper")
        if w.get("follow_theme", True) or not w.get("path"):
            return theme.wallpaper_for_theme(self.shell.appearance.theme)
        return w.get("path")

    def _scaled(self, path, w, h, style):
        key = (path, w, h, style)
        if self._cache[0] == key:
            return self._cache[1]
        try:
            pb = GdkPixbuf.Pixbuf.new_from_file(path)
        except GLib.Error:
            return None
        iw, ih = pb.get_width(), pb.get_height()
        surf = None
        if style == "stretch":
            pb2 = pb.scale_simple(w, h, GdkPixbuf.InterpType.BILINEAR)
            ox = oy = 0
        elif style == "fit":
            s = min(w / iw, h / ih)
            pb2 = pb.scale_simple(max(1, int(iw * s)), max(1, int(ih * s)), GdkPixbuf.InterpType.BILINEAR)
            ox, oy = (w - pb2.get_width()) // 2, (h - pb2.get_height()) // 2
        elif style == "center":
            pb2, ox, oy = pb, (w - iw) // 2, (h - ih) // 2
        elif style == "tile":
            pb2, ox, oy = pb, 0, 0
        else:  # zoom (cover)
            s = max(w / iw, h / ih)
            pb2 = pb.scale_simple(max(w, int(iw * s + .5)), max(h, int(ih * s + .5)), GdkPixbuf.InterpType.BILINEAR)
            ox, oy = (w - pb2.get_width()) // 2, (h - pb2.get_height()) // 2
        self._cache = (key, (pb2, ox, oy))
        return self._cache[1]

    def _draw(self, widget, cr):
        w, h = widget.get_allocated_width(), widget.get_allocated_height()
        cr.set_source_rgb(0.04, 0.09, 0.16)
        cr.paint()
        path = self.wallpaper_path()
        if not path or not os.path.exists(path):
            return False
        style = self.cfg.get("wallpaper.style", "zoom")
        res = self._scaled(path, w, h, style)
        if not res:
            return False
        pb, ox, oy = res
        if style == "tile":
            tw, th = pb.get_width(), pb.get_height()
            for yy in range(0, h, th):
                for xx in range(0, w, tw):
                    Gdk.cairo_set_source_pixbuf(cr, pb, xx, yy)
                    cr.paint()
        else:
            Gdk.cairo_set_source_pixbuf(cr, pb, ox, oy)
            cr.paint()
        return False

    # -- layout ----------------------------------------------------------------------------
    def apply_config(self):
        # re-resolve every time: the XDG dir may have been fixed after startup
        path = self._desktop_dir()
        if path != self._dir:
            self._watch_dir(path)
        g = common.geometry()
        self.set_default_size(g.width, g.height)
        self.resize(g.width, g.height)
        self.move(g.x, g.y)
        self._cache = (None, None)
        self.show_all()
        self.set_keep_below(True)
        self.canvas.queue_draw()
        self._queue_icons()

    def _queue_icons(self):
        if not self._icons_id:
            self._icons_id = GLib.timeout_add(120, self._build_icons)

    def _entries(self):
        c = self.cfg.section("desktop")
        out = []
        size = int(c.get("icon_size", 64))
        home = GLib.get_home_dir()
        if c.get("show_home", True):
            out.append(("Home", Gio.ThemedIcon.new("user-home"), lambda: self._open_path(home), []))
        if c.get("show_computer", True):
            out.append(("File System", Gio.ThemedIcon.new("drive-harddisk"), lambda: self._open_path("/"), []))
        if c.get("show_trash", True):
            full = self._trash_has_items()
            extra = [("Empty Trash", self._empty_trash)] if full else []
            out.append(("Trash", Gio.ThemedIcon.new("user-trash-full" if full else "user-trash"),
                        self._open_trash, extra))
        if c.get("show_devices", True):
            out.extend(self._device_entries())
        if c.get("show_files", True) and os.path.isdir(self._dir):
            try:
                names = sorted(os.listdir(self._dir), key=str.lower)
            except OSError:
                names = []
            for name in names:
                if name.startswith("."):
                    continue
                path = os.path.join(self._dir, name)
                gf = Gio.File.new_for_path(path)
                label, icon = name, None
                if name.endswith(".desktop"):
                    if not os.access(path, os.X_OK):
                        try:  # desktop files must be executable to launch
                            os.chmod(path, os.stat(path).st_mode | 0o111)
                        except OSError:
                            pass
                    try:
                        app = Gio.DesktopAppInfo.new_from_filename(path)
                    except TypeError:       # PyGObject raises instead of returning None
                        app = None
                    if app is None:
                        continue
                    label, icon = app.get_name(), app.get_icon()
                    act = (lambda a=app, line=app.get_commandline() or "": self._launch_desktop(line, a))
                else:
                    try:
                        info = gf.query_info("standard::icon,standard::display-name", 0, None)
                        icon, label = info.get_icon(), info.get_display_name()
                    except GLib.Error:
                        continue
                    if os.path.isdir(path):
                        act = (lambda p=path: self._open_path(p))
                    else:
                        act = (lambda u=gf.get_uri(): Gio.AppInfo.launch_default_for_uri(u, None))
                trash = (lambda f=gf: f.trash(None))
                out.append((label, icon or Gio.ThemedIcon.new("text-x-generic"), act, [("Move to Trash", trash)]))
        return out, size

    def _build_icons(self):
        self._icons_id = 0
        for w in self.icons:
            w.destroy()
        self.icons = []
        if not self.cfg.get("desktop.show_icons", True):
            return False
        entries, size = self._entries()
        g = common.geometry()
        panel_h = int(self.cfg.get("panel.height", 34)) if self.cfg.get("panel.enabled", True) and self.cfg.get("panel.position") == "top" else 0
        bottom = int(self.cfg.get("panel.height", 34)) if self.cfg.get("panel.position") == "bottom" else 0
        cell_w, cell_h = size + 36, size + 52
        top, left = panel_h + 14, 14
        if self.cfg.get("dock.enabled", True) and self.cfg.get("dock.position") == "left" and self.cfg.get("dock.behavior") == "always":
            left += int(self.cfg.get("dock.icon_size", 44)) + 40          # keep clear of a reserved left dock
        rows = max(1, (g.height - top - bottom - 20) // cell_h)
        for i, (label, icon, act, extra) in enumerate(entries):
            ic = DesktopIcon(self, label, icon, act, extra, size)
            ic.set_size_request(cell_w, -1)
            self.fixed.put(ic, left + (i // rows) * cell_w, top + (i % rows) * cell_h)
            self.icons.append(ic)
        self.fixed.show_all()
        return False

    # -- menu -------------------------------------------------------------------------------------
    def _canvas_press(self, _w, ev):
        self.grab_focus()
        if ev.button != 3:
            return False
        menu = Gtk.Menu()
        menu.get_style_context().add_class("ou-menu")
        def add(label, fn):
            mi = Gtk.MenuItem(label=label)
            mi.connect("activate", lambda *_: fn())
            menu.append(mi)
        add("New Folder", self._new_folder)
        add("Open Terminal Here", lambda: util.spawn_shell(f'cd "{self._dir}" && (exo-open --launch TerminalEmulator || x-terminal-emulator || xterm)'))
        menu.append(Gtk.SeparatorMenuItem())
        layout = Gtk.MenuItem(label="Window Layout")
        layout.set_submenu(tiling.layout_menu(self.cfg))
        menu.append(layout)
        menu.append(Gtk.SeparatorMenuItem())
        add("Change Wallpaper…", lambda: common.open_settings("wallpaper"))
        add("Appearance…", lambda: common.open_settings("appearance"))
        add("Desktop Settings…", lambda: common.open_settings("desktop"))
        add("OU Settings", lambda: common.open_settings())
        menu.append(Gtk.SeparatorMenuItem())
        add("Refresh", self._queue_icons)
        add("Restart Desktop", self.shell.restart)
        util.hold_menu(self, menu)
        menu.show_all()
        menu.attach_to_widget(self, None)
        menu.popup_at_pointer(ev)
        return True

    def _new_folder(self):
        os.makedirs(self._dir, exist_ok=True)
        base, n = os.path.join(self._dir, "New Folder"), 1
        path = base
        while os.path.exists(path):
            n += 1
            path = f"{base} {n}"
        try:
            os.mkdir(path)
        except OSError as exc:
            util.log("cannot create folder:", exc)

    def _empty_trash(self):
        if not common.confirm(self, "Empty Trash",
                              "All items in the trash will be permanently deleted.",
                              "Empty Trash"):
            return
        def work():
            util.run(["gio", "trash", "--empty"])
        util.in_thread(work, done=lambda _res: self._queue_icons())

    @staticmethod
    def _launch_desktop(exec_line: str, app) -> None:
        """Launch a .desktop file even when GVFS has not marked it trusted.

        DesktopAppInfo.launch() refuses untrusted files, and the live
        installer shortcut cannot carry per-user trust metadata, so its Exec
        line is run directly (the shortcut is executable).
        """
        import shlex
        import subprocess
        args = [a for a in shlex.split(exec_line or "") if not a.startswith("%")]
        if args:
            try:
                subprocess.Popen(args, start_new_session=True)
                return
            except OSError:
                pass
        try:
            app.launch([], Gdk.Display.get_default().get_app_launch_context())
        except GLib.Error:
            pass

    def _open_path(self, path):
        """Open a folder in OU File Manager, else the MIME default, else a terminal."""
        exe = shutil.which("ou-file-manager")
        if exe:
            util.spawn([exe, str(path)])
            return
        if util.out(["xdg-mime", "query", "default", "inode/directory"]):
            util.spawn(["xdg-open", str(path)])
            return
        # no file manager and no handler: open a terminal there instead of doing nothing
        util.spawn_shell(f'cd "{path}" && (exo-open --launch TerminalEmulator || x-terminal-emulator || xterm)')

    def _open_trash(self):
        # open the freedesktop trash folder directly: no gvfs/trash URI needed
        path = os.path.join(GLib.get_home_dir(), ".local/share/Trash/files")
        try:
            os.makedirs(path, exist_ok=True)
        except OSError:
            pass
        self._open_path(path)

    def _device_entries(self):
        """Mounted disks and unmounted removable volumes as desktop icons."""
        out = []
        try:
            monitor = Gio.VolumeMonitor.get()
        except Exception as exc:  # no volume monitor in this session
            util.log("no volume monitor:", exc)
            return out
        for mount in monitor.get_mounts():
            root = mount.get_root()
            path = root.get_path() if root else None
            if not path or path == "/" or path.startswith(("/run", "/sys", "/proc", "/dev", "/boot")):
                continue
            volume = mount.get_volume()
            label = (volume.get_name() if volume else None) or mount.get_name() or os.path.basename(path) or path
            icon = mount.get_icon() or (volume.get_icon() if volume else None) or Gio.ThemedIcon.new("drive-harddisk")
            out.append((label, icon, (lambda p=path: self._open_path(p)), []))
        for volume in monitor.get_volumes():
            if volume.get_mount() is not None or not volume.can_mount():
                continue
            label = volume.get_name() or "Disk"
            icon = volume.get_icon() or Gio.ThemedIcon.new("drive-harddisk")
            out.append((label, icon, (lambda v=volume: self._mount_and_open(v)), []))
        return out

    def _mount_and_open(self, volume):
        def done(vol, result):
            try:
                vol.mount_finish(result)
            except GLib.Error as exc:
                util.log("cannot mount", vol.get_name(), exc)
                return
            mount = vol.get_mount()
            root = mount.get_root() if mount else None
            if root and root.get_path():
                self._open_path(root.get_path())
            self._queue_icons()

        volume.mount(Gio.MountMountFlags.NONE, Gio.MountOperation(), None, done)

    @staticmethod
    def _trash_has_items() -> bool:
        info = os.path.join(GLib.get_home_dir(), ".local/share/Trash/info")
        try:
            return any(name.endswith(".trashinfo") for name in os.listdir(info))
        except OSError:
            return False
