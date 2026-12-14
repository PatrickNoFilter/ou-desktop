"""Power management for OU Desktop.

Applies the monitor blanking timeout with ``xset`` and watches the X idle
counter (``xprintidle``) to lock the screen, suspend or shut the machine down.
Settings live in ``~/.config/ou-desktop/config.json`` under ``power.*``:

    power.monitor_off_min   minutes until the monitor sleeps (0 = never)
    power.lock_min          minutes until the screen locks (0 = never)
    power.idle_min          minutes until the idle action (0 = never)
    power.idle_action       nothing | lock | suspend | shutdown

The settings app writes the values; the watcher re-reads the file, so changes
apply without restarting the session.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time

from . import util

POWER_SUPPLY = "/sys/class/power_supply"
LOGIND_CONF = "/etc/systemd/logind.conf.d/99-ou-power.conf"

CONFIG_PATH = os.path.join(
    os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")),
    "ou-desktop",
    "config.json",
)


def _read_config() -> dict:
    try:
        with open(CONFIG_PATH, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _get(data: dict, dotted: str, default=None):
    node = data
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return default
        node = node[part]
    return node


def _supply_names() -> list[str]:
    try:
        return sorted(os.listdir(POWER_SUPPLY))
    except OSError:
        return []


def _supply_value(name: str, key: str) -> str:
    try:
        with open(os.path.join(POWER_SUPPLY, name, key), encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return ""


def batteries() -> list[str]:
    return [n for n in _supply_names() if _supply_value(n, "type") == "Battery"]


def has_battery() -> bool:
    return bool(batteries())


def on_ac() -> bool:
    """True on AC (or on a machine without any AC adapter information)."""
    mains = [n for n in _supply_names() if _supply_value(n, "type") == "Mains"]
    if not mains:
        return True
    return any(_supply_value(n, "online") == "1" for n in mains)


def battery_percent() -> int | None:
    levels = []
    for name in batteries():
        try:
            levels.append(int(_supply_value(name, "capacity")))
        except ValueError:
            pass
    return min(levels) if levels else None


def has_lid() -> bool:
    import glob
    if glob.glob("/proc/acpi/button/lid/*/state"):
        return True
    for name in glob.glob("/sys/class/input/*/name"):
        try:
            with open(name, encoding="utf-8", errors="replace") as fh:
                if "lid" in fh.read().lower():
                    return True
        except OSError:
            pass
    return False


def has_power_button() -> bool:
    import glob
    return bool(glob.glob("/proc/acpi/button/power/*") or glob.glob("/sys/class/input/*/name"))


def can_hibernate() -> bool:
    """True when the kernel can hibernate and swap is large enough."""
    try:
        with open("/sys/power/state", encoding="utf-8") as fh:
            if "disk" not in fh.read():
                return False
        mem_kb = 0
        with open("/proc/meminfo", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("MemTotal:"):
                    mem_kb = int(line.split()[1])
                    break
        swap_kb = 0
        with open("/proc/swaps", encoding="utf-8") as fh:
            for line in fh.read().splitlines()[1:]:
                parts = line.split()
                if len(parts) >= 4:
                    swap_kb += int(parts[3])
        return mem_kb > 0 and swap_kb >= mem_kb * 0.8
    except (OSError, ValueError):
        return False


def has_idle_inhibitor() -> bool:
    """True when an application holds an "idle" inhibitor."""
    try:
        out = subprocess.run(
            ["systemd-inhibit", "--list", "--no-pager"],
            capture_output=True, text=True, timeout=5,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    lines = out.splitlines()
    if len(lines) < 2:
        return False
    try:
        start = lines[0].index("WHAT")
    except ValueError:
        return False
    for line in lines[1:]:
        if len(line) <= start:
            continue
        what = line[start:].split("  ")[0].strip()
        if "idle" in what.split(","):
            return True
    return False


# -- brightness: the same backend the Quick Panel slider uses ---------------
def brightness() -> dict:
    from .backends import power as backend
    return backend.brightness()


def set_brightness(pct: int) -> None:
    from .backends import power as backend
    backend.set_brightness(pct)


# -- CPU power profile (power-profiles-daemon) ------------------------------
def has_ppd() -> bool:
    return util.have("powerprofilesctl")


def ppd_profiles() -> list[str]:
    try:
        out = subprocess.check_output(["powerprofilesctl", "list"], text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return []
    profiles = []
    for line in out.splitlines():
        line = line.strip()
        if line.endswith(":") and not line.startswith(" "):
            profiles.append(line[:-1])
    return profiles


def ppd_current() -> str:
    try:
        return subprocess.check_output(["powerprofilesctl", "get"], text=True, timeout=5).strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def ppd_set(profile: str) -> None:
    _spawn(["powerprofilesctl", "set", profile])


# -- battery charge limit ---------------------------------------------------
def charge_limit_paths() -> list[str]:
    import glob
    return glob.glob("/sys/class/power_supply/BAT*/charge_control_end_threshold")


def charge_limit() -> int | None:
    for path in charge_limit_paths():
        try:
            with open(path, encoding="utf-8") as fh:
                return int(fh.read())
        except (OSError, ValueError):
            pass
    return None


def read_logind() -> dict:
    """Current lid/power-button actions written by ou-power."""
    values = {"lid": "", "powerkey": ""}
    try:
        with open(LOGIND_CONF, encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        return values
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("HandleLidSwitch="):
            values["lid"] = line.split("=", 1)[1]
        elif line.startswith("HandlePowerKey="):
            values["powerkey"] = line.split("=", 1)[1]
    return values


def _run(argv) -> None:
    try:
        subprocess.run(
            argv,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        pass


def _spawn(argv) -> None:
    try:
        subprocess.Popen(
            argv,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError:
        pass


def apply_display() -> None:
    """Apply the monitor blanking timeout to the current X session."""
    data = _read_config()
    try:
        minutes = float(_get(data, "power.monitor_off_min", 10) or 0)
        if has_battery() and not on_ac():
            on_batt = float(_get(data, "power.monitor_off_min_battery", 0) or 0)
            if on_batt > 0:
                minutes = on_batt
    except (TypeError, ValueError):
        minutes = 10
    seconds = int(minutes * 60)
    if seconds > 0:
        _run(["xset", "+dpms"])
        _run(["xset", "s", str(seconds), str(seconds)])
        _run(["xset", "dpms", "0", "0", str(seconds)])
    else:
        _run(["xset", "s", "off"])
        _run(["xset", "-dpms"])


def idle_seconds() -> float:
    if not util.have("xprintidle"):
        return 0.0
    try:
        out = subprocess.check_output(["xprintidle"], text=True, timeout=3).strip()
        return int(out) / 1000.0
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0.0


def lock_screen() -> None:
    if util.is_live() or util.skip_login_on_blank():
        return  # never lock the live session (or when the user opted out)
    for argv in (
        ["light-locker-command", "-l"],
        ["xflock4"],
        ["loginctl", "lock-sessions"],
    ):
        if util.have(argv[0]):
            _spawn(argv)
            if _get(_read_config(), "power.blank_on_lock", True):
                _run(["xset", "dpms", "force", "off"])
            return


class IdleWatcher(threading.Thread):
    """Poll the X idle counter and run the configured actions."""

    def __init__(self) -> None:
        super().__init__(daemon=True, name="ou-idle-watcher")
        self._stop = threading.Event()
        self._last_lock = 0.0
        self._last_warn = 0.0
        self._last_ac: bool | None = None
        self._dimmed = False
        self._saved_brightness: int | None = None

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        while not self._stop.wait(10):
            data = _read_config()
            idle = idle_seconds()

            def minutes(key: str) -> float:
                try:
                    return float(_get(data, key, 0) or 0)
                except (TypeError, ValueError):
                    return 0.0

            # dim the screen shortly before it blanks
            if bool(_get(data, "power.dim_before_off", False)):
                off_min = minutes("power.monitor_off_min")
                if has_battery() and not ac:
                    bm = minutes("power.monitor_off_min_battery")
                    if bm > 0:
                        off_min = bm
                if off_min > 0:
                    dim_at = max(0.0, off_min * 60 - 45)
                    if idle >= dim_at and not self._dimmed:
                        current = brightness()
                        if current.get("available"):
                            self._saved_brightness = int(current.get("percent", 100))
                            self._dimmed = True
                            try:
                                set_brightness(int(_get(data, "power.dim_level", 20) or 20))
                            except (TypeError, ValueError):
                                set_brightness(20)
                    elif idle < 5 and self._dimmed:
                        if self._saved_brightness is not None:
                            set_brightness(self._saved_brightness)
                        self._dimmed = False
                        self._saved_brightness = None

            inhibited = has_idle_inhibitor()
            lock_min = minutes("power.lock_min")
            idle_min = minutes("power.idle_min")
            action = str(_get(data, "power.idle_action", "nothing") or "nothing")

            ac = on_ac()
            if self._last_ac is not None and ac != self._last_ac:
                apply_display()
            self._last_ac = ac

            if has_battery() and not ac:
                battery_min = minutes("power.idle_min_battery")
                if battery_min > 0:
                    idle_min = battery_min
                battery_action = str(_get(data, "power.idle_action_battery", "") or "")
                if battery_action and battery_action != "nothing":
                    action = battery_action
            elif not has_battery() or ac:
                pass

            # battery rules: warn, then the critical action
            if has_battery() and not ac:
                level = battery_percent()
                try:
                    warn = int(_get(data, "power.battery_warn", 15) or 0)
                    critical = int(_get(data, "power.battery_critical", 5) or 0)
                except (TypeError, ValueError):
                    warn, critical = 15, 5
                critical_action = str(_get(data, "power.battery_action", "suspend") or "suspend")
                if level is not None:
                    if critical and level <= critical and critical_action != "nothing":
                        if critical_action == "shutdown":
                            _spawn(["systemctl", "poweroff"])
                        elif critical_action == "hibernate":
                            _spawn(["systemctl", "hibernate"])
                        elif critical_action == "suspend":
                            _spawn(["systemctl", "suspend"])
                        self._stop.set()
                    elif warn and level <= warn and time.time() - self._last_warn > 600:
                        self._last_warn = time.time()
                        if util.have("notify-send"):
                            _spawn(["notify-send", "-u", "critical", "-i", "battery-low",
                                    "Battery low", f"{level}% remaining - connect the charger"])

            if not inhibited and lock_min > 0 and idle >= lock_min * 60 and time.time() - self._last_lock > 60:
                self._last_lock = time.time()
                lock_screen()

            if not inhibited and idle_min > 0 and idle >= idle_min * 60:
                if action == "lock":
                    lock_screen()
                elif action == "suspend":
                    _spawn(["systemctl", "suspend"])
                elif action == "hibernate":
                    _spawn(["systemctl", "hibernate"])
                elif action == "shutdown":
                    _spawn(["systemctl", "poweroff"])
                if action != "nothing":
                    self._stop.set()


_watcher: IdleWatcher | None = None


def start() -> None:
    """Apply display settings and start the idle watcher once per session."""
    apply_display()
    global _watcher
    if _watcher is None or not _watcher.is_alive():
        _watcher = IdleWatcher()
        _watcher.start()
