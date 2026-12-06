"""Wi-Fi and Ethernet through NetworkManager (nmcli)."""

from __future__ import annotations

import re

from .. import util
from . import demo


def _split(line: str) -> list[str]:
    """Split a `nmcli -t` line on unescaped ':' and unescape the fields."""
    fields, cur, i = [], "", 0
    while i < len(line):
        ch = line[i]
        if ch == "\\" and i + 1 < len(line):
            cur += line[i + 1]
            i += 2
            continue
        if ch == ":":
            fields.append(cur)
            cur = ""
        else:
            cur += ch
        i += 1
    fields.append(cur)
    return fields


def available() -> bool:
    if util.DEMO:
        return True
    return util.have("nmcli") and util.out(["nmcli", "-t", "-f", "RUNNING", "general"]) == "running"


def snapshot() -> dict:
    if util.DEMO:
        s = demo.STATE
        return dict(available=True, wifi_present=True, wifi_on=s["wifi_on"],
                    wifi_ssid=s["wifi_ssid"] if s["wifi_on"] else "", wifi_signal=88 if s["wifi_on"] else 0,
                    wifi_dev="wlan0", eth_present=True, eth_state="connected" if s["eth_up"] else "disconnected",
                    eth_dev="enp3s0", eth_ip="192.168.1.23" if s["eth_up"] else "", eth_conn="Wired" if s["eth_up"] else "",
                    ssh_on=s.get("ssh_on", False), tailscale_on=s.get("tailscale_on", False),
                    tailscale_ip=s.get("tailscale_ip", ""))
    snap = dict(available=False, wifi_present=False, wifi_on=False, wifi_ssid="", wifi_signal=0, wifi_dev="",
                eth_present=False, eth_state="unavailable", eth_dev="", eth_ip="", eth_conn="",
                ssh_on=False, tailscale_on=False, tailscale_ip="")
    snap.update(ssh_status())
    snap.update(tailscale_status())
    if not available():
        return snap
    snap["available"] = True
    snap["wifi_on"] = util.out(["nmcli", "radio", "wifi"]) == "enabled"
    for line in util.out(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device", "status"]).splitlines():
        dev, typ, state, conn = (_split(line) + ["", "", "", ""])[:4]
        if typ == "wifi" and not snap["wifi_present"]:
            snap.update(wifi_present=True, wifi_dev=dev)
            if state == "connected":
                snap["wifi_ssid"] = conn
        elif typ == "ethernet" and not snap["eth_present"]:
            snap.update(eth_present=True, eth_dev=dev, eth_conn=conn,
                        eth_state="connected" if state == "connected" else
                        "unavailable" if state in ("unavailable", "unmanaged") else "disconnected")
    if snap["wifi_ssid"]:
        for line in util.out(["nmcli", "-t", "-f", "IN-USE,SIGNAL", "device", "wifi", "list", "--rescan", "no"]).splitlines():
            f = _split(line)
            if f and f[0] == "*":
                snap["wifi_signal"] = int(f[1] or 0)
                break
    if snap["eth_state"] == "connected":
        snap["eth_ip"] = util.out(["nmcli", "-g", "IP4.ADDRESS", "device", "show", snap["eth_dev"]]).split("\n")[0].split("/")[0]
    return snap


def set_wifi(on: bool) -> None:
    if util.DEMO:
        demo.STATE["wifi_on"] = on
        return
    if on:
        util.run(["rfkill", "unblock", "wifi"])
    util.run(["nmcli", "radio", "wifi", "on" if on else "off"])


def wifi_list(rescan: bool = False) -> list[dict]:
    """Visible networks, strongest first, one entry per SSID."""
    if util.DEMO:
        return [dict(ssid=s, signal=sig, secure=sec, in_use=(s == demo.STATE["wifi_ssid"]), known=sec and s != "Kost-Putri 2")
                for s, sig, sec in demo.WIFI]
    known = set()
    for line in util.out(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"]).splitlines():
        name, typ = (_split(line) + [""])[:2]
        if "wireless" in typ:
            known.add(name)
    raw = util.out(["nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list",
                    "--rescan", "yes" if rescan else "no"], timeout=15 if rescan else 6)
    best: dict[str, dict] = {}
    for line in raw.splitlines():
        f = _split(line) + ["", "", "", ""]
        ssid = f[1]
        if not ssid:
            continue
        item = dict(ssid=ssid, signal=int(f[2] or 0), secure=f[3] not in ("", "--"),
                    in_use=(f[0] == "*"), known=ssid in known)
        cur = best.get(ssid)
        if cur is None or item["in_use"] or (not cur["in_use"] and item["signal"] > cur["signal"]):
            best[ssid] = item
    return sorted(best.values(), key=lambda n: (not n["in_use"], -n["signal"]))


def wifi_connect(ssid: str, password: str | None = None, known: bool = False) -> tuple[bool, str]:
    if util.DEMO:
        demo.STATE["wifi_ssid"] = ssid
        return True, "connected"
    if known and not password:
        proc = util.run(["nmcli", "connection", "up", "id", ssid], timeout=40)
    else:
        argv = ["nmcli", "device", "wifi", "connect", ssid]
        if password:
            argv += ["password", password]
        proc = util.run(argv, timeout=40)
    msg = (proc.stderr or proc.stdout).strip().splitlines()
    return proc.returncode == 0, (msg[-1] if msg else "")


def wifi_disconnect(dev: str) -> None:
    if util.DEMO:
        demo.STATE["wifi_ssid"] = ""
        return
    util.run(["nmcli", "device", "disconnect", dev], timeout=15)


def set_eth(dev: str, on: bool) -> None:
    if util.DEMO:
        demo.STATE["eth_up"] = on
        return
    util.run(["nmcli", "device", "connect" if on else "disconnect", dev], timeout=20)


def monitor_argv() -> list[str]:
    return ["nmcli", "monitor"]


def ssh_status() -> dict:
    """Check SSH service status."""
    if util.DEMO:
        return dict(ssh_on=demo.STATE.get("ssh_on", False))
    import subprocess
    try:
        result = subprocess.run(["systemctl", "is-active", "ssh"],
                                capture_output=True, text=True, timeout=3)
        ssh_on = result.returncode == 0 and result.stdout.strip() == "active"
        return dict(ssh_on=ssh_on)
    except Exception:
        return dict(ssh_on=False)


def ssh_toggle(on: bool) -> None:
    """Enable or disable SSH service."""
    if util.DEMO:
        demo.STATE["ssh_on"] = on
        return
    import subprocess
    subprocess.run(["systemctl", "start" if on else "stop", "ssh"], timeout=10)


def tailscale_status() -> dict:
    """Check Tailscale connection status."""
    if util.DEMO:
        return dict(tailscale_on=demo.STATE.get("tailscale_on", False),
                    tailscale_ip=demo.STATE.get("tailscale_ip", ""))
    import subprocess
    try:
        result = subprocess.run(["tailscale", "status", "--json"],
                                capture_output=True, text=True, timeout=5)
        if result.returncode == 0:
            import json
            data = json.loads(result.stdout)
            running = data.get("BackendState") == "Running"
            ips = data.get("TailscaleIPs", [])
            ip = ips[0] if ips else ""
            return dict(tailscale_on=running, tailscale_ip=ip)
    except Exception:
        pass
    return dict(tailscale_on=False, tailscale_ip="")


def tailscale_toggle(on: bool) -> None:
    """Enable or disable Tailscale."""
    if util.DEMO:
        demo.STATE["tailscale_on"] = on
        return
    import subprocess
    subprocess.run(["tailscale", "up" if on else "down"], timeout=10)
