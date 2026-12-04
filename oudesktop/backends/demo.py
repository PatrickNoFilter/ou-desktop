"""Synthetic hardware state for OU_SHELL_DEMO=1 (development, screenshots, tests)."""

import time

STATE = {
    "wifi_on": True, "wifi_ssid": "OU-Home", "bt_on": True, "eth_up": False, "airplane": False,
    "volume": 62, "muted": False, "default_sink": "alsa_output.speakers", "brightness": 70,
    "bt_connected": {"AA:BB:CC:00:11:22"},
}

WIFI = [("OU-Home", 88, True), ("Warung-Kopi", 64, True), ("Salatiga-Net", 47, True),
        ("Kost-Putri 2", 31, True), ("Open-Hotspot", 22, False)]
BT = [("AA:BB:CC:00:11:22", "Orang Utan Buds", "audio-headphones", True),
      ("AA:BB:CC:00:11:33", "Keyboard K380", "input-keyboard", True),
      ("AA:BB:CC:00:11:44", "Phone (Pixel 8)", "phone", True)]
SINKS = [
    {"name": "alsa_output.speakers", "desc": "Built-in Speakers", "kind": "speaker", "vol": 62, "mute": False},
    {"name": "bluez_output.headset", "desc": "Orang Utan Buds", "kind": "bluetooth", "vol": 45, "mute": False},
    {"name": "alsa_output.hdmi", "desc": "HDMI / DisplayPort", "kind": "hdmi", "vol": 100, "mute": False},
]


def now():
    return time.time()
