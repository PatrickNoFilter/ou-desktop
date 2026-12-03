"""Bluetooth through bluetoothctl (BlueZ)."""

from __future__ import annotations

import re

from .. import util
from . import demo


def _show() -> dict:
    proc = util.run(["bluetoothctl", "show"], timeout=4)
    info = {}
    if proc.returncode != 0 or "No default controller" in proc.stdout:
        return info
    for line in proc.stdout.splitlines():
        if ":" in line and not line.startswith("Controller"):
            k, _, v = line.strip().partition(":")
            info[k.strip()] = v.strip()
    return info


def _device_info(mac: str) -> dict:
    d = dict(mac=mac, name=mac, icon="", paired=False, connected=False, trusted=False, battery=None)
    for line in util.out(["bluetoothctl", "info", mac]).splitlines():
        k, _, v = line.strip().partition(":")
        v = v.strip()
        if k in ("Name", "Alias") and v:
            d["name"] = v if k == "Alias" or d["name"] == mac else d["name"]
        elif k == "Icon":
            d["icon"] = v
        elif k == "Paired":
            d["paired"] = v == "yes"
        elif k == "Connected":
            d["connected"] = v == "yes"
        elif k == "Trusted":
            d["trusted"] = v == "yes"
        elif k == "Battery Percentage":
            m = re.search(r"\((\d+)\)", v)
            d["battery"] = int(m.group(1)) if m else None
    return d


def snapshot() -> dict:
    if util.DEMO:
        s = demo.STATE
        return dict(available=True, powered=s["bt_on"], connected=len(s["bt_connected"]) if s["bt_on"] else 0,
                    names=[n for m, n, *_ in demo.BT if m in s["bt_connected"]] if s["bt_on"] else [])
    snap = dict(available=False, powered=False, connected=0, names=[])
    if not util.have("bluetoothctl"):
        return snap
    info = _show()
    if not info:
        return snap
    snap["available"] = True
    snap["powered"] = info.get("Powered") == "yes"
    if snap["powered"]:
        raw = util.out(["bluetoothctl", "devices", "Connected"])
        if not raw and "Connected" not in util.out(["bluetoothctl", "help"]):
            raw = ""
        for line in raw.splitlines():
            parts = line.split(None, 2)
            if len(parts) >= 3 and parts[0] == "Device":
                snap["connected"] += 1
                snap["names"].append(parts[2])
    return snap


def devices() -> list[dict]:
    if util.DEMO:
        s = demo.STATE
        return [dict(mac=m, name=n, icon=i, paired=p, connected=m in s["bt_connected"], trusted=p, battery=80 if m in s["bt_connected"] else None)
                for m, n, i, p in demo.BT]
    out = []
    for line in util.out(["bluetoothctl", "devices"]).splitlines():
        parts = line.split(None, 2)
        if len(parts) >= 2 and parts[0] == "Device":
            out.append(_device_info(parts[1]))
    out.sort(key=lambda d: (not d["connected"], not d["paired"], d["name"].lower()))
    return out


def set_power(on: bool) -> None:
    if util.DEMO:
        demo.STATE["bt_on"] = on
        if not on:
            demo.STATE["bt_connected"] = set()
        return
    if on:
        util.run(["rfkill", "unblock", "bluetooth"])
    util.run(["bluetoothctl", "power", "on" if on else "off"], timeout=8)


def connect(mac: str) -> bool:
    if util.DEMO:
        demo.STATE["bt_connected"].add(mac)
        return True
    return util.run(["bluetoothctl", "connect", mac], timeout=25).returncode == 0


def disconnect(mac: str) -> bool:
    if util.DEMO:
        demo.STATE["bt_connected"].discard(mac)
        return True
    return util.run(["bluetoothctl", "disconnect", mac], timeout=12).returncode == 0


def pair_and_connect(mac: str) -> bool:
    if util.DEMO:
        return connect(mac)
    ok = util.run(["bluetoothctl", "pair", mac], timeout=40).returncode == 0
    if ok:
        util.run(["bluetoothctl", "trust", mac], timeout=6)
        return connect(mac)
    return False


def scan(seconds: int = 10) -> None:
    """Discover for a few seconds; found devices then show up in devices()."""
    if util.DEMO:
        import time
        time.sleep(1.2)
        return
    util.run(["bluetoothctl", "--timeout", str(seconds), "scan", "on"], timeout=seconds + 5)


def remove(mac: str) -> None:
    util.run(["bluetoothctl", "remove", mac], timeout=8)
