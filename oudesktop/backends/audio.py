"""Sound through PulseAudio / PipeWire's pulse layer (pactl)."""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from .. import util
from . import demo


def available() -> bool:
    return util.DEMO or (util.have("pactl") and util.run(["pactl", "info"], timeout=3).returncode == 0)


def _kind(sink: dict) -> str:
    props = sink.get("properties", {}) or {}
    name = (sink.get("name", "") + " " + str(props.get("device.form_factor", "")) + " " +
            str(props.get("device.bus", "")) + " " + str(sink.get("active_port", ""))).lower()
    if "bluez" in name or "bluetooth" in name:
        return "bluetooth"
    if "hdmi" in name or "displayport" in name:
        return "hdmi"
    if "headphone" in name or "headset" in name:
        return "headphones"
    if "usb" in name:
        return "usb"
    return "speaker"


def sinks() -> list[dict]:
    if util.DEMO:
        return [dict(s, is_default=(s["name"] == demo.STATE["default_sink"]), vol=demo.STATE["volume"] if s["name"] == demo.STATE["default_sink"] else s["vol"],
                     mute=demo.STATE["muted"] if s["name"] == demo.STATE["default_sink"] else s["mute"]) for s in demo.SINKS]
    raw = util.out(["pactl", "-f", "json", "list", "sinks"])
    default = util.out(["pactl", "get-default-sink"])
    try:
        data = json.loads(raw) if raw else []
    except ValueError:
        return []
    res = []
    for s in data:
        vols = [int(re.sub(r"\D", "", v.get("value_percent", "0")) or 0) for v in (s.get("volume") or {}).values()]
        res.append(dict(name=s["name"], desc=s.get("description") or s["name"], kind=_kind(s),
                        vol=max(vols) if vols else 0, mute=bool(s.get("mute")), is_default=(s["name"] == default),
                        index=s.get("index")))
    return res


def snapshot() -> dict:
    snap = dict(available=False, volume=0, muted=False, sinks=[], default="", default_desc="", kind="speaker")
    if not available():
        return snap
    snap["available"] = True
    lst = sinks()
    snap["sinks"] = lst
    cur = next((s for s in lst if s["is_default"]), lst[0] if lst else None)
    if cur:
        snap.update(volume=cur["vol"], muted=cur["mute"], default=cur["name"], default_desc=cur["desc"], kind=cur["kind"])
    return snap


def set_volume(sink: str, pct: int) -> None:
    pct = max(0, min(150, int(pct)))
    if util.DEMO:
        demo.STATE["volume"] = pct
        return
    util.run(["pactl", "set-sink-volume", sink or "@DEFAULT_SINK@", f"{pct}%"])


def set_mute(sink: str, muted: bool) -> None:
    if util.DEMO:
        demo.STATE["muted"] = muted
        return
    util.run(["pactl", "set-sink-mute", sink or "@DEFAULT_SINK@", "1" if muted else "0"])


def set_default(name: str) -> None:
    if util.DEMO:
        demo.STATE["default_sink"] = name
        return
    util.run(["pactl", "set-default-sink", name])
    for line in util.out(["pactl", "list", "short", "sink-inputs"]).splitlines():  # move playing streams along
        util.run(["pactl", "move-sink-input", line.split()[0], name])


def monitor_argv() -> list[str]:
    return ["pactl", "subscribe"]


def ensure_default_level(pct: int = 30) -> None:
    """First login: unmute and set a comfortable volume.

    The user's later changes are kept - a marker file in the config
    directory stops this from running again.
    """
    marker = (
        Path(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")))
        / "ou-desktop"
        / ".audio-default"
    )
    if marker.exists() or not util.have("pactl"):
        return
    for _ in range(20):  # the sound server may start after the session
        if util.run(["pactl", "info"], timeout=3).returncode == 0:
            break
        time.sleep(0.25)
    else:
        return
    set_mute("", False)
    set_volume("", pct)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.touch()
