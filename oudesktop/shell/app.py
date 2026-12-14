"""ou-shell: the process that hosts panel, dock, desktop, launcher, Quick Panel,
notification daemon and system tray."""

from __future__ import annotations

import os
import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gio, GLib, Gtk  # noqa: E402

from .. import SHELL_APP_ID, __version__, util  # noqa: E402
from ..config import Config  # noqa: E402
from ..notifyd import NotificationCenter  # noqa: E402
from ..services import Services  # noqa: E402
from ..sni import StatusNotifier  # noqa: E402
from ..theme import Appearance  # noqa: E402

TOGGLES = {"launcher", "quick", "calendar", "wifi", "bluetooth", "sound", "notifications", "dnd", "ai"}

SHORTCUTS = {
    "<Super>space": "ou-shell --toggle launcher",
    "<Alt>F1": "ou-shell --toggle launcher",
    "<Super>a": "ou-shell --toggle quick",
    "<Super>n": "ou-shell --toggle notifications",
    "<Super>c": "ou-shell --toggle calendar",
    "<Super>comma": "ou-settings",
    "<Super>l": "ou-shell --toggle lock",
    "<Super>d": "ou-shell --toggle dnd",
    "<Alt><Super>1": "ou-tile auto",
    "<Alt><Super>2": "ou-tile 2",
    "<Alt><Super>3": "ou-tile 3",
    "<Alt><Super>4": "ou-tile 4",
    "<Alt><Super>0": "ou-tile restore",
    "Print": "ou-shell --screenshot gui",
    "<Shift>Print": "ou-shell --screenshot region",
    "<Alt>Print": "ou-shell --screenshot window",
}


def shell_running() -> bool:
    """True when a shell instance owns SHELL_APP_ID on the session bus."""
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        res = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                            "NameHasOwner", GLib.Variant("(s)", (SHELL_APP_ID,)), None,
                            Gio.DBusCallFlags.NONE, 1000, None)
        return bool(res.unpack()[0])
    except GLib.Error:
        return False


class ShellApp(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=SHELL_APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.cfg = self.appearance = self.services = self.notifier = self.tray = None
        self.panel = self.dock = self.desktop = self.quick = self.launcher = self.toasts = None
        self._started = False
        self.exit_code = 0

    # -- lifecycle -------------------------------------------------------------------------
    def do_startup(self):
        Gtk.Application.do_startup(self)
        self.hold()
        util.log(f"OU Shell {__version__} starting" + (" (demo mode)" if util.DEMO else ""))
        self.cfg = Config()
        self.appearance = Appearance(self.cfg)
        self.services = Services()
        self.notifier = NotificationCenter(self.cfg)
        self.tray = StatusNotifier()
        self.notifier.own_name()
        self.tray.start()
        from .dock import Dock
        from .desktop import Desktop
        from .launcher import Launcher
        from .panel import Panel
        from .quickpanel import QuickPanel
        from .toasts import ToastManager
        self.desktop = Desktop(self)
        self.panel = Panel(self)
        self.quick = QuickPanel(self)
        self.launcher = Launcher(self)
        self.toasts = ToastManager(self)
        self.dock = Dock(self)
        self.services.start()
        self.cfg.connect("changed", lambda _c, s: s == "windows" and self.apply_windows())
        GLib.timeout_add_seconds(2, self._late_init)
        self._started = True

    def _late_init(self):
        if not util.DEMO and not util.NESTED:
            # runs on every start: adds missing shortcuts and rebinds ones
            # still pointing at programs that were removed from the image
            self.setup_defaults()
            if not self.cfg.get("session.first_run_done"):
                self.cfg.set("session.first_run_done", True)
        self.apply_windows()
        return False

    def do_command_line(self, cl):
        args = cl.get_arguments()[1:]
        if args and args[0] == "--toggle" and len(args) > 1 and self._started:
            self.toggle(args[1])
        elif args and args[0] == "--logout":
            self.logout()
        elif args and args[0] == "--screenshot" and self._started:
            self.take_screenshot(args[1] if len(args) > 1 else "region")
        elif args and args[0] == "--setup-defaults":
            self.setup_defaults()
        elif args and args[0] in ("--version", "-v"):
            print(f"ou-shell {__version__}")
        return 0

    # -- actions ------------------------------------------------------------------------------
    def toggle(self, what: str):
        if what == "launcher":
            self.quick.close_panel()
            self.launcher.toggle()
        elif what in ("quick", "notifications"):
            self.launcher.close_launcher()
            self.quick.toggle("main")
        elif what == "calendar":
            self.launcher.close_launcher()
            self.quick.toggle("main")
        elif what in ("wifi", "bluetooth", "sound"):
            self.quick.toggle({"bluetooth": "bt"}.get(what, what))
        elif what == "ai":
            self.launcher.close_launcher()
            self.panel.toggle_ai()
        elif what == "dnd":
            self.notifier.set_dnd(not self.notifier.dnd)
        elif what == "lock":
            from ..backends import power
            util.in_thread(power.lock)

    def toggle_launcher(self):
        self.toggle("launcher")

    def take_screenshot(self, mode="region"):
        """Capture after a short delay; runs in this long-lived process so the
        clipboard keeps the image.

        When a popup (Quick Panel, launcher) is open the screen is frozen first
        - the popup is in the picture - and only then are the popups closed, so
        the selection overlay is not blocked by their input grab."""
        def run():
            try:
                from ..screenshot import CaptureWindow, capture_screen, take
                frozen = None
                if mode in ("region", "gui") and (self.quick.get_visible() or self.launcher.get_visible()):
                    frozen = capture_screen()
                    self.launcher.close_launcher()
                    self.quick.close_panel()

                def go():
                    try:
                        if mode == "gui":
                            CaptureWindow(prefetched=frozen).show_all()
                        else:
                            take(mode, prefetched=frozen)
                    except Exception as exc:  # noqa: BLE001
                        util.log("screenshot failed:", exc)
                    return False

                if frozen is not None:
                    GLib.timeout_add(200, go)   # let the popup really disappear
                else:
                    go()
            except Exception as exc:  # noqa: BLE001
                util.log("screenshot failed:", exc)
            return False

        GLib.timeout_add(350, run)

    def toggle_quick(self, page="main"):
        self.launcher.close_launcher()
        self.quick.toggle(page)

    def logout(self):
        if os.environ.get("OU_SESSION") == "1":
            self.exit_code = 100          # tells ou-session to end the session
            self.release()
            self.quit()
        else:
            sid = os.environ.get("XDG_SESSION_ID", "")
            util.run(["loginctl", "terminate-session", sid] if sid else ["loginctl", "terminate-user", str(os.getuid())])

    def restart(self):
        """Quit so ou-session starts a fresh shell (it restarts components)."""
        self.exit_code = 0
        self.release()
        self.quit()

    # -- window manager / keyboard shortcut integration ------------------------------------------
    def apply_windows(self):
        if util.DEMO or util.NESTED or not util.have("xfconf-query"):
            return
        w = self.cfg.section("windows")
        def xf(prop, typ, val):
            util.run(["xfconf-query", "-c", "xfwm4", "-p", prop, "-n", "-t", typ, "-s", val])
        util.in_thread(lambda: (xf("/general/button_layout", "string", w.get("button_layout", "O|HMC")),
                                xf("/general/use_compositing", "bool", "true" if w.get("compositing", True) else "false")))

    def setup_defaults(self):
        """Register default keyboard shortcuts with xfsettingsd.

        Free keys get our binding; keys bound to a program that no longer exists
        (e.g. xfce4-screenshooter on an image without XFCE) are rebound too."""
        if not util.have("xfconf-query"):
            return
        def work():
            for key, cmd in SHORTCUTS.items():
                prop = f"/commands/custom/{key}"
                cur = util.run(["xfconf-query", "-c", "xfce4-keyboard-shortcuts", "-p", prop])
                if cur.returncode != 0:
                    util.run(["xfconf-query", "-c", "xfce4-keyboard-shortcuts", "-p", prop, "-n", "-t", "string", "-s", cmd])
                    continue
                words = cur.stdout.strip().split()
                if words and not util.have(words[0]):
                    util.run(["xfconf-query", "-c", "xfce4-keyboard-shortcuts", "-p", prop, "-t", "string", "-s", cmd])
        util.in_thread(work)


def main(argv=None) -> int:
    args = list(argv if argv is not None else sys.argv)
    if any(a in ("--version", "-v") for a in args[1:]):
        print(f"ou-shell {__version__}")
        return 0
    if any(a in ("-h", "--help") for a in args[1:]):
        print("ou-shell [--toggle launcher|quick|calendar|wifi|bluetooth|sound|dnd|lock] [--screenshot gui|region|full|window] [--logout] [--setup-defaults] [--version]")
        return 0
    if args[1:2] == ["--screenshot"] and not shell_running():
        # no shell running: capture standalone instead of starting the whole desktop
        from ..screenshot import main as screenshot_main
        return screenshot_main(args[2:])
    app = ShellApp()
    app.run(args)
    return app.exit_code
