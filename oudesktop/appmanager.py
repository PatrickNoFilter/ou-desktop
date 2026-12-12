"""OU App Manager - install .deb packages and remove installed apps.

Double-clicking a .deb in the file manager opens this app (see the desktop
entry's MimeType), right-clicking an app offers to uninstall its package.
Privileged work runs through pkexec, so PolicyKit asks the user for a password.
"""

from __future__ import annotations

import os
import subprocess
import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

APP_ID = "org.oulinux.AppManager"


def human_size(n: int) -> str:
    value = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{n} B"


def package_for_desktop(path: str) -> str | None:
    """Which dpkg package owns this .desktop file?

    A local copy in ~/.local/share/applications shadows the packaged one, so
    also check the system copy with the same file name.
    """
    if not path:
        return None
    candidates = [path]
    base = os.path.basename(path)
    for directory in ("/usr/share/applications", "/usr/local/share/applications"):
        candidates.append(os.path.join(directory, base))
    for candidate in candidates:
        try:
            out = subprocess.run(["dpkg-query", "-S", candidate], capture_output=True,
                                 text=True, timeout=5)
        except (OSError, subprocess.SubprocessError):
            continue
        if out.returncode != 0:
            continue
        line = out.stdout.splitlines()[0] if out.stdout else ""
        package = line.split(":")[0].split(",")[0].strip()
        if package:
            return package
    return None


def flatpak_app_for_desktop(path: str) -> str | None:
    """Which Flatpak application owns this .desktop file?"""
    if not path:
        return None
    real = os.path.realpath(path)
    if "flatpak" not in real:
        return None
    parts = real.split(os.sep)
    if "app" in parts:
        index = parts.index("app")
        if index + 1 < len(parts):
            return parts[index + 1] or None
    return None


def uninstall_argv_for_desktop(path: str) -> tuple[str, list[str]] | None:
    """What uninstalls the app owning this .desktop file.

    Returns (identifier, argv) for apt or Flatpak, or None when the app does
    not belong to a package manager.
    """
    package = package_for_desktop(path)
    if package:
        return package, ["pkexec", "apt-get", "remove", "-y", package]
    flatpak = flatpak_app_for_desktop(path)
    if flatpak:
        return flatpak, ["pkexec", "flatpak", "uninstall", "-y", "--system", flatpak]
    return None


class CommandDialog(Gtk.Dialog):
    """Run a command and stream its output (pkexec asks for the password)."""

    def __init__(self, parent, title: str, argv: list[str], on_done=None):
        super().__init__(title=title, transient_for=parent, modal=True)
        self.argv = argv
        self.on_done = on_done
        self.proc: subprocess.Popen | None = None
        self.pulse_id = 0
        self.set_default_size(660, 430)
        self.add_button("Close", Gtk.ResponseType.CLOSE)
        self.close_btn = self.get_widget_for_response(Gtk.ResponseType.CLOSE)
        self.close_btn.set_sensitive(False)
        self.connect("response", lambda *_: self.destroy())

        box = self.get_content_area()
        box.set_spacing(8)
        self.view = Gtk.TextView(editable=False, cursor_visible=False)
        self.view.set_monospace(True)
        self.view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.buf = self.view.get_buffer()
        sw = Gtk.ScrolledWindow()
        sw.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        sw.add(self.view)
        box.pack_start(sw, True, True, 0)
        self.bar = Gtk.ProgressBar()
        box.pack_start(self.bar, False, False, 0)
        self.status = Gtk.Label(xalign=0)
        box.pack_start(self.status, False, False, 0)
        self.show_all()
        GLib.idle_add(self._start)

    def append(self, text: str) -> None:
        end = self.buf.get_end_iter()
        self.buf.insert(end, text + "\n")
        mark = self.buf.create_mark(None, self.buf.get_end_iter(), False)
        self.view.scroll_mark_onscreen(mark)

    def _start(self) -> bool:
        self.append("$ " + " ".join(self.argv))
        try:
            self.proc = subprocess.Popen(
                self.argv,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
        except OSError as exc:
            self.append(f"error: {exc}")
            self._finish(1)
            return False
        GLib.io_add_watch(self.proc.stdout, GLib.IO_IN | GLib.IO_HUP, self._read)
        GLib.child_watch_add(self.proc.pid, self._exited)
        self.pulse_id = GLib.timeout_add(120, self._pulse)
        return False

    def _read(self, source, _condition) -> bool:
        try:
            line = source.readline()
        except (OSError, ValueError):
            return False
        if line:
            self.append(line.rstrip("\n"))
            return True
        return False

    def _pulse(self) -> bool:
        self.bar.pulse()
        return True

    def _exited(self, _pid, status) -> None:
        code = os.waitstatus_to_exitcode(status) if hasattr(os, "waitstatus_to_exitcode") else status
        self._finish(code)

    def _finish(self, code: int) -> None:
        if self.pulse_id:
            GLib.source_remove(self.pulse_id)
            self.pulse_id = 0
        self.append(f"\n[exit {code}]")
        self.bar.set_fraction(1.0 if code == 0 else 0.0)
        self.status.set_text("Finished." if code == 0 else f"Failed (exit {code}).")
        self.close_btn.set_sensitive(True)
        if self.on_done:
            self.on_done(code)


class AppManagerWindow(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="OU App Manager")
        self.set_default_size(980, 700)
        self.set_icon_name("system-software-install")
        hb = Gtk.HeaderBar()
        hb.set_show_close_button(True)
        hb.set_title("OU App Manager")
        hb.set_subtitle("Install .deb packages, remove apps")
        self.set_titlebar(hb)
        install = Gtk.Button(label="Install .deb…")
        install.get_style_context().add_class("suggested-action")
        install.connect("clicked", lambda *_: self.choose_deb())
        hb.pack_start(install)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        root.set_border_width(14)
        self.add(root)

        top = Gtk.Box(spacing=8)
        self.search = Gtk.SearchEntry()
        self.search.set_placeholder_text("Search applications…")
        self.search.connect("search-changed", lambda *_: self.flow.invalidate_filter())
        top.pack_start(self.search, True, True, 0)
        refresh = Gtk.Button.new_from_icon_name("view-refresh-symbolic", Gtk.IconSize.BUTTON)
        refresh.set_tooltip_text("Refresh")
        refresh.connect("clicked", lambda *_: self.load_apps())
        top.pack_start(refresh, False, False, 0)
        root.pack_start(top, False, False, 0)

        self.status = Gtk.Label(xalign=0)
        self.status.get_style_context().add_class("dim-label")
        root.pack_start(self.status, False, False, 0)

        sw = Gtk.ScrolledWindow()
        sw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.flow = Gtk.FlowBox()
        self.flow.set_selection_mode(Gtk.SelectionMode.NONE)
        self.flow.set_homogeneous(True)
        self.flow.set_min_children_per_line(3)
        self.flow.set_max_children_per_line(7)
        self.flow.set_row_spacing(6)
        self.flow.set_column_spacing(6)
        self.flow.set_filter_func(self._filter)
        sw.add(self.flow)
        root.pack_start(sw, True, True, 0)

        # drop a .deb anywhere on the window
        self.drag_dest_set(Gtk.DestDefaults.ALL, [], Gdk.DragAction.COPY)
        self.drag_dest_add_uri_targets()
        self.connect("drag-data-received", self._dropped)

        self.load_apps()
        self.show_all()

    # -- app list ---------------------------------------------------------------------------
    def load_apps(self) -> None:
        for child in self.flow.get_children():
            child.destroy()
        seen = set()
        for info in Gio.AppInfo.get_all():
            if not isinstance(info, Gio.DesktopAppInfo) or not info.should_show():
                continue
            app_id = info.get_id() or ""
            if app_id in seen:
                continue
            seen.add(app_id)
            button = Gtk.Button()
            button.get_style_context().add_class("app")
            button.set_relief(Gtk.ReliefStyle.NONE)
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            image = Gtk.Image.new_from_gicon(info.get_icon(), Gtk.IconSize.DIALOG)
            image.set_pixel_size(48)
            box.pack_start(image, False, False, 0)
            label = Gtk.Label(label=info.get_display_name() or app_id)
            label.set_line_wrap(True)
            label.set_max_width_chars(14)
            label.set_lines(2)
            label.set_ellipsize(Pango.EllipsizeMode.END)
            label.set_justify(Gtk.Justification.CENTER)
            box.pack_start(label, False, False, 0)
            button.add(box)
            button.set_tooltip_text(info.get_description() or info.get_display_name() or "")
            button.connect("clicked", lambda _b, i=info: self._show_menu(i, None))
            button.connect("button-press-event", self._app_press, info)
            child = Gtk.FlowBoxChild()
            child.app_id = app_id
            child.add(button)
            self.flow.add(child)
        self.flow.show_all()
        self.flow.invalidate_filter()
        self.status.set_text(f"{len(seen)} applications installed")

    def _filter(self, child) -> bool:
        query = self.search.get_text().lower()
        if not query:
            return True
        child_text = getattr(child, "app_id", "").lower()
        return query in child_text

    def _app_press(self, _widget, event, info):
        if event.button == 3:
            self._show_menu(info, event)
            return True
        return False

    def _show_menu(self, info: Gio.DesktopAppInfo, event) -> None:
        menu = Gtk.Menu()
        name = info.get_display_name() or info.get_id()
        filename = info.get_filename() or ""
        package = package_for_desktop(filename)
        flatpak = flatpak_app_for_desktop(filename)

        if package:
            details_text = f"Package: {package}"
        elif flatpak:
            details_text = f"Flatpak: {flatpak}"
        else:
            details_text = "No package owner"
        details = Gtk.MenuItem(label=details_text)
        details.set_sensitive(False)
        menu.append(details)
        menu.append(Gtk.SeparatorMenuItem())
        if package:
            uninstall = Gtk.MenuItem(label=f"Uninstall {name}…")
            uninstall.connect("activate", lambda *_: self.confirm_uninstall(package, name))
            menu.append(uninstall)
        elif flatpak:
            uninstall = Gtk.MenuItem(label=f"Uninstall {name}…")
            uninstall.connect("activate", lambda *_: self.confirm_uninstall_flatpak(flatpak, name))
            menu.append(uninstall)
        menu.show_all()
        if event is not None:
            menu.popup_at_pointer(event)
        else:
            menu.popup_at_widget(self, Gdk.Gravity.CENTER, Gdk.Gravity.CENTER, None)

    # -- privileged actions ------------------------------------------------------------------
    def _run(self, title: str, argv: list[str]) -> CommandDialog:
        dialog = CommandDialog(self, title, argv, on_done=lambda _code: GLib.timeout_add(400, self.load_apps))
        return dialog

    def confirm_uninstall(self, package: str, name: str) -> None:
        dialog = Gtk.MessageDialog(
            transient_for=self,
            modal=True,
            message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.OK_CANCEL,
            text=f"Uninstall {name}?",
        )
        dialog.format_secondary_text(
            f"The package “{package}” will be removed with apt. Your personal files are kept."
        )
        response = dialog.run()
        dialog.destroy()
        if response == Gtk.ResponseType.OK:
            self._run(f"Uninstalling {name}", ["pkexec", "apt-get", "remove", "-y", package])

    def confirm_uninstall_flatpak(self, app_id: str, name: str) -> None:
        dialog = Gtk.MessageDialog(
            transient_for=self,
            modal=True,
            message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.OK_CANCEL,
            text=f"Uninstall {name}?",
        )
        dialog.format_secondary_text(
            f"The Flatpak application “{app_id}” will be removed. Your personal files are kept."
        )
        response = dialog.run()
        dialog.destroy()
        if response == Gtk.ResponseType.OK:
            self._run(
                f"Uninstalling {name}",
                ["pkexec", "flatpak", "uninstall", "-y", "--system", app_id],
            )

    def choose_deb(self) -> None:
        chooser = Gtk.FileChooserDialog(
            title="Install a .deb package",
            transient_for=self,
            action=Gtk.FileChooserAction.OPEN,
        )
        chooser.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Open", Gtk.ResponseType.OK)
        filt = Gtk.FileFilter()
        filt.set_name("Debian packages (*.deb)")
        filt.add_pattern("*.deb")
        chooser.add_filter(filt)
        if chooser.run() == Gtk.ResponseType.OK:
            path = chooser.get_filename()
            chooser.destroy()
            if path:
                self.install_deb(path)
        else:
            chooser.destroy()

    def install_deb(self, path: str) -> None:
        path = os.path.abspath(path)
        if not path.lower().endswith(".deb") or not os.path.isfile(path):
            return
        out = subprocess.run(["dpkg-deb", "-f", path, "Package", "Version", "Installed-Size"],
                             capture_output=True, text=True)
        fields = dict(
            line.split(":", 1) for line in out.stdout.splitlines() if ":" in line
        )
        package = fields.get("Package", "?").strip()
        version = fields.get("Version", "?").strip()
        size_kb = int(fields.get("Installed-Size", "0").strip() or 0)
        size = human_size(size_kb * 1024) if size_kb else "unknown size"
        dialog = Gtk.MessageDialog(
            transient_for=self,
            modal=True,
            message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.OK_CANCEL,
            text=f"Install {package}?",
        )
        dialog.format_secondary_text(
            f"Version {version} · installed size {size}\n{path}\n\nDependencies are installed with apt."
        )
        response = dialog.run()
        dialog.destroy()
        if response == Gtk.ResponseType.OK:
            self._run(f"Installing {package}", ["pkexec", "apt-get", "install", "-y", path])

    def _dropped(self, _w, _ctx, _x, _y, data, _info, _time) -> None:
        for uri in data.get_uris():
            path = GLib.filename_from_uri(uri)[0]
            if path and path.lower().endswith(".deb"):
                self.install_deb(path)
                return


class AppManagerApp(Gtk.Application):
    def __init__(self):
        super().__init__(
            application_id=APP_ID,
            flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE,
        )
        self.win: AppManagerWindow | None = None

    def do_activate(self):
        if self.win is None:
            self.win = AppManagerWindow(self)
        self.win.present()

    def do_command_line(self, command_line):
        # A second double-click reuses the running instance.
        self.do_activate()
        args = command_line.get_arguments()[1:]
        for arg in args:
            if arg.lower().endswith(".deb") and os.path.isfile(arg) and self.win:
                self.win.install_deb(arg)
        return 0


def main(argv=None) -> int:
    argv = list(argv if argv is not None else sys.argv)
    return AppManagerApp().run(argv)
