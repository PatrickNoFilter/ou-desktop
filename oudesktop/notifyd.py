"""org.freedesktop.Notifications server + notification history."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gio, GLib, GObject, GdkPixbuf  # noqa: E402

from . import util  # noqa: E402

BUS_NAME = "org.freedesktop.Notifications"
OBJ_PATH = "/org/freedesktop/Notifications"

XML = """
<node>
  <interface name="org.freedesktop.Notifications">
    <method name="GetCapabilities"><arg direction="out" name="capabilities" type="as"/></method>
    <method name="Notify">
      <arg direction="in" name="app_name" type="s"/><arg direction="in" name="replaces_id" type="u"/>
      <arg direction="in" name="app_icon" type="s"/><arg direction="in" name="summary" type="s"/>
      <arg direction="in" name="body" type="s"/><arg direction="in" name="actions" type="as"/>
      <arg direction="in" name="hints" type="a{sv}"/><arg direction="in" name="expire_timeout" type="i"/>
      <arg direction="out" name="id" type="u"/>
    </method>
    <method name="CloseNotification"><arg direction="in" name="id" type="u"/></method>
    <method name="GetServerInformation">
      <arg direction="out" name="name" type="s"/><arg direction="out" name="vendor" type="s"/>
      <arg direction="out" name="version" type="s"/><arg direction="out" name="spec_version" type="s"/>
    </method>
    <signal name="NotificationClosed"><arg name="id" type="u"/><arg name="reason" type="u"/></signal>
    <signal name="ActionInvoked"><arg name="id" type="u"/><arg name="action_key" type="s"/></signal>
  </interface>
</node>
"""

REASON_EXPIRED, REASON_DISMISSED, REASON_CLOSED, REASON_UNDEFINED = 1, 2, 3, 4
_ALLOWED = re.compile(r"</?(b|i|u|a)(\s+href=\"[^\"]*\")?\s*>", re.I)


def sanitize_markup(text: str) -> str:
    """Notification bodies may carry a small HTML subset.  Keep <b><i><u><a>, drop the
    rest, and escape everything else so Pango never rejects the string."""
    text = re.sub(r"<br\s*/?>", "\n", text or "", flags=re.I)
    text = re.sub(r"<img[^>]*>", "", text, flags=re.I)
    out, pos = [], 0
    for m in _ALLOWED.finditer(text):
        out.append(GLib.markup_escape_text(_unescape(re.sub(r"<[^>]+>", "", text[pos:m.start()]))))
        out.append(m.group(0))
        pos = m.end()
    out.append(GLib.markup_escape_text(_unescape(re.sub(r"<[^>]+>", "", text[pos:]))))
    result = "".join(out)
    for tag in ("b", "i", "u", "a"):        # balance tags
        opened = len(re.findall(rf"<{tag}[\s>]", result, flags=re.I))
        closed = len(re.findall(rf"</{tag}>", result, flags=re.I))
        if opened != closed:
            result = re.sub(rf"</?{tag}(\s[^>]*)?>", "", result, flags=re.I)
    return result.strip()


def _unescape(s: str) -> str:
    return (s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')
             .replace("&apos;", "'").replace("&amp;", "&"))


@dataclass
class Notification:
    id: int
    app: str
    icon: str
    summary: str
    body: str
    actions: list = field(default_factory=list)      # [(key, label)]
    urgency: int = 1                                  # 0 low, 1 normal, 2 critical
    timeout: int = -1                                 # ms; -1 server default, 0 never
    time: float = field(default_factory=time.time)
    image: GdkPixbuf.Pixbuf | None = None
    transient: bool = False
    desktop_entry: str = ""
    popup: bool = True                                # still shown as a heads-up toast


class NotificationCenter(GObject.Object):
    __gsignals__ = {
        "added": (GObject.SignalFlags.RUN_LAST, None, (object,)),       # new/updated -> show toast
        "popup-closed": (GObject.SignalFlags.RUN_LAST, None, (int,)),   # toast should go away
        "removed": (GObject.SignalFlags.RUN_LAST, None, (int,)),        # gone from history
        "changed": (GObject.SignalFlags.RUN_LAST, None, ()),
    }

    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        self.items: list[Notification] = []     # newest first
        self._next_id = 1
        self._conn = None
        self.owned = False
        cfg.connect("changed", lambda _c, s: s == "notifications" and self.emit("changed"))

    # -- D-Bus ------------------------------------------------------------
    def own_name(self) -> None:
        flags = Gio.BusNameOwnerFlags.REPLACE | Gio.BusNameOwnerFlags.ALLOW_REPLACEMENT
        self._node = Gio.DBusNodeInfo.new_for_xml(XML)
        Gio.bus_own_name(Gio.BusType.SESSION, BUS_NAME, flags, self._on_bus, self._on_acquired, self._on_lost)

    def _on_bus(self, conn, _name):
        self._conn = conn
        conn.register_object(OBJ_PATH, self._node.interfaces[0], self._on_call, None, None)

    def _on_acquired(self, _conn, _name):
        self.owned = True
        util.log("notification daemon active")

    def _on_lost(self, _conn, _name):
        self.owned = False
        util.log("could not own org.freedesktop.Notifications (another daemon running?)")

    def _on_call(self, _conn, sender, _path, _iface, method, params, inv):
        if method == "GetCapabilities":
            inv.return_value(GLib.Variant("(as)", ([
                "body", "body-markup", "body-hyperlinks", "actions", "icon-static", "persistence"],)))
        elif method == "GetServerInformation":
            inv.return_value(GLib.Variant("(ssss)", ("OU Shell", "OU Linux", "0.1", "1.2")))
        elif method == "CloseNotification":
            nid = params.unpack()[0]
            self.close(nid, REASON_CLOSED)
            inv.return_value(None)
        elif method == "Notify":
            app, rid, icon, summary, body, actions, hints, timeout = params.unpack()
            nid = self.notify(app, rid, icon, summary, body, actions, hints, timeout)
            inv.return_value(GLib.Variant("(u)", (nid,)))
        else:
            inv.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)

    def _signal(self, name: str, fmt: str, *args) -> None:
        if self._conn:
            self._conn.emit_signal(None, OBJ_PATH, BUS_NAME, name, GLib.Variant(fmt, args))

    # -- core ---------------------------------------------------------------
    def notify(self, app, replaces_id, icon, summary, body, actions, hints, timeout) -> int:
        pairs = [(actions[i], actions[i + 1]) for i in range(0, len(actions) - 1, 2)]
        urgency = int(hints.get("urgency", 1)) if isinstance(hints.get("urgency", 1), int) else 1
        image = self._image_from_hints(hints)
        n = Notification(0, app or "Application", icon or "", summary or "", sanitize_markup(body), pairs, urgency, timeout,
                         image=image, transient=bool(hints.get("transient", False)),
                         desktop_entry=str(hints.get("desktop-entry", "")))
        if not n.icon and hints.get("image-path"):
            n.icon = str(hints["image-path"])
        replaced = None
        if replaces_id:
            for i, old in enumerate(self.items):
                if old.id == replaces_id:
                    replaced = i
                    break
        if replaced is not None:
            n.id = replaces_id
            self.items.pop(replaced)
        else:
            n.id = self._next_id
            self._next_id += 1
        self.items.insert(0, n)
        limit = int(self.cfg.get("notifications.max_history", 60))
        for old in self.items[limit:]:
            self.emit("removed", old.id)
        del self.items[limit:]
        silent = self.dnd and n.urgency < 2
        n.popup = self.cfg.get("notifications.popups", True) and not silent
        if n.transient and silent:
            self.items.remove(n)
        self.emit("added", n)
        self.emit("changed")
        return n.id

    @staticmethod
    def _image_from_hints(hints):
        for key in ("image-data", "image_data", "icon_data"):
            val = hints.get(key)
            if val and len(val) >= 7:
                w, h, stride, alpha, bps, _ch, data = val[:7]
                try:
                    return GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(bytes(data)), GdkPixbuf.Colorspace.RGB,
                                                           bool(alpha), bps, w, h, stride)
                except (GLib.Error, TypeError, ValueError):
                    return None
        return None

    @property
    def dnd(self) -> bool:
        return bool(self.cfg.get("notifications.dnd", False))

    def set_dnd(self, on: bool) -> None:
        self.cfg.set("notifications.dnd", bool(on))
        if on:
            for n in self.items:
                if n.popup and n.urgency < 2:
                    n.popup = False
                    self.emit("popup-closed", n.id)
        self.emit("changed")

    def get(self, nid: int):
        return next((n for n in self.items if n.id == nid), None)

    def popup_expired(self, nid: int) -> None:
        n = self.get(nid)
        if n and n.popup:
            n.popup = False
            self.emit("popup-closed", nid)
            self._signal("NotificationClosed", "(uu)", nid, REASON_EXPIRED)
            if n.transient:
                self.items.remove(n)
                self.emit("removed", nid)
            self.emit("changed")

    def close(self, nid: int, reason: int = REASON_DISMISSED) -> None:
        n = self.get(nid)
        if not n:
            return
        self.items.remove(n)
        was_popup, n.popup = n.popup, False
        self.emit("popup-closed", nid)
        self.emit("removed", nid)
        if was_popup or reason != REASON_EXPIRED:
            self._signal("NotificationClosed", "(uu)", nid, reason)
        self.emit("changed")

    def invoke(self, nid: int, key: str) -> None:
        self._signal("ActionInvoked", "(us)", nid, key)
        n = self.get(nid)
        if n and not n.transient:
            self.close(nid, REASON_DISMISSED)
        elif n:
            self.close(nid, REASON_DISMISSED)

    def clear_all(self) -> None:
        for n in list(self.items):
            self.close(n.id, REASON_DISMISSED)

    @property
    def count(self) -> int:
        return len(self.items)
