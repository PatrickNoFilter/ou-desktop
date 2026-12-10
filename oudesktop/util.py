"""Small helpers shared by the shell and the settings app."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import traceback

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib  # noqa: E402

PKG_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(PKG_DIR)


def _data_dir() -> str:
    """Where bundled data lives: next to the package (checkout) or in /usr/share."""
    for cand in (os.path.join(ROOT_DIR, "data"),
                 os.path.join(ROOT_DIR, "..", "..", "share", "ou-desktop", "data"),
                 "/usr/local/share/ou-desktop/data",
                 "/usr/share/ou-desktop/data"):
        if os.path.isdir(cand):
            return cand
    return os.path.join(ROOT_DIR, "data")


DATA_DIR = _data_dir()
DEMO = os.environ.get("OU_SHELL_DEMO", "") not in ("", "0")
# Nested preview (Xephyr): never write the real user's GTK/xfconf settings or shortcuts.
NESTED = os.environ.get("OU_NESTED", "") not in ("", "0")


def log(*args) -> None:
    print("[ou-shell]", *args, file=sys.stderr, flush=True)


def skip_login_on_blank() -> bool:
    """True when the user asked not to be locked after screen off / lock."""
    import json
    path = os.path.join(
        os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")),
        "ou-desktop", "config.json")
    try:
        with open(path, encoding="utf-8") as fh:
            return bool(json.load(fh).get("security", {}).get("skip_login_on_blank", False))
    except (OSError, ValueError):
        return False


def is_live() -> bool:
    """True when running from the live ISO (never lock the screen there)."""
    return os.path.exists("/run/live/medium") or os.path.exists("/lib/live/mount")


def have(cmd: str) -> bool:
    return shutil.which(cmd) is not None


def run(argv, timeout: float = 4.0, input_text: str | None = None) -> subprocess.CompletedProcess:
    """Run a command and never raise: failures come back as returncode != 0."""
    try:
        env = dict(os.environ, LC_ALL="C", LANG="C")
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                              input=input_text, env=env)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(argv, 124, "", "timeout")
    except (OSError, ValueError) as exc:
        return subprocess.CompletedProcess(argv, 127, "", str(exc))


def out(argv, timeout: float = 4.0) -> str:
    proc = run(argv, timeout)
    return proc.stdout.strip() if proc.returncode == 0 else ""


def spawn(argv, **kw) -> bool:
    """Start a detached program."""
    try:
        subprocess.Popen(argv, start_new_session=True, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, **kw)
        return True
    except (OSError, ValueError) as exc:
        log("spawn failed:", argv, exc)
        return False


def spawn_shell(cmd: str) -> bool:
    return spawn(["/bin/sh", "-c", cmd])


def hold_menu(owner, menu):
    """Keep a popped-up menu alive until it is closed.

    Gtk.Menu.popup*() does not take ownership: a menu referenced only by a
    local variable is garbage collected as soon as the handler returns and
    never appears.  Store it on `owner`; it is released and destroyed once
    the menu is dismissed.
    """
    owner._menu = menu
    state = {"closed": False}

    def release(*_args):
        if state["closed"]:
            return
        state["closed"] = True
        if getattr(owner, "_menu", None) is menu:
            owner._menu = None
        GLib.idle_add(menu.destroy)

    menu.connect("selection-done", release)
    menu.connect("deactivate", release)


def in_thread(fn, *args, done=None):
    """Run fn(*args) in a worker thread; deliver the result to done() on the GTK loop."""
    def worker():
        try:
            res = fn(*args)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            res = None
        if done is not None:
            GLib.idle_add(lambda: (done(res), False)[1])
    threading.Thread(target=worker, daemon=True).start()


class Monitor:
    """Run a long-lived command (nmcli monitor, pactl subscribe) and call back on output.

    Bursts of lines are coalesced so a flood of events causes one refresh."""

    def __init__(self, argv, callback, settle_ms: int = 250):
        self.argv, self.callback, self.settle_ms = argv, callback, settle_ms
        self.proc = None
        self._pending = False
        self._stop = False
        if have(argv[0]):
            threading.Thread(target=self._loop, daemon=True).start()

    def _kick(self):
        if not self._pending:
            self._pending = True
            GLib.timeout_add(self.settle_ms, self._fire)
        return False

    def _fire(self):
        self._pending = False
        try:
            self.callback()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        return False

    def _loop(self):
        import time
        while not self._stop:
            try:
                self.proc = subprocess.Popen(self.argv, stdout=subprocess.PIPE,
                                             stderr=subprocess.DEVNULL, text=True,
                                             env=dict(os.environ, LC_ALL="C"))
                for _line in self.proc.stdout:
                    GLib.idle_add(self._kick)
            except OSError:
                pass
            time.sleep(5)  # restart if the daemon went away

    def stop(self):
        self._stop = True
        if self.proc:
            try:
                self.proc.terminate()
            except OSError:
                pass


def human_time(ts: float) -> str:
    import time
    delta = time.time() - ts
    if delta < 45:
        return "now"
    if delta < 3600:
        return f"{int(delta // 60) or 1} min"
    if delta < 86400:
        return time.strftime("%H:%M", time.localtime(ts))
    return time.strftime("%d %b", time.localtime(ts))


def markup_escape(text: str) -> str:
    return GLib.markup_escape_text(text or "")


def user_dir(kind: str, fallback: str) -> str:
    """Resolve an XDG user directory, validating the value GLib gives us.

    GLib returns whatever ~/.config/user-dirs.dirs says.  When the file has
    not been written (a fresh image, a minimal chroot), XDG_DESKTOP_DIR often
    points at $HOME itself -- so the "desktop" would show the whole home
    folder as icons.  Reject $HOME and anything that is not an absolute path
    and use the conventional fallback instead.
    """
    names = {"DESKTOP": "DIRECTORY_DESKTOP", "DOCUMENTS": "DIRECTORY_DOCUMENTS",
             "DOWNLOAD": "DIRECTORY_DOWNLOAD", "PICTURES": "DIRECTORY_PICTURES",
             "MUSIC": "DIRECTORY_MUSIC", "VIDEOS": "DIRECTORY_VIDEOS"}
    try:
        path = GLib.get_user_special_dir(getattr(GLib.UserDirectory, names[kind]))
    except (KeyError, AttributeError):
        path = None
    home = os.path.expanduser("~")
    if not path or not os.path.isabs(path) or os.path.realpath(path) == os.path.realpath(home):
        return os.path.expanduser(fallback)
    return path
