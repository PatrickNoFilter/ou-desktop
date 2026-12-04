"""Recolourable SVG icon set.

Icons are drawn on a 24x24 grid and rasterised with the colour of the widget's
CSS `color`, so the same icon works on the light OU Utopia surfaces and on the
dark Canopy City ones.  `Icon` is a Gtk.Image that re-renders itself when the
theme (and therefore its colour) changes.
"""

from __future__ import annotations

import cairo  # noqa: F401  (registers the foreign struct converter used by GDK)
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk  # noqa: E402

_STROKE = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{c}" '
           'stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round">{body}</svg>')

# name -> body.  {c} is replaced by the colour.
_BODIES = {
    "wifi": '<path d="M1.5 9a15 15 0 0 1 21 0"/><path d="M5 12.5a10 10 0 0 1 14 0"/>'
            '<path d="M8.5 16a5 5 0 0 1 7 0"/><circle cx="12" cy="19.5" r="1.1" fill="{c}"/>',
    "wifi-off": '<path d="M1.5 9a15 15 0 0 1 21 0" opacity=".45"/><path d="M5 12.5a10 10 0 0 1 14 0" opacity=".45"/>'
                '<path d="M8.5 16a5 5 0 0 1 7 0" opacity=".45"/><circle cx="12" cy="19.5" r="1.1" fill="{c}"/>'
                '<path d="M3 3l18 18"/>',
    "ethernet": '<rect x="4" y="4.5" width="16" height="11" rx="2"/><path d="M8 8v3M12 8v3M16 8v3M8 15.5V20M12 15.5V20M16 15.5V20"/>',
    "bluetooth": '<path d="M7 7.5l10 9-5 4.5V3l5 4.5-10 9"/>',
    "speaker": '<path d="M4 9.5v5h3.5L13 19V5L7.5 9.5z" fill="{c}"/><path d="M16 9a4.2 4.2 0 0 1 0 6"/><path d="M18.6 6.2a8 8 0 0 1 0 11.6"/>',
    "speaker-low": '<path d="M4 9.5v5h3.5L13 19V5L7.5 9.5z" fill="{c}"/><path d="M16 9a4.2 4.2 0 0 1 0 6"/>',
    "speaker-muted": '<path d="M4 9.5v5h3.5L13 19V5L7.5 9.5z" fill="{c}"/><path d="M16.5 9.5l5 5M21.5 9.5l-5 5"/>',
    "headphones": '<path d="M4 16v-4a8 8 0 0 1 16 0v4"/><rect x="3" y="14" width="4.5" height="6.5" rx="1.8" fill="{c}"/><rect x="16.5" y="14" width="4.5" height="6.5" rx="1.8" fill="{c}"/>',
    "display": '<rect x="3" y="4" width="18" height="12.5" rx="2"/><path d="M8 20.5h8M12 16.5v4"/>',
    "moon": '<path d="M20 14.6A8.4 8.4 0 1 1 9.4 4a6.6 6.6 0 0 0 10.6 10.6z" fill="{c}"/>',
    "sun": '<circle cx="12" cy="12" r="4" fill="{c}"/><path d="M12 2.5v2.5M12 19v2.5M2.5 12H5M19 12h2.5M5.3 5.3l1.8 1.8M16.9 16.9l1.8 1.8M5.3 18.7l1.8-1.8M16.9 7.1l1.8-1.8"/>',
    "bell": '<path d="M6 16.5V11a6 6 0 0 1 12 0v5.5l1.8 2H4.2z"/><path d="M10 21.5h4"/>',
    "bell-off": '<circle cx="12" cy="12" r="9"/><path d="M7.5 12h9"/>',
    "plane": '<path d="M21.5 16l-8.5-5.3V5a1.5 1.5 0 0 0-3 0v5.7L1.5 16v2l8.5-2.3v3.6l-2.2 1.6V22l4.2-1.1 4.2 1.1v-1.1L14 19.3v-3.6l7.5 2.3z" fill="{c}" stroke="none"/>',
    "camera": '<path d="M3.5 8h3.8l1.8-2.8h5.8L16.7 8h3.8v11.5h-17z"/><circle cx="12" cy="13.6" r="3.6"/>',
    "lock": '<rect x="5" y="10.5" width="14" height="10.5" rx="2.2"/><path d="M8 10.5V8a4 4 0 0 1 8 0v2.5"/>',
    "gear": '<circle cx="12" cy="12" r="3"/><path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3M5.3 5.3l2.1 2.1M16.6 16.6l2.1 2.1M5.3 18.7l2.1-2.1M16.6 7.4l2.1-2.1"/><circle cx="12" cy="12" r="6.3"/>',
    "power": '<path d="M12 3v8.5"/><path d="M6.6 6.8a8 8 0 1 0 10.8 0"/>',
    "chevron-right": '<path d="M9 5.5l6.5 6.5L9 18.5"/>',
    "chevron-left": '<path d="M15 5.5L8.5 12l6.5 6.5"/>',
    "chevron-down": '<path d="M5.5 9l6.5 6.5L18.5 9"/>',
    "check": '<path d="M4.5 12.5l5 5L19.5 7"/>',
    "close": '<path d="M6 6l12 12M18 6L6 18"/>',
    "refresh": '<path d="M20 12a8 8 0 1 1-2.6-5.9"/><path d="M20.5 3.8v4.9h-4.9"/>',
    "search": '<circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.5 15.5L21 21"/>',
    "grid": '<g fill="{c}" stroke="none"><rect x="3.5" y="3.5" width="5" height="5" rx="1.3"/><rect x="9.5" y="3.5" width="5" height="5" rx="1.3"/><rect x="15.5" y="3.5" width="5" height="5" rx="1.3"/>'
            '<rect x="3.5" y="9.5" width="5" height="5" rx="1.3"/><rect x="9.5" y="9.5" width="5" height="5" rx="1.3"/><rect x="15.5" y="9.5" width="5" height="5" rx="1.3"/>'
            '<rect x="3.5" y="15.5" width="5" height="5" rx="1.3"/><rect x="9.5" y="15.5" width="5" height="5" rx="1.3"/><rect x="15.5" y="15.5" width="5" height="5" rx="1.3"/></g>',
    "user": '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
    "download": '<path d="M12 3.5v11"/><path d="M7.5 10.5l4.5 4.5 4.5-4.5"/><path d="M4.5 19.5h15"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "trash": '<path d="M4 7h16M9 7V4.5h6V7M6.5 7l1 13h9l1-13"/>',
    "calendar": '<rect x="3.5" y="5" width="17" height="15.5" rx="2.5"/><path d="M3.5 10h17M8 3v4M16 3v4"/>',
    "volume-out": '<path d="M4 9.5v5h3.5L13 19V5L7.5 9.5z" fill="{c}"/>',
    "shield-ok": '<path d="M12 3l8 3v6c0 5-3.5 8-8 9.5C7.5 20 4 17 4 12V6z"/><path d="M8.5 12l2.5 2.5 4.5-5"/>',
    "shield-warn": '<path d="M12 3l8 3v6c0 5-3.5 8-8 9.5C7.5 20 4 17 4 12V6z"/><path d="M12 8.5v4.5M12 16.2v.1"/>',
    "bolt": '<path d="M13 2.5L5 13.5h6l-1 8 8-11h-6z" fill="{c}" stroke="none"/>',
    "dots": '<g fill="{c}" stroke="none"><circle cx="5" cy="12" r="1.8"/><circle cx="12" cy="12" r="1.8"/><circle cx="19" cy="12" r="1.8"/></g>',
    "ssh": '<circle cx="12" cy="12" r="10" fill="none" stroke="{c}" stroke-width="2"/><path d="M8 16h8M12 8v8" stroke="{c}" stroke-width="2" stroke-linecap="round"/>',
    "tailscale": '<path d="M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zm0 2a8 8 0 1 1 0 16 8 8 0 0 1 0-16z" fill="{c}"/>'
                 '<path d="M9 12l3 3 5-5" stroke="#fff" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>',
}


def _svg(name: str, color: str) -> str:
    if name.startswith("wifi:"):                      # wifi:N -> N of 3 arcs lit
        n = int(name.split(":")[1])
        arcs = ['<circle cx="12" cy="19.5" r="1.1" fill="{c}"/>' if n >= 0 else "",
                f'<path d="M8.5 16a5 5 0 0 1 7 0" opacity="{1 if n >= 1 else .28}"/>',
                f'<path d="M5 12.5a10 10 0 0 1 14 0" opacity="{1 if n >= 2 else .28}"/>',
                f'<path d="M1.5 9a15 15 0 0 1 21 0" opacity="{1 if n >= 3 else .28}"/>']
        return _STROKE.format(c=color, w=2, body="".join(arcs).replace("{c}", color))
    if name.startswith("battery:"):                   # battery:LEVEL[:charging]
        parts = name.split(":")
        lvl = max(0, min(100, int(parts[1])))
        fill_w = 12.4 * lvl / 100
        body = (f'<rect x="2.5" y="7" width="17" height="10" rx="2.4"/><path d="M21.5 10.5v3" stroke-width="2.4"/>'
                f'<rect x="4.3" y="8.8" width="{fill_w:.1f}" height="6.4" rx="1" fill="{color}" stroke="none"/>')
        if len(parts) > 2:
            body += '<path d="M11.5 5.2l-2.8 6h3.4l-1 5.6 3.6-6.4h-3.3z" fill="#ffc857" stroke="#0008" stroke-width=".6"/>'
        return _STROKE.format(c=color, w=1.8, body=body)
    body = _BODIES.get(name)
    if body is None:
        body = _BODIES["dots"]
    return _STROKE.format(c=color, w=2, body=body.replace("{c}", color))


_cache: dict = {}


def render(name: str, color: str, size: int, scale: int = 1) -> GdkPixbuf.Pixbuf | None:
    key = (name, color, size, scale)
    pb = _cache.get(key)
    if pb is not None:
        return pb
    try:
        data = _svg(name, color).encode()
        stream = Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(data))
        px = size * scale
        pb = GdkPixbuf.Pixbuf.new_from_stream_at_scale(stream, px, px, True, None)
    except GLib.Error:
        return None
    if len(_cache) > 600:
        _cache.clear()
    _cache[key] = pb
    return pb


def rgba_hex(rgba: Gdk.RGBA) -> str:
    return "#%02x%02x%02x" % (round(rgba.red * 255), round(rgba.green * 255), round(rgba.blue * 255))


class Icon(Gtk.Image):
    """Icon that takes its colour from CSS `color` and redraws on theme changes."""

    def __init__(self, name: str, size: int = 20):
        super().__init__()
        self._name, self._size, self._last = name, size, None
        self.set_size_request(size, size)
        self.connect("draw", self._before_draw)
        self.connect("style-updated", lambda *_: self._refresh())

    def set_icon(self, name: str) -> None:
        if name != self._name:
            self._name = name
            self._refresh()

    def _refresh(self) -> None:
        ctx = self.get_style_context()
        color = rgba_hex(ctx.get_color(self.get_state_flags()))
        key = (self._name, color, self.get_scale_factor())
        if key == self._last:
            return
        self._last = key
        scale = self.get_scale_factor()
        pb = render(self._name, color, self._size, scale)
        if pb is None:
            return
        try:
            surf = Gdk.cairo_surface_create_from_pixbuf(pb, scale, self.get_window())
            self.set_from_surface(surf)
        except TypeError:          # python3-gi-cairo missing: fall back to a 1x pixbuf
            self.set_from_pixbuf(render(self._name, color, self._size, 1))

    def _before_draw(self, *_):
        self._refresh()
        return False
