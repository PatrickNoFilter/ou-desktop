"""Persistent configuration shared by the shell and ou-settings.

One JSON file, ~/.config/ou-desktop/config.json.  Both programs watch it, so a
change made in OU Settings is applied by the running shell immediately.
"""

from __future__ import annotations

import copy
import json
import os

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gio, GLib, GObject  # noqa: E402

CONFIG_DIR = os.path.join(GLib.get_user_config_dir(), "ou-desktop")
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")

TILE_IDS = ["wifi", "lan", "bluetooth", "sound", "ssh", "tailscale", "night", "dnd", "airplane", "screenshot", "lock"]
DEFAULT_TILES = ["wifi", "lan", "bluetooth", "sound", "ssh", "tailscale", "night", "dnd", "login", "airplane", "screenshot", "sudo"]

DEFAULTS = {
    "appearance": {
        "mode": "day",                 # day | night | schedule
        "theme_day": "OU-Utopia",
        "theme_night": "Canopy-City-Blue",
        "night_start": "19:00",
        "night_end": "06:00",
        "icon_theme": "",              # "" = use the icon theme that ships with the active theme
        "accent": "",                  # "" = theme accent
        "radius": 16,
        "font": "",
        "animations": True,
    },
    "wallpaper": {
        "path": "",                    # "" = wallpaper of the active theme
        "style": "zoom",               # zoom | fit | stretch | center | tile
        "follow_theme": True,
    },
    "panel": {
        "enabled": True,
        "position": "top",             # top | bottom
        "height": 34,
        "opacity": 0.92,
        "show_workspaces": True,
        "show_tasklist": True,
        "show_tray": True,
        "show_status": True,
        "show_battery": True,
        "clock_format": "%a %d %b  %H:%M",
        "menu_label": "Applications",
        "menu_icon": True,
    },
    "dock": {
        "enabled": True,
        "position": "bottom",          # bottom | left | right
        "icon_size": 44,
        "behavior": "intellihide",    # always (reserve space) | intellihide | autohide
        "show_running": True,
        "opacity": 0.85,
        "pinned": [
            "ou-terminal.desktop", "ou-file-manager.desktop",
            "org.ouclip.OuClip.desktop", "ou-update-manager.desktop",
            "ou-settings.desktop", "firefox-esr.desktop",
        ],
    },
    "desktop": {
        "show_icons": True,
        "icon_size": 64,
        "show_home": True,
        "show_trash": True,
        "show_computer": True,
        "show_devices": True,
        "show_files": True,
    },
    "quick": {
        "tiles": list(DEFAULT_TILES),
        "opacity": 0.97,
        "show_brightness": True,
        "show_volume": True,
        "show_updates": True,
        "show_notifications": True,
    },
    "notifications": {
        "dnd": False,
        "timeout": 6,
        "popups": True,
        "position": "top-right",
        "max_history": 60,
    },
    "windows": {
        "button_layout": "O|HMC",      # xfwm4 syntax
        "apply_xfwm_theme": True,
        "compositing": True,
    },
    "security": {
        "sudo_timeout": 60,            # minutes; -1 = until reboot, 0 = always ask
        "sudo_global": True,           # share the sudo timestamp between terminals
        "skip_login_on_blank": False,  # never lock after screen off / lock screen
    },
    "tiling": {
        "gap": 8,                      # pixels between tiled windows, and around them
        "normal_columns": 2,           # columns "Automatic" uses on a normal screen
        "wide_columns": 3,             # … and on a wide one
        "wide_min_width": 2560,        # pixels from which a screen counts as wide
        "workspaces": {},              # per-workspace layout for "Automatic": {"0": "2", "1": "grid-2x2"}
    },
    "launcher": {
        "usage": {},
        "columns": 7,
    },
    "session": {
        "window_manager": "xfwm4",
        "autostart_update_manager": True,
        "first_run_done": False,
    },
}


def _merge(base: dict, over: dict) -> dict:
    """Overlay `over` on `base`, keeping only keys that exist in the defaults' shape
    for known sections but tolerating extra keys from newer versions."""
    for key, val in over.items():
        if isinstance(val, dict) and isinstance(base.get(key), dict):
            _merge(base[key], val)
        else:
            base[key] = val
    return base


class Config(GObject.Object):
    """Dict-backed settings with change notification and atomic saves."""

    __gsignals__ = {"changed": (GObject.SignalFlags.RUN_LAST, None, (str,))}

    def __init__(self, path: str = CONFIG_FILE, watch: bool = True):
        super().__init__()
        self.path = path
        self.data = copy.deepcopy(DEFAULTS)
        self._save_id = 0
        self._self_write = 0.0
        self._monitor = None
        self.load()
        if watch:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            self._monitor = Gio.File.new_for_path(self.path).monitor_file(Gio.FileMonitorFlags.NONE, None)
            self._monitor.connect("changed", self._on_file_changed)

    # -- persistence ------------------------------------------------------
    def load(self) -> None:
        data = copy.deepcopy(DEFAULTS)
        try:
            with open(self.path, encoding="utf-8") as fh:
                _merge(data, json.load(fh))
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as exc:
            print("[ou-desktop] config unreadable, using defaults:", exc)
        self.data = data

    def save(self) -> None:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self.data, fh, indent=2, sort_keys=True)
        import time
        self._self_write = time.monotonic()
        os.replace(tmp, self.path)

    def _schedule_save(self) -> None:
        if self._save_id:
            GLib.source_remove(self._save_id)
        self._save_id = GLib.timeout_add(150, self._do_save)

    def _do_save(self) -> bool:
        self._save_id = 0
        try:
            self.save()
        except OSError as exc:
            print("[ou-desktop] cannot save config:", exc)
        return False

    def _on_file_changed(self, _mon, _file, _other, event) -> None:
        import time
        if event not in (Gio.FileMonitorEvent.CHANGES_DONE_HINT, Gio.FileMonitorEvent.CREATED,
                         Gio.FileMonitorEvent.RENAMED, Gio.FileMonitorEvent.MOVED_IN):
            return
        if time.monotonic() - self._self_write < 0.5:
            return  # our own write
        old = copy.deepcopy(self.data)
        self.load()
        for section in self.data:
            if self.data[section] != old.get(section):
                self.emit("changed", section)

    # -- access -----------------------------------------------------------
    def get(self, dotted: str, default=None):
        node = self.data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def set(self, dotted: str, value) -> None:
        parts = dotted.split(".")
        node = self.data
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        if node.get(parts[-1]) == value:
            return
        node[parts[-1]] = value
        self._schedule_save()
        self.emit("changed", parts[0])

    def section(self, name: str) -> dict:
        return self.data.setdefault(name, {})
