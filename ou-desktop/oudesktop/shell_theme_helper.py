"""Resolve the active theme name from a Config without needing the shell (used by ou-settings)."""

import time


def active(cfg) -> str:
    mode = cfg.get("appearance.mode", "day")
    if mode == "night":
        return cfg.get("appearance.theme_night")
    if mode == "schedule":
        now = time.strftime("%H:%M")
        s, e = cfg.get("appearance.night_start", "19:00"), cfg.get("appearance.night_end", "06:00")
        night = (now >= s or now < e) if s > e else (s <= now < e)
        return cfg.get("appearance.theme_night" if night else "appearance.theme_day")
    return cfg.get("appearance.theme_day")
