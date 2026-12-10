"""Battery, session actions, brightness and airplane mode."""

from __future__ import annotations

import glob
import os

from .. import util
from . import demo


def battery() -> dict:
    if util.DEMO:
        return dict(present=True, percent=76, charging=False, status="Discharging", ac=False)
    info = dict(present=False, percent=0, charging=False, status="", ac=False)
    for bat in sorted(glob.glob("/sys/class/power_supply/BAT*")):
        try:
            info["percent"] = int(open(os.path.join(bat, "capacity")).read().strip())
            info["status"] = open(os.path.join(bat, "status")).read().strip()
            info["present"] = True
            info["charging"] = info["status"] in ("Charging", "Full")
            break
        except (OSError, ValueError):
            continue
    for ac in glob.glob("/sys/class/power_supply/A*"):
        try:
            info["ac"] = open(os.path.join(ac, "online")).read().strip() == "1"
        except OSError:
            pass
    return info


# -- brightness ------------------------------------------------------------
_soft = {"value": 100, "output": None}


def _backlight():
    for d in glob.glob("/sys/class/backlight/*"):
        try:
            mx = int(open(os.path.join(d, "max_brightness")).read())
            cur = int(open(os.path.join(d, "brightness")).read())
            return d, cur, mx
        except (OSError, ValueError):
            continue
    return None


def _xrandr_output() -> str | None:
    if _soft["output"] is None:
        for line in util.out(["xrandr", "--query"]).splitlines():
            if " connected" in line:
                _soft["output"] = line.split()[0]
                break
        else:
            _soft["output"] = ""
    return _soft["output"] or None


def brightness() -> dict:
    """{available, percent, hardware}.  Falls back to software dimming through xrandr."""
    if util.DEMO:
        return dict(available=True, percent=demo.STATE["brightness"], hardware=True)
    bl = _backlight()
    if bl:
        _d, cur, mx = bl
        return dict(available=True, percent=round(100 * cur / max(mx, 1)), hardware=True)
    if util.have("xrandr") and _xrandr_output():
        return dict(available=True, percent=_soft["value"], hardware=False)
    return dict(available=False, percent=100, hardware=False)


def set_brightness(pct: int) -> None:
    pct = max(5, min(100, int(pct)))
    if util.DEMO:
        demo.STATE["brightness"] = pct
        return
    bl = _backlight()
    if bl:
        if util.have("brightnessctl"):
            util.run(["brightnessctl", "-q", "set", f"{pct}%"])
            return
        d, _cur, mx = bl
        try:
            with open(os.path.join(d, "brightness"), "w") as fh:
                fh.write(str(round(mx * pct / 100)))
            return
        except OSError:
            pass
    out = _xrandr_output()
    if out:
        _soft["value"] = pct
        util.run(["xrandr", "--output", out, "--brightness", f"{max(pct, 20) / 100:.2f}"])


# -- airplane mode ---------------------------------------------------------
def airplane() -> bool:
    if util.DEMO:
        return demo.STATE["airplane"]
    if not util.have("rfkill"):
        return False
    text = util.out(["rfkill", "list"])
    if not text:
        return False
    blocks = [l.split(":")[1].strip() for l in text.splitlines() if l.strip().startswith("Soft blocked")]
    return bool(blocks) and all(b == "yes" for b in blocks)


def set_airplane(on: bool) -> None:
    if util.DEMO:
        demo.STATE["airplane"] = on
        if on:
            demo.STATE["wifi_on"] = False
            demo.STATE["bt_on"] = False
        return
    if util.have("rfkill"):
        util.run(["rfkill", "block" if on else "unblock", "all"])
    elif util.have("nmcli"):
        util.run(["nmcli", "radio", "all", "off" if on else "on"])


# -- session actions -------------------------------------------------------
def lock() -> None:
    if util.is_live() or util.skip_login_on_blank():
        return  # the live session must never ask for a password
    for cmd in (["xflock4"], ["light-locker-command", "-l"], ["xdg-screensaver", "lock"],
                ["loginctl", "lock-session"], ["dm-tool", "lock"]):
        if util.have(cmd[0]) and util.run(cmd, timeout=5).returncode == 0:
            return
    util.log("no screen locker found (install light-locker or xfce4-screensaver)")


def suspend() -> None:
    lock()
    util.run(["systemctl", "suspend"], timeout=10)


def reboot() -> None:
    util.run(["systemctl", "reboot"], timeout=10)


def poweroff() -> None:
    util.run(["systemctl", "poweroff"], timeout=10)
