"""Theme engine: palettes taken from the OU themes, CSS for every shell widget,
day/night switching, and applying GTK / icon / window-manager themes."""

from __future__ import annotations

import configparser
import glob
import os
import re
import time

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, GObject, Gtk  # noqa: E402

from . import util  # noqa: E402

# Palettes are the colours of the three OU themes (taken from their gtk.css).
#   panel/dock : the dark top bar and dock surface
#   bg/card    : Quick Panel, launcher and notification surfaces
#   accent     : "on" tiles and selections,  accent_hi : highlights,  amber : OU orange
PALETTES = {
    "OU-Utopia": dict(native="light", panel="#083463", panel_fg="#ffffff", clock="#ffffff",
                      bg="#eef6fc", card="#ffffff", card_hi="#dff1fd", line="#bcd5e8",
                      fg="#12304d", dim="#56728c", accent="#1266b8", accent_hi="#1e9be9",
                      accent_fg="#ffffff", amber="#ff8a1f", dock="#0a3763", scrim="#d8ecfa",
                      danger="#d9502e", ok="#2aa866",
                      wallpaper="ou-utopia-forest-city.png", icons="OU-Utopia", xfwm="OU-Utopia"),
    "Canopy-City": dict(native="dark", panel="#0d1715", panel_fg="#e4efe8", clock="#ffffff",
                        bg="#17221f", card="#21322d", card_hi="#2a403a", line="#2f473f",
                        fg="#e4efe8", dim="#8ea79d", accent="#2e7d5b", accent_hi="#5fd08a",
                        accent_fg="#ffffff", amber="#ffc857", dock="#101c19", scrim="#0b1513",
                        danger="#d0705a", ok="#5fd08a",
                        wallpaper="canopy-city.png", icons="Canopy-City", xfwm="Canopy-City"),
    "Canopy-City-Blue": dict(native="dark", panel="#0d1017", panel_fg="#e4e9ef", clock="#ffffff",
                             bg="#171b22", card="#202733", card_hi="#2a3342", line="#2e3848",
                             fg="#e4e9ef", dim="#8d97a8", accent="#2b4c80", accent_hi="#5a8ed5",
                             accent_fg="#ffffff", amber="#ffc857", dock="#10141c", scrim="#0a0d13",
                             danger="#d0705a", ok="#5a8ed5",
                             wallpaper="canopy-city-blue.png", icons="Canopy-City-Blue",
                             xfwm="Canopy-City-Blue"),
}

THEME_DIRS = [os.path.expanduser("~/.themes"), os.path.expanduser("~/.local/share/themes"),
              "/usr/local/share/themes", "/usr/share/themes"]
ICON_DIRS = [os.path.expanduser("~/.icons"), os.path.expanduser("~/.local/share/icons"),
             "/usr/local/share/icons", "/usr/share/icons"]
WALL_DIRS = [os.path.expanduser("~/.local/share/ou-desktop/wallpapers"),
             os.path.expanduser("~/.local/share/backgrounds"), "/usr/share/backgrounds",
             "/usr/share/ou-desktop/wallpapers", "/usr/local/share/ou-desktop/wallpapers",
             os.path.join(util.ROOT_DIR, "wallpapers"),
             os.path.normpath(os.path.join(util.ROOT_DIR, "..", "..", "share", "ou-desktop", "wallpapers"))]


def list_gtk_themes() -> list[str]:
    names = set()
    for base in THEME_DIRS:
        for path in glob.glob(os.path.join(base, "*", "gtk-3.0", "gtk.css")):
            names.add(path.split(os.sep)[-3])
    names.update(PALETTES)
    return sorted(names, key=lambda n: (n not in PALETTES, n.lower()))


def list_icon_themes() -> list[str]:
    names = set()
    for base in ICON_DIRS:
        for path in glob.glob(os.path.join(base, "*", "index.theme")):
            theme = path.split(os.sep)[-2]
            if theme not in ("hicolor", "default", "locolor"):
                names.add(theme)
    return sorted(names, key=str.lower)


def find_theme_dir(name: str) -> str | None:
    for base in THEME_DIRS:
        cand = os.path.join(base, name)
        if os.path.isdir(cand):
            return cand
    return None


def list_wallpapers() -> list[str]:
    seen, out = set(), []
    for base in WALL_DIRS:
        for ext in ("jpg", "jpeg", "png", "webp"):
            for path in sorted(glob.glob(os.path.join(base, f"*.{ext}")) +
                               glob.glob(os.path.join(base, "*", f"*.{ext}"))):
                if "login" in os.path.basename(path).lower():
                    continue
                key = os.path.basename(path)
                if key not in seen:
                    seen.add(key)
                    out.append(path)
    return out


def wallpaper_for_theme(name: str) -> str:
    pal = PALETTES.get(name)
    target = pal["wallpaper"] if pal else ""
    paths = list_wallpapers()
    for path in paths:
        if os.path.basename(path) == target:
            return path
    return paths[0] if paths else ""


def _luminance(hexcolor: str) -> float:
    r, g, b = (int(hexcolor[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _mix(a: str, b: str, t: float) -> str:
    ca = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip(ca, cb))


def palette_for(theme: str) -> dict:
    """Palette for a theme.  Unknown GTK themes are read from their @define-color lines."""
    if theme in PALETTES:
        return dict(PALETTES[theme])
    colors = {}
    tdir = find_theme_dir(theme)
    if tdir:
        try:
            with open(os.path.join(tdir, "gtk-3.0", "gtk.css"), encoding="utf-8", errors="ignore") as fh:
                for name, val in re.findall(r"@define-color\s+(\w+)\s+(#[0-9a-fA-F]{6})\s*;", fh.read()):
                    colors[name] = val.lower()
        except OSError:
            pass
    bg = colors.get("theme_bg_color") or colors.get("bg") or "#2b2f36"
    fg = colors.get("theme_fg_color") or colors.get("fg") or "#e8e8e8"
    sel = colors.get("theme_selected_bg_color") or colors.get("accent") or "#3584e4"
    dark = _luminance(bg) < 0.5
    card = colors.get("raised") or _mix(bg, "#ffffff" if dark else "#000000", 0.06)
    return dict(native="dark" if dark else "light", panel=_mix(bg, "#000000", 0.35 if dark else 0.0) if dark else _mix(bg, "#000000", 0.7),
                panel_fg="#ffffff" if not dark else fg, clock="#ffffff",
                bg=bg, card=card, card_hi=_mix(card, sel, 0.18), line=colors.get("line") or _mix(bg, fg, 0.18),
                fg=fg, dim=colors.get("dim") or _mix(bg, fg, 0.6), accent=sel,
                accent_hi=colors.get("leaf") or _mix(sel, "#ffffff", 0.25), accent_fg="#ffffff",
                amber=colors.get("amber", "#ff9f1c"), dock=_mix(bg, "#000000", 0.45), scrim=bg,
                danger="#d9502e", ok="#2aa866", wallpaper="", icons="", xfwm=theme)


def _rgba(hexcolor: str, alpha: float) -> str:
    r, g, b = (int(hexcolor[i:i + 2], 16) for i in (1, 3, 5))
    return f"rgba({r},{g},{b},{alpha:.3f})"


def build_css(p: dict, cfg, composited: bool) -> str:
    """CSS for the shell windows.  `p` is a palette; `cfg` is the Config."""
    radius = int(cfg.get("appearance.radius", 16))
    if cfg.get("appearance.accent"):
        acc = cfg.get("appearance.accent")
        if re.fullmatch(r"#[0-9a-fA-F]{6}", acc):
            p = dict(p, accent=acc, accent_hi=_mix(acc, "#ffffff", 0.22))
    def op(key, default):
        return float(cfg.get(key, default)) if composited else 1.0
    panel_bg = _rgba(p["panel"], op("panel.opacity", 0.92))
    dock_bg = _rgba(p["dock"], op("dock.opacity", 0.85))
    qs_bg = _rgba(p["bg"], op("quick.opacity", 0.97))
    scrim = _rgba(p["scrim"], 0.90 if composited else 1.0)
    font = cfg.get("appearance.font") or ""
    fontcss = ""
    if font:
        m = re.match(r"^(.*?)\s+(\d+(?:\.\d+)?)$", font)
        fontcss = (f'* {{ font-family: "{m.group(1)}"; }}' if m else "")
    r2 = radius + 6
    return f"""
{fontcss}
.ou-panel {{ background-color: {panel_bg}; color: {p['panel_fg']}; }}
.ou-panel.bottom {{ border-top: 1px solid rgba(255,255,255,.08); }}
.ou-panel.top {{ border-bottom: 1px solid rgba(255,255,255,.08); }}
.ou-panel button, .ou-panel .tray-item {{
  background: transparent; background-image: none; border: none; box-shadow: none; text-shadow: none;
  border-radius: 8px; padding: 1px 8px; margin: 3px 1px; color: {p['panel_fg']}; min-height: 0; }}
.ou-panel button label, .ou-panel .tray-item label {{ color: {p['panel_fg']}; }}
.ou-panel button:hover {{ background-color: rgba(255,255,255,.14); }}
.ou-panel button:checked, .ou-panel button:active {{ background-color: rgba(255,255,255,.22); box-shadow: inset 0 -3px {p['amber']}; }}
.ou-panel .task {{ padding: 1px 10px 1px 6px; }}
.ou-panel .task.active {{ background-color: rgba(255,255,255,.20); box-shadow: inset 0 -2px {p['amber']}; }}
.ou-panel .task.urgent {{ box-shadow: inset 0 -2px {p['amber']}; background-color: alpha({p['amber']}, .3); }}
.ou-panel .menu-button {{ font-weight: bold; padding: 1px 12px 1px 8px; }}
.ou-panel .workspaces {{ margin: 0 2px 0 6px; }}
.ou-panel .workspace {{ padding: 1px 6px; margin: 3px 1px; border-radius: 7px; background-color: rgba(255,255,255,.08); }}
.ou-panel .workspace:hover {{ background-color: rgba(255,255,255,.18); }}
.ou-panel .workspace .ws-num {{ font-size: 9pt; font-weight: 600; }}
.ou-panel .workspace.active {{ background-color: rgba(255,255,255,.26); box-shadow: inset 0 -2px {p['amber']}; }}
.ou-panel .workspace .ws-dot {{ background-color: {p['panel_fg']}; border-radius: 99px; min-width: 3px; min-height: 3px; opacity: 0.8; }}
.ou-panel .workspace.active .ws-dot {{ background-color: {p['amber']}; opacity: 1; }}
.ou-panel .clock, .ou-panel .clock label {{ color: {p['clock']}; font-weight: bold; }}
.ou-panel .status-cluster {{ padding: 1px 10px; }}
.ou-panel .batt {{ font-size: 10pt; font-weight: 600; }}
.ou-panel .badge {{ background-color: {p['amber']}; border-radius: 99px; min-width: 7px; min-height: 7px; }}

.ou-dock {{ background-color: {dock_bg}; border-radius: {r2 + 4}px; border: 1px solid rgba(255,255,255,.16); }}
.ou-dock button {{ background: transparent; background-image: none; border: none; box-shadow: none;
  border-radius: {radius - 2}px; padding: 5px; margin: 0; }}
.ou-dock button:hover {{ background-color: rgba(255,255,255,.20); }}
.ou-dock button:active {{ background-color: rgba(255,255,255,.30); }}
.ou-dock .dot {{ background-color: {p['amber']}; border-radius: 99px; min-width: 5px; min-height: 5px; }}
.ou-dock .dot.focused {{ min-width: 14px; }}
.ou-dock separator {{ background-color: rgba(255,255,255,.22); min-width: 1px; min-height: 1px; margin: 8px 4px; }}

.ou-edge {{ background: transparent; }}

.ou-qs {{ background-color: {qs_bg}; color: {p['fg']}; border: 1px solid {p['line']}; border-radius: {r2 + 6}px; }}
.ou-qs label {{ color: {p['fg']}; }}
.ou-qs .dim, .ou-qs label.dim {{ color: {p['dim']}; }}
.ou-qs .big-clock {{ font-size: 34pt; font-weight: 300; }}
.ou-qs .date {{ font-size: 11pt; color: {p['dim']}; }}
.ou-qs .section-title {{ font-weight: bold; font-size: 11pt; }}
.ou-qs button {{ background-image: none; box-shadow: none; text-shadow: none; }}
.ou-qs button.round, .ou-qs button.round label {{ color: {p['fg']}; }}
.ou-qs button.round {{ background-color: {p['card']}; border: 1px solid {p['line']}; border-radius: 99px; min-width: 36px; min-height: 36px; padding: 0; color: {p['fg']}; }}
.ou-qs button.round:hover {{ background-color: {p['card_hi']}; }}
.ou-qs button.flat-btn, .ou-qs button.flat-btn label {{ background: transparent; border: none; border-radius: 10px; padding: 4px 10px; color: {p['accent_hi'] if _luminance(p['bg']) < 0.5 else p['accent']}; font-weight: 600; }}
.ou-qs button.flat-btn:hover {{ background-color: {p['card_hi']}; }}
.ou-qs button.pill {{ background-color: {p['accent']}; color: {p['accent_fg']}; border: none; border-radius: 99px; padding: 5px 16px; font-weight: 600; }}
.ou-qs button.pill:hover {{ background-color: {p['accent_hi']}; }}
.ou-qs button.pill label {{ color: {p['accent_fg']}; }}

.ou-tile {{ background-color: {p['card']}; color: {p['fg']}; border: 1px solid {p['line']}; border-radius: {radius + 8}px; padding: 0; }}
.ou-tile:hover {{ background-color: {p['card_hi']}; }}
.ou-tile.on {{ background-color: {p['accent']}; border-color: {p['accent_hi']}; color: {p['accent_fg']}; }}
.ou-tile.on:hover {{ background-color: {p['accent_hi']}; }}
.ou-tile.on label, .ou-tile.on image {{ color: {p['accent_fg']}; }}
.ou-tile.unavailable {{ opacity: .5; }}
.ou-tile .tile-title {{ font-weight: 600; font-size: 10.5pt; }}
.ou-tile .tile-sub {{ font-size: 9pt; opacity: .78; }}
.ou-tile .bubble {{ background-color: alpha({p['fg']}, .09); border-radius: 99px; }}
.ou-tile.on .bubble {{ background-color: rgba(255,255,255,.22); }}
.ou-qs button.ou-tile-more {{ color: {p['fg']}; }}
.ou-tile.on button.ou-tile-more {{ color: {p['accent_fg']}; }}
.ou-tile-more {{ background: transparent; border: none; box-shadow: none; border-radius: 99px; padding: 6px; min-width: 0; min-height: 0; }}
.ou-tile-more:hover {{ background-color: alpha({p['fg']}, .12); }}
.ou-tile.on .ou-tile-more:hover {{ background-color: rgba(255,255,255,.22); }}

.ou-card {{ background-color: {p['card']}; border: 1px solid {p['line']}; border-radius: {radius + 4}px; color: {p['fg']}; }}
.ou-card.critical {{ border-color: {p['danger']}; }}
.ou-card .app-name {{ font-size: 9pt; color: {p['dim']}; font-weight: 600; }}
.ou-card .summary {{ font-weight: 600; }}
.ou-card .body {{ color: {p['dim']}; }}
.ou-card button.action {{ background-color: alpha({p['accent']}, .14); color: {p['accent'] if _luminance(p['bg']) >= 0.5 else p['accent_hi']}; border: none; border-radius: 99px; padding: 3px 12px; font-weight: 600; background-image: none; box-shadow: none; }}
.ou-card button.action label {{ color: {p['accent'] if _luminance(p['bg']) >= 0.5 else p['accent_hi']}; }}
.ou-card button.action:hover {{ background-color: alpha({p['accent']}, .28); }}
.ou-card button.dismiss {{ background: transparent; border: none; box-shadow: none; background-image: none; padding: 2px; min-width: 0; min-height: 0; border-radius: 99px; color: {p['dim']}; }}
.ou-card button.dismiss:hover {{ background-color: alpha({p['fg']}, .12); }}
.ou-card.update-ok {{ border-color: {p['ok']}; }}
.ou-card.update-warn {{ border-color: {p['amber']}; }}
.ou-card.update-critical {{ border-color: {p['danger']}; background-color: alpha({p['danger']}, .12); }}

.ou-qs list, .ou-qs row, .ou-qs listbox {{ background: transparent; }}
.ou-qs row.net-row {{ border-radius: 12px; padding: 6px 8px; margin: 1px 0; }}
.ou-qs row.net-row:hover {{ background-color: {p['card_hi']}; }}
.ou-qs row.net-row.active {{ background-color: alpha({p['accent']}, .18); }}
.ou-qs scale trough {{ min-height: 16px; border-radius: 99px; background-color: alpha({p['fg']}, .13); border: none; }}
.ou-qs scale highlight {{ border-radius: 99px; background-color: {p['accent']}; border: none; background-image: none; }}
.ou-qs scale slider {{ min-width: 22px; min-height: 22px; border-radius: 99px; background-image: none; background-color: #ffffff; border: 2px solid {p['accent']}; box-shadow: 0 1px 3px rgba(0,0,0,.35); margin: -4px; }}
.ou-qs switch {{ background-color: alpha({p['fg']}, .18); border: none; border-radius: 99px; min-width: 46px; background-image: none; }}
.ou-qs switch:checked {{ background-color: {p['accent']}; }}
.ou-qs switch slider {{ background-color: #ffffff; border-radius: 99px; border: none; min-width: 20px; min-height: 20px; margin: 2px; background-image: none; box-shadow: 0 1px 2px rgba(0,0,0,.3); }}
.ou-qs entry {{ background-color: {p['card']}; color: {p['fg']}; border: 1px solid {p['line']}; border-radius: 10px; padding: 5px 8px; box-shadow: none; background-image: none; }}
.ou-qs calendar {{ background-color: transparent; color: {p['fg']}; border: none; }}
.ou-qs calendar:selected {{ background-color: {p['accent']}; color: {p['accent_fg']}; border-radius: 8px; }}
.ou-qs calendar.header {{ background: transparent; color: {p['fg']}; border: none; }}
.ou-qs calendar.button {{ background: transparent; border: none; color: {p['fg']}; }}
.ou-qs calendar.highlight {{ color: {p['dim']}; }}
.ou-qs scrolledwindow undershoot, .ou-qs scrolledwindow overshoot {{ background: none; }}
.ou-qs scrollbar slider {{ background-color: alpha({p['fg']}, .25); min-width: 5px; border-radius: 99px; }}
.ou-qs scrollbar, .ou-qs scrollbar trough {{ background: transparent; border: none; }}

.ou-toast {{ background-color: {_rgba(p['bg'], 0.98 if composited else 1.0)}; color: {p['fg']}; border: 1px solid {p['line']}; border-radius: {radius + 2}px; }}
.ou-toast.critical {{ border-color: {p['danger']}; border-width: 2px; }}
.ou-toast label {{ color: {p['fg']}; }}
.ou-toast .app-name {{ font-size: 9pt; color: {p['dim']}; font-weight: 600; }}
.ou-toast .summary {{ font-weight: 700; }}
.ou-toast .body {{ color: {p['dim']}; }}
.ou-toast button.action {{ background-color: alpha({p['accent']}, .16); color: {p['accent'] if _luminance(p['bg']) >= 0.5 else p['accent_hi']}; border: none; border-radius: 99px; padding: 3px 12px; font-weight: 600; background-image: none; box-shadow: none; }}
.ou-toast button.action label {{ color: {p['accent'] if _luminance(p['bg']) >= 0.5 else p['accent_hi']}; }}

.ou-launcher {{ background-color: {scrim}; color: {p['fg']}; }}
.ou-launcher label {{ color: {p['fg']}; }}
.ou-launcher .dim {{ color: {p['dim']}; }}
.ou-launcher entry.search {{ background-color: alpha({p['card']}, .95); color: {p['fg']}; border: 1px solid {p['line']}; border-radius: 99px; padding: 10px 20px; font-size: 13pt; box-shadow: 0 6px 22px rgba(0,0,0,.18); background-image: none; min-height: 28px; }}
.ou-launcher entry.search:focus {{ border-color: {p['accent_hi']}; box-shadow: 0 0 0 2px {p['accent_hi']}, 0 6px 22px rgba(0,0,0,.18); }}
.ou-launcher button.chip, .ou-launcher button.chip label {{ color: {p['fg']}; }}
.ou-launcher button.chip {{ background-color: alpha({p['card']}, .85); color: {p['fg']}; border: 1px solid {p['line']}; border-radius: 99px; padding: 4px 16px; background-image: none; box-shadow: none; font-weight: 600; }}
.ou-launcher button.chip:hover {{ background-color: {p['card_hi']}; }}
.ou-launcher button.chip.sel {{ background-color: {p['accent']}; color: {p['accent_fg']}; border-color: {p['accent_hi']}; }}
.ou-launcher button.chip.sel label {{ color: {p['accent_fg']}; }}
.ou-launcher button.app {{ background: transparent; border: none; box-shadow: none; background-image: none; border-radius: {radius + 2}px; padding: 12px 6px; }}
.ou-launcher button.app:hover, .ou-launcher button.app:focus {{ background-color: alpha({p['card']}, .9); box-shadow: 0 0 0 2px {p['accent_hi']}; }}
.ou-launcher button.app:active {{ background-color: {p['card_hi']}; }}
.ou-launcher button.power {{ background-color: alpha({p['card']}, .9); border: 1px solid {p['line']}; border-radius: 99px; min-width: 40px; min-height: 40px; padding: 0; background-image: none; box-shadow: none; color: {p['fg']}; }}
.ou-launcher button.power:hover {{ background-color: {p['accent']}; color: {p['accent_fg']}; }}

.ou-desktop {{ background-color: #000000; }}
.ou-desk-icon {{ background: transparent; border: none; box-shadow: none; background-image: none; border-radius: {radius - 4}px; padding: 6px; }}
.ou-desk-icon:hover {{ background-color: rgba(255,255,255,.16); }}
.ou-desk-icon:focus {{ background-color: alpha({p['accent']}, .65); }}
.ou-desk-icon label {{ color: #ffffff; text-shadow: 0 1px 3px #000000, 0 0 6px rgba(0,0,0,.6); font-weight: 600; }}

.ou-menu, menu.ou-menu {{ background-color: {p['bg']}; color: {p['fg']}; border: 1px solid {p['line']}; border-radius: 10px; padding: 4px; }}
.ou-menu menuitem, menu.ou-menu menuitem {{ background-color: transparent; color: {p['fg']}; border-radius: 7px; padding: 5px 10px; }}
.ou-menu menuitem label, menu.ou-menu menuitem label, .ou-menu label, menu.ou-menu label,
.ou-menu menuitem arrow, menu.ou-menu menuitem arrow,
.ou-menu menuitem check, menu.ou-menu menuitem check,
.ou-menu menuitem radio, menu.ou-menu menuitem radio {{ color: {p['fg']}; }}
.ou-menu menuitem:hover, menu.ou-menu menuitem:hover {{ background-color: {p['accent']}; color: {p['accent_fg']}; }}
.ou-menu menuitem:hover label, menu.ou-menu menuitem:hover label,
.ou-menu menuitem:hover arrow, menu.ou-menu menuitem:hover arrow,
.ou-menu menuitem:hover check, menu.ou-menu menuitem:hover check,
.ou-menu menuitem:hover radio, menu.ou-menu menuitem:hover radio {{ color: {p['accent_fg']}; }}
.ou-menu menuitem:disabled, menu.ou-menu menuitem:disabled,
.ou-menu menuitem:disabled label, menu.ou-menu menuitem:disabled label {{ color: {p['dim']}; opacity: .65; }}
.ou-menu separator, menu.ou-menu separator {{ background-color: {p['line']}; min-height: 1px; margin: 4px 6px; }}
"""


class Appearance(GObject.Object):
    """Resolves the active theme (day/night), builds CSS, and applies it."""

    __gsignals__ = {"theme-changed": (GObject.SignalFlags.RUN_LAST, None, ())}

    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        self.provider = Gtk.CssProvider()
        self.palette = palette_for("OU-Utopia")
        self.theme = ""
        self._applied_system = None
        screen = Gdk.Screen.get_default()
        Gtk.StyleContext.add_provider_for_screen(screen, self.provider, Gtk.STYLE_PROVIDER_PRIORITY_USER)
        cfg.connect("changed", self._on_cfg)
        GLib.timeout_add_seconds(60, self._tick)
        self.refresh(force=True)

    @property
    def composited(self) -> bool:
        screen = Gdk.Screen.get_default()
        return bool(screen and screen.is_composited() and screen.get_rgba_visual() is not None)

    def active_theme(self) -> str:
        mode = self.cfg.get("appearance.mode", "day")
        if mode == "night":
            return self.cfg.get("appearance.theme_night")
        if mode == "schedule":
            now = time.strftime("%H:%M")
            start, end = self.cfg.get("appearance.night_start", "19:00"), self.cfg.get("appearance.night_end", "06:00")
            night = (now >= start or now < end) if start > end else (start <= now < end)
            return self.cfg.get("appearance.theme_night" if night else "appearance.theme_day")
        return self.cfg.get("appearance.theme_day")

    def is_night(self) -> bool:
        return self.palette.get("native") == "dark"

    def _on_cfg(self, _cfg, section):
        if section in ("appearance", "panel", "dock", "quick", "notifications"):
            self.refresh(force=(section == "appearance"))

    def _tick(self):
        if self.cfg.get("appearance.mode") == "schedule":
            self.refresh()
        return True

    def refresh(self, force: bool = False) -> None:
        theme = self.active_theme()
        changed = theme != self.theme
        self.theme = theme
        self.palette = palette_for(theme)
        css = build_css(self.palette, self.cfg, self.composited)
        try:
            self.provider.load_from_data(css.encode())
        except GLib.Error as exc:
            util.log("CSS error:", exc.message)
        if changed or force:
            self.apply_system()
        self.emit("theme-changed")

    # -- system-wide application -----------------------------------------
    def apply_system(self) -> None:
        theme = self.theme
        pal = self.palette
        icons_name = self.cfg.get("appearance.icon_theme") or pal.get("icons") or ""
        font = self.cfg.get("appearance.font") or ""
        key = (theme, icons_name, font, self.cfg.get("windows.apply_xfwm_theme"))
        if key == self._applied_system:
            return
        self._applied_system = key
        util.in_thread(apply_gtk_settings, theme, icons_name, font, pal.get("native") == "dark",
                       pal.get("xfwm") if self.cfg.get("windows.apply_xfwm_theme") else "")


def apply_gtk_settings(theme: str, icons: str, font: str, dark: bool, xfwm_theme: str) -> None:
    """Write GTK settings, GSettings and (when running) xfsettingsd/xfwm4 settings."""
    if util.DEMO or util.NESTED:
        return
    cfgdir = os.path.join(GLib.get_user_config_dir(), "gtk-3.0")
    os.makedirs(cfgdir, exist_ok=True)
    ini_path = os.path.join(cfgdir, "settings.ini")
    cp = configparser.ConfigParser()
    cp.optionxform = str
    cp.read(ini_path)
    if not cp.has_section("Settings"):
        cp.add_section("Settings")
    cp["Settings"]["gtk-theme-name"] = theme
    if icons:
        cp["Settings"]["gtk-icon-theme-name"] = icons
    if font:
        cp["Settings"]["gtk-font-name"] = font
    cp["Settings"]["gtk-application-prefer-dark-theme"] = "1" if dark else "0"
    with open(ini_path, "w", encoding="utf-8") as fh:
        cp.write(fh, space_around_delimiters=False)
    if util.have("gsettings"):
        util.run(["gsettings", "set", "org.gnome.desktop.interface", "gtk-theme", theme])
        if icons:
            util.run(["gsettings", "set", "org.gnome.desktop.interface", "icon-theme", icons])
        util.run(["gsettings", "set", "org.gnome.desktop.interface", "color-scheme",
                  "prefer-dark" if dark else "default"])
    if util.have("xfconf-query") and util.run(["pgrep", "-x", "xfsettingsd"]).returncode == 0:
        def xset(chan, prop, val):
            util.run(["xfconf-query", "-c", chan, "-p", prop, "-n", "-t", "string", "-s", val])
        xset("xsettings", "/Net/ThemeName", theme)
        if icons:
            xset("xsettings", "/Net/IconThemeName", icons)
        if font:
            xset("xsettings", "/Gtk/FontName", font)
    if xfwm_theme and util.have("xfconf-query"):
        util.run(["xfconf-query", "-c", "xfwm4", "-p", "/general/theme", "-n", "-t", "string", "-s", xfwm_theme])
