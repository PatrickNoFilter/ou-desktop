"""Standalone AI agents panel, opened from the OU Desktop panel.

Kept outside the Quick Panel on purpose: it is a normal (undecorated) window,
so screenshot tools can capture it, and it has room for the full harness list.
"""

from __future__ import annotations

import subprocess

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk  # noqa: E402

from .. import ai as ai_tools  # noqa: E402
from . import common  # noqa: E402

WIDTH, HEIGHT = 470, 600


class AiPanel(Gtk.Window):
    def __init__(self, shell):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.shell = shell
        self.set_title("OU AI")
        common.popup_hints(self)
        self.get_style_context().add_class("ou-qs")
        common.enable_rgba(self)
        self.set_default_size(WIDTH, HEIGHT)
        self.connect(
            "key-press-event",
            lambda _w, ev: (self.hide(), True)[1] if ev.keyval == Gdk.KEY_Escape else False,
        )

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        root.set_border_width(16)
        self.add(root)

        head = Gtk.Box(spacing=8)
        title = Gtk.Label(xalign=0)
        title.set_markup("<b>AI Agents</b>")
        head.pack_start(title, True, True, 0)
        refresh = Gtk.Button.new_from_icon_name("view-refresh-symbolic", Gtk.IconSize.BUTTON)
        refresh.set_relief(Gtk.ReliefStyle.NONE)
        refresh.set_tooltip_text("Refresh")
        refresh.connect("clicked", lambda *_: self.refresh())
        head.pack_end(refresh, False, False, 0)
        close = Gtk.Button.new_from_icon_name("window-close-symbolic", Gtk.IconSize.BUTTON)
        close.set_relief(Gtk.ReliefStyle.NONE)
        close.set_tooltip_text("Close")
        close.connect("clicked", lambda *_: self.hide())
        head.pack_end(close, False, False, 0)
        root.pack_start(head, False, False, 0)

        note = Gtk.Label(xalign=0, label="Install on demand - nothing is bundled in the ISO.")
        note.get_style_context().add_class("dim")
        root.pack_start(note, False, False, 0)

        self.search = Gtk.SearchEntry()
        self.search.connect("search-changed", lambda *_: self.refresh())
        root.pack_start(self.search, False, False, 0)

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.listbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        scroller.add(self.listbox)
        root.pack_start(scroller, True, True, 0)

        self.refresh()

    def position_near(self, panel: Gtk.Window) -> None:
        gdk = panel.get_window()
        if gdk is None:
            return
        origin = gdk.get_origin() or (0, 0)
        # GTK versions differ: some return (x, y), others (success, x, y)
        ox, oy = origin[-2], origin[-1]
        screen = gdk.get_screen()
        monitor = screen.get_monitor_geometry(screen.get_primary_monitor())
        x = ox + gdk.get_width() - WIDTH - 8
        if oy < monitor.height // 2:
            y = oy + gdk.get_height() + 6
        else:
            y = oy - HEIGHT - 6
        x = max(monitor.x, min(x, monitor.x + monitor.width - WIDTH))
        y = max(monitor.y, min(y, monitor.y + monitor.height - HEIGHT))
        self.move(x, y)

    def refresh(self) -> None:
        for child in self.listbox.get_children():
            child.destroy()
        query = self.search.get_text().lower() if hasattr(self, "search") else ""
        for entry in ai_tools.harnesses():
            haystack = f"{entry['name']} {entry.get('description', '')}".lower()
            if query and query not in haystack:
                continue
            row = Gtk.Box(spacing=8)
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            title = Gtk.Label(xalign=0, label=entry["name"])
            ok = ai_tools.installed(entry)
            sub = Gtk.Label(
                xalign=0,
                label=("Installed" if ok else "Not installed")
                + (f" · {entry.get('description', '')}" if entry.get("description") else ""),
            )
            sub.get_style_context().add_class("dim")
            sub.set_ellipsize(3)
            col.pack_start(title, False, False, 0)
            col.pack_start(sub, False, False, 0)
            row.pack_start(col, True, True, 0)
            if ok:
                if entry.get("auth"):
                    auth = Gtk.Button(label="Sign in")
                    auth.connect("clicked", lambda _b, e=entry: self.run(e, "auth"))
                    row.pack_start(auth, False, False, 0)
                button = Gtk.Button(label="Open")
                button.connect("clicked", lambda _b, e=entry: self.run(e, "launch"))
            else:
                button = Gtk.Button(label="Install")
                button.connect("clicked", lambda _b, e=entry: self.run(e, "install"))
            row.pack_start(button, False, False, 0)
            self.listbox.pack_start(row, False, False, 0)
        self.listbox.show_all()

    def run(self, entry: dict, action: str) -> None:
        self.hide()
        subprocess.Popen(["ou-ai", action, entry["id"]])
