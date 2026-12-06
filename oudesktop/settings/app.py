"""ou-settings: the customisation app for OU Desktop."""

from __future__ import annotations

import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gio, GLib, Gtk  # noqa: E402

from .. import SETTINGS_APP_ID, __version__  # noqa: E402
from ..config import Config  # noqa: E402
from .pages import PAGE_ORDER, build_pages  # noqa: E402


class SettingsWindow(Gtk.ApplicationWindow):
    def __init__(self, app, cfg):
        super().__init__(application=app, title="OU Settings")
        self.set_default_size(960, 680)
        self.set_icon_name("preferences-system")
        hb = Gtk.HeaderBar()
        hb.set_show_close_button(True)
        hb.set_title("OU Settings")
        hb.set_subtitle(f"OU Desktop {__version__}")
        self.set_titlebar(hb)
        root = Gtk.Box()
        self.add(root)
        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.sidebar = Gtk.ListBox()
        self.sidebar.set_size_request(230, -1)
        self.sidebar.get_style_context().add_class("sidebar")
        sw = Gtk.ScrolledWindow()
        sw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sw.add(self.sidebar)
        root.pack_start(sw, False, False, 0)
        root.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 0)
        root.pack_start(self.stack, True, True, 0)
        pages = build_pages(cfg)
        self.ids = []
        for pid, title, icon in PAGE_ORDER:
            row = Gtk.ListBoxRow()
            box = Gtk.Box(spacing=10)
            box.set_border_width(10)
            box.pack_start(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.LARGE_TOOLBAR), False, False, 0)
            box.pack_start(Gtk.Label(label=title, xalign=0), True, True, 0)
            row.add(box)
            self.sidebar.add(row)
            self.stack.add_named(pages[pid], pid)
            self.ids.append(pid)
        self.sidebar.connect("row-selected", lambda _l, r: r and self.stack.set_visible_child_name(self.ids[r.get_index()]))
        self.show_all()
        self.show_page("appearance")

    def show_page(self, pid: str):
        if pid in self.ids:
            self.sidebar.select_row(self.sidebar.get_row_at_index(self.ids.index(pid)))


class SettingsApp(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=SETTINGS_APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.win = None
        self.cfg = None

    def do_command_line(self, cl):
        args = cl.get_arguments()[1:]
        if self.cfg is None:
            self.cfg = Config()
        if self.win is None:
            self.win = SettingsWindow(self, self.cfg)
        if args:
            self.win.show_page(args[0])
        self.win.present()
        return 0


def main(argv=None) -> int:
    return SettingsApp().run(argv if argv is not None else sys.argv)
