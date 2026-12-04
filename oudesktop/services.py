"""Live system state (network, Bluetooth, sound, battery, brightness) for the shell.

Each Domain polls its backend in a worker thread and emits `changed` on the GTK
loop.  Event sources (nmcli monitor, pactl subscribe) make updates immediate;
the timers are only a safety net.
"""

from __future__ import annotations

import threading

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, GObject  # noqa: E402

from . import util  # noqa: E402
from .backends import audio, bluetooth, network, power  # noqa: E402

# SSH/Tailscale are handled through network backend


class Domain(GObject.Object):
    __gsignals__ = {"changed": (GObject.SignalFlags.RUN_LAST, None, ())}

    def __init__(self, name: str, fetch, interval: int, initial: dict):
        super().__init__()
        self.name, self._fetch, self.interval = name, fetch, interval
        self.state: dict = dict(initial, loaded=False)
        self._busy = False
        self._dirty = False
        self._timer = 0

    def start(self) -> None:
        self.poke()
        self.set_interval(self.interval)

    def set_interval(self, seconds: int) -> None:
        if self._timer:
            GLib.source_remove(self._timer)
        self.interval = seconds
        self._timer = GLib.timeout_add_seconds(seconds, self._on_timer)

    def _on_timer(self) -> bool:
        self.poke()
        return True

    def poke(self) -> None:
        if self._busy:
            self._dirty = True
            return
        self._busy = True
        util.in_thread(self._fetch, done=self._done)

    def _done(self, result) -> None:
        self._busy = False
        if result is not None:
            result = dict(result, loaded=True)
            if result != self.state:
                self.state = result
                self.emit("changed")
            elif not self.state.get("loaded"):
                self.state["loaded"] = True
        if self._dirty:
            self._dirty = False
            self.poke()

    def patch(self, **kw) -> None:
        """Optimistic local update so the UI reacts before the backend confirms."""
        self.state = dict(self.state, **kw)
        self.emit("changed")


class Latest:
    """Apply only the most recent value of a fast-changing control (slider drags)."""

    def __init__(self, apply):
        self.apply, self._value, self._running = apply, None, False
        self._lock = threading.Lock()

    def push(self, value) -> None:
        with self._lock:
            self._value = value
            if self._running:
                return
            self._running = True
        util.in_thread(self._work)

    def _work(self) -> None:
        while True:
            with self._lock:
                value, self._value = self._value, None
                if value is None:
                    self._running = False
                    return
            self.apply(value)


class Services(GObject.Object):
    def __init__(self):
        super().__init__()
        self.net = Domain("net", network.snapshot, 15, dict(available=False, wifi_on=False, wifi_ssid="", wifi_signal=0,
                                                              wifi_present=False, eth_present=False, eth_state="unavailable",
                                                              eth_dev="", eth_ip="", wifi_dev="", eth_conn="",
                                                              ssh_on=False, tailscale_on=False, tailscale_ip=""))
        self.bt = Domain("bt", bluetooth.snapshot, 10, dict(available=False, powered=False, connected=0, names=[]))
        self.audio = Domain("audio", audio.snapshot, 20, dict(available=False, volume=0, muted=False, sinks=[], default="",
                                                                 default_desc="", kind="speaker"))
        self.power = Domain("power", lambda: dict(battery=power.battery(), airplane=power.airplane()), 30,
                            dict(battery=dict(present=False, percent=0, charging=False, status="", ac=False), airplane=False))
        self.bright = Domain("bright", power.brightness, 60, dict(available=False, percent=100, hardware=False))
        self.domains = [self.net, self.bt, self.audio, self.power, self.bright]
        self._vol = Latest(lambda v: audio.set_volume(self.audio.state.get("default", ""), v))
        self._bri = Latest(power.set_brightness)
        self._monitors = []

    def start(self) -> None:
        for d in self.domains:
            d.start()
        if not util.DEMO:
            self._monitors = [util.Monitor(network.monitor_argv(), self.net.poke),
                              util.Monitor(audio.monitor_argv(), self.audio.poke, 120)]

    def poke_all(self) -> None:
        for d in self.domains:
            d.poke()

    def set_fast(self, fast: bool) -> None:
        """Poll quicker while the Quick Panel is open."""
        self.net.set_interval(4 if fast else 15)
        self.bt.set_interval(4 if fast else 10)
        self.power.set_interval(8 if fast else 30)

    # -- actions ---------------------------------------------------------
    def _act(self, domain: Domain, fn, *args, optimistic: dict | None = None, delay_ms: int = 600) -> None:
        if optimistic:
            domain.patch(**optimistic)
        def work():
            fn(*args)
        def done(_):
            GLib.timeout_add(delay_ms, lambda: (domain.poke(), False)[1])
        util.in_thread(work, done=done)

    def toggle_wifi(self) -> None:
        on = not self.net.state["wifi_on"]
        self._act(self.net, network.set_wifi, on, optimistic=dict(wifi_on=on, wifi_ssid="" if not on else self.net.state["wifi_ssid"]))

    def toggle_eth(self) -> None:
        st = self.net.state
        if not st.get("eth_present"):
            return
        up = st["eth_state"] != "connected"
        self._act(self.net, network.set_eth, st["eth_dev"], up, optimistic=dict(eth_state="connected" if up else "disconnected"))

    def toggle_bt(self) -> None:
        on = not self.bt.state["powered"]
        self._act(self.bt, bluetooth.set_power, on, optimistic=dict(powered=on, connected=0 if not on else self.bt.state["connected"]))

    def set_volume(self, pct: int) -> None:
        self.audio.state["volume"] = int(pct)
        self._vol.push(int(pct))

    def toggle_mute(self) -> None:
        muted = not self.audio.state["muted"]
        self._act(self.audio, audio.set_mute, self.audio.state.get("default", ""), muted, optimistic=dict(muted=muted), delay_ms=250)

    def set_brightness(self, pct: int) -> None:
        self.bright.state["percent"] = int(pct)
        self._bri.push(int(pct))

    def toggle_airplane(self) -> None:
        on = not self.power.state["airplane"]
        def work():
            power.set_airplane(on)
        def done(_):
            self.poke_all()
        self.power.patch(airplane=on)
        util.in_thread(work, done=lambda _: GLib.timeout_add(900, lambda: (self.poke_all(), False)[1]))

    def toggle_ssh(self) -> None:
        on = not self.net.state["ssh_on"]
        self._act(self.net, network.ssh_toggle, on, optimistic=dict(ssh_on=on))

    def toggle_tailscale(self) -> None:
        on = not self.net.state["tailscale_on"]
        self._act(self.net, network.tailscale_toggle, on, optimistic=dict(tailscale_on=on))

    def set_default_sink(self, name: str) -> None:
        self._act(self.audio, audio.set_default, name, delay_ms=300)

    def set_sink_volume(self, name: str, pct: int) -> None:
        util.in_thread(audio.set_volume, name, int(pct))

    def set_sink_mute(self, name: str, muted: bool) -> None:
        self._act(self.audio, audio.set_mute, name, muted, delay_ms=250)
