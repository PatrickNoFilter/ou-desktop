"""System tray: StatusNotifierWatcher + Host, items and DBusMenu rendering.

AppIndicator / StatusNotifier apps (nm-applet, blueman, ou-update-manager, ...)
register here and are shown in the panel; their menus are drawn as normal GTK menus.
"""

from __future__ import annotations

import os

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, GObject, Gtk  # noqa: E402

from . import util  # noqa: E402

WATCHER_NAME = "org.kde.StatusNotifierWatcher"
WATCHER_PATH = "/StatusNotifierWatcher"
ITEM_IFACE = "org.kde.StatusNotifierItem"
MENU_IFACE = "com.canonical.dbusmenu"

WATCHER_XML = """
<node><interface name="org.kde.StatusNotifierWatcher">
  <method name="RegisterStatusNotifierItem"><arg type="s" name="service" direction="in"/></method>
  <method name="RegisterStatusNotifierHost"><arg type="s" name="service" direction="in"/></method>
  <property name="RegisteredStatusNotifierItems" type="as" access="read"/>
  <property name="IsStatusNotifierHostRegistered" type="b" access="read"/>
  <property name="ProtocolVersion" type="i" access="read"/>
  <signal name="StatusNotifierItemRegistered"><arg type="s"/></signal>
  <signal name="StatusNotifierItemUnregistered"><arg type="s"/></signal>
  <signal name="StatusNotifierHostRegistered"/>
</interface></node>
"""


def _argb_to_pixbuf(w: int, h: int, data: bytes) -> GdkPixbuf.Pixbuf | None:
    if w <= 0 or h <= 0 or len(data) < w * h * 4:
        return None
    src = bytes(data)
    rgba = bytearray(w * h * 4)
    rgba[0::4], rgba[1::4], rgba[2::4], rgba[3::4] = src[1::4], src[2::4], src[3::4], src[0::4]
    return GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(bytes(rgba)), GdkPixbuf.Colorspace.RGB, True, 8, w, h, w * 4)


class SNIItem(GObject.Object):
    __gsignals__ = {"changed": (GObject.SignalFlags.RUN_LAST, None, ()),
                    "ready": (GObject.SignalFlags.RUN_LAST, None, ())}

    def __init__(self, conn: Gio.DBusConnection, bus_name: str, path: str):
        super().__init__()
        self.conn, self.bus_name, self.path = conn, bus_name, path
        self.key = f"{bus_name}{path}"
        self.props: dict = {}
        self.ready = False
        self._themes_added: set[str] = set()
        Gio.DBusProxy.new(conn, Gio.DBusProxyFlags.DO_NOT_LOAD_PROPERTIES, None, bus_name, path, ITEM_IFACE, None, self._on_proxy)

    def _on_proxy(self, _src, res):
        try:
            self.proxy = Gio.DBusProxy.new_finish(res)
        except GLib.Error as exc:
            util.log("tray item proxy failed:", self.key, exc.message)
            return
        self.proxy.connect("g-signal", lambda *_a: self.refresh())
        self.refresh()

    def refresh(self) -> None:
        self.conn.call(self.bus_name, self.path, "org.freedesktop.DBus.Properties", "GetAll",
                       GLib.Variant("(s)", (ITEM_IFACE,)), GLib.VariantType("(a{sv})"),
                       Gio.DBusCallFlags.NONE, 3000, None, self._on_props)

    def _on_props(self, conn, res):
        try:
            self.props = conn.call_finish(res).unpack()[0]
        except GLib.Error:
            return
        path = self.props.get("IconThemePath")
        if path and path not in self._themes_added and os.path.isdir(path):
            self._themes_added.add(path)
            Gtk.IconTheme.get_default().append_search_path(path)
        first = not self.ready
        self.ready = True
        self.emit("changed")
        if first:
            self.emit("ready")

    # -- properties ---------------------------------------------------------
    @property
    def id(self) -> str:
        return str(self.props.get("Id", ""))

    @property
    def title(self) -> str:
        return str(self.props.get("Title", "")) or self.id

    @property
    def status(self) -> str:
        return str(self.props.get("Status", "Active"))

    @property
    def icon_name(self) -> str:
        if self.status == "NeedsAttention" and self.props.get("AttentionIconName"):
            return str(self.props["AttentionIconName"])
        return str(self.props.get("IconName", ""))

    @property
    def tooltip(self) -> tuple[str, str]:
        tt = self.props.get("ToolTip")
        if tt and len(tt) >= 4:
            return str(tt[2]), str(tt[3])
        return "", ""

    @property
    def menu_path(self) -> str:
        p = self.props.get("Menu", "")
        return str(p) if p and str(p) != "/" else ""

    @property
    def item_is_menu(self) -> bool:
        return bool(self.props.get("ItemIsMenu", False))

    def pixbuf(self, size: int, scale: int = 1) -> GdkPixbuf.Pixbuf | None:
        name = self.icon_name
        theme = Gtk.IconTheme.get_default()
        px = size * scale
        if name:
            try:
                if os.path.isabs(name) and os.path.isfile(name):
                    return GdkPixbuf.Pixbuf.new_from_file_at_scale(name, px, px, True)
                info = theme.lookup_icon(name, px, Gtk.IconLookupFlags.FORCE_SIZE)
                if info:
                    return info.load_icon()
            except GLib.Error:
                pass
        pix = self.props.get("IconPixmap")
        if pix:
            best = max(pix, key=lambda p: (p[0] >= px, -abs(p[0] - px)))
            pb = _argb_to_pixbuf(best[0], best[1], best[2])
            if pb:
                return pb.scale_simple(px, px, GdkPixbuf.InterpType.BILINEAR) if pb.get_width() != px else pb
        try:
            return theme.load_icon("application-x-executable", px, Gtk.IconLookupFlags.FORCE_SIZE)
        except GLib.Error:
            return None

    # -- actions ----------------------------------------------------------------
    def _call(self, method: str, *args, on_error=None) -> None:
        def done(conn, res):
            try:
                conn.call_finish(res)
            except GLib.Error:
                if on_error is not None:
                    on_error()

        self.conn.call(self.bus_name, self.path, ITEM_IFACE, method, GLib.Variant("(ii)", args), None,
                       Gio.DBusCallFlags.NONE, 2000, None, done)

    @staticmethod
    def _ignore(conn, res):
        try:
            conn.call_finish(res)
        except GLib.Error:
            pass

    def activate(self, x=0, y=0, on_error=None):
        # Not every StatusNotifierItem implements Activate (libappindicator
        # items only expose a menu).  The caller can supply a fallback.
        self._call("Activate", x, y, on_error=on_error)

    def secondary_activate(self, x=0, y=0):
        self._call("SecondaryActivate", x, y)

    def scroll(self, delta: int, orientation: str = "vertical"):
        self.conn.call(self.bus_name, self.path, ITEM_IFACE, "Scroll", GLib.Variant("(is)", (delta, orientation)), None,
                       Gio.DBusCallFlags.NONE, 1000, None, self._ignore)

    # -- dbusmenu -----------------------------------------------------------------
    def fetch_layout(self, callback) -> None:
        """callback(children | None): children = [(id, props, [children...]), ...]"""
        if not self.menu_path:
            callback(None)
            return
        def done(conn, res):
            try:
                _rev, (_i, _p, kids) = conn.call_finish(res).unpack()
            except (GLib.Error, ValueError):
                callback(None)
                return
            callback(kids)
        self.conn.call(self.bus_name, self.menu_path, MENU_IFACE, "GetLayout",
                       GLib.Variant("(iias)", (0, -1, [])), GLib.VariantType("(u(ia{sv}av))"),
                       Gio.DBusCallFlags.NONE, 3000, None, done)

    def menu_event(self, item_id: int, event: str = "clicked") -> None:
        self.conn.call(self.bus_name, self.menu_path, MENU_IFACE, "Event",
                       GLib.Variant("(isvu)", (item_id, event, GLib.Variant("i", 0), int(Gdk.CURRENT_TIME))), None,
                       Gio.DBusCallFlags.NONE, 3000, None, self._ignore)

    def about_to_show(self, item_id: int = 0, then=None) -> None:
        def done(conn, res):
            self._ignore(conn, res)
            if then:
                then()
        self.conn.call(self.bus_name, self.menu_path, MENU_IFACE, "AboutToShow", GLib.Variant("(i)", (item_id,)), None,
                       Gio.DBusCallFlags.NONE, 2000, None, done)

    def build_menu(self, kids) -> Gtk.Menu:
        menu = Gtk.Menu()
        menu.get_style_context().add_class("ou-menu")
        self._fill(menu, kids)
        menu.show_all()
        return menu

    def _fill(self, menu: Gtk.Menu, kids) -> None:
        for cid, props, sub in kids:
            if not props.get("visible", True):
                continue
            if props.get("type") == "separator":
                menu.append(Gtk.SeparatorMenuItem())
                continue
            label = str(props.get("label", ""))
            ttype = props.get("toggle-type", "")
            if ttype in ("checkmark", "radio"):
                mi = Gtk.CheckMenuItem.new_with_mnemonic(label)
                mi.set_draw_as_radio(ttype == "radio")
                mi.set_active(props.get("toggle-state", 0) == 1)
            else:
                mi = Gtk.MenuItem.new_with_mnemonic(label)
            mi.set_sensitive(bool(props.get("enabled", True)))
            if props.get("children-display") == "submenu" or sub:
                sm = Gtk.Menu()
                sm.get_style_context().add_class("ou-menu")
                self._fill(sm, sub)
                mi.set_submenu(sm)
            else:
                mi.connect("activate", lambda _w, i=cid: self.menu_event(i))
            menu.append(mi)

    def find_menu_id(self, kids, needle: str):
        for cid, props, sub in kids:
            if needle.lower() in str(props.get("label", "")).replace("_", "").lower() and props.get("enabled", True):
                return cid
            found = self.find_menu_id(sub, needle) if sub else None
            if found is not None:
                return found
        return None

    def find_launch_id(self, kids):
        """First enabled top-level Open/Show/Restore entry, if there is one."""
        words = ("open", "show", "restore", "activate", "launch")
        for cid, props, sub in kids:
            if not props.get("visible", True) or not props.get("enabled", True):
                continue
            if props.get("type") == "separator" or props.get("children-display") == "submenu" or sub:
                continue
            label = str(props.get("label", "")).replace("_", "").strip().casefold()
            if any(label == w or label.startswith(w + " ") for w in words):
                return cid
        return None

    def popup_menu(self, widget: Gtk.Widget, event=None, up: bool = False, kids=None) -> None:
        # The menu is shown from an async dbusmenu callback, after the button
        # handler has returned.  GDK frees the original event at that point, so
        # keep a copy instead of a dangling pointer (passing the original
        # segfaults inside gtk_menu_popup_at_widget).
        event = event.copy() if event is not None else None
        def have_layout(kids):
            if not kids:
                self.activate()
                return
            menu = self.build_menu(kids)
            menu.attach_to_widget(widget, None)
            util.hold_menu(widget, menu)
            anchor, own = ((Gdk.Gravity.NORTH_WEST, Gdk.Gravity.SOUTH_WEST) if up else
                           (Gdk.Gravity.SOUTH_WEST, Gdk.Gravity.NORTH_WEST))
            menu.popup_at_widget(widget, anchor, own, event)
        if kids is not None:
            have_layout(kids)
        else:
            self.about_to_show(0, then=lambda: self.fetch_layout(have_layout))

    def open_from_menu(self, widget: Gtk.Widget, event=None, up: bool = False) -> None:
        """Left-click fallback for AppIndicator items without Activate.

        libayatana-appindicator only exports a menu, not Activate.  Run its
        Open/Show entry directly instead of making the user pick it from the
        menu; if there is no such entry, show the menu as before.
        """
        if not self.menu_path:
            self.activate()
            return

        def have(kids):
            cid = self.find_launch_id(kids or [])
            if cid is None:
                self.popup_menu(widget, event, up, kids=kids or [])
            else:
                self.menu_event(cid)

        self.about_to_show(0, then=lambda: self.fetch_layout(have))

    def run_menu_entry(self, needle: str) -> None:
        """Click the first enabled menu entry whose label contains `needle`."""
        def have(kids):
            cid = self.find_menu_id(kids or [], needle)
            if cid is not None:
                self.menu_event(cid)
        self.fetch_layout(have)


class StatusNotifier(GObject.Object):
    """Owns the StatusNotifierWatcher and tracks every registered item."""

    __gsignals__ = {"item-added": (GObject.SignalFlags.RUN_LAST, None, (object,)),
                    "item-removed": (GObject.SignalFlags.RUN_LAST, None, (object,)),
                    "item-changed": (GObject.SignalFlags.RUN_LAST, None, (object,))}

    def __init__(self):
        super().__init__()
        self.items: dict[str, SNIItem] = {}
        self._conn: Gio.DBusConnection | None = None
        self._watches: dict[str, int] = {}
        self._node = Gio.DBusNodeInfo.new_for_xml(WATCHER_XML)

    def start(self) -> None:
        flags = Gio.BusNameOwnerFlags.ALLOW_REPLACEMENT | Gio.BusNameOwnerFlags.REPLACE
        Gio.bus_own_name(Gio.BusType.SESSION, WATCHER_NAME, flags, self._on_bus, self._on_name, self._on_lost)
        Gio.bus_own_name(Gio.BusType.SESSION, f"org.kde.StatusNotifierHost-{os.getpid()}-1",
                         Gio.BusNameOwnerFlags.NONE, None, None, None)

    def _on_bus(self, conn, _name):
        self._conn = conn
        conn.register_object(WATCHER_PATH, self._node.interfaces[0], self._on_call, self._on_get, None)

    def _on_name(self, conn, _name):
        util.log("tray watcher active")
        conn.emit_signal(None, WATCHER_PATH, WATCHER_NAME, "StatusNotifierHostRegistered", None)

    def _on_lost(self, _conn, _name):
        util.log("another StatusNotifierWatcher owns the bus; tray disabled")

    def _on_get(self, _conn, _sender, _path, _iface, prop):
        if prop == "RegisteredStatusNotifierItems":
            return GLib.Variant("as", list(self.items))
        if prop == "IsStatusNotifierHostRegistered":
            return GLib.Variant("b", True)
        if prop == "ProtocolVersion":
            return GLib.Variant("i", 0)
        return None

    def _on_call(self, conn, sender, _path, _iface, method, params, inv):
        if method == "RegisterStatusNotifierItem":
            service = params.unpack()[0]
            if service.startswith("/"):
                bus, path = sender, service
            elif "/" in service:
                bus, _, rest = service.partition("/")
                path = "/" + rest
            else:
                bus, path = service, "/StatusNotifierItem"
            self._add(conn, bus, path)
            inv.return_value(None)
        elif method == "RegisterStatusNotifierHost":
            inv.return_value(None)
        else:
            inv.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)

    def _add(self, conn, bus: str, path: str) -> None:
        key = f"{bus}{path}"
        if key in self.items:
            return
        item = SNIItem(conn, bus, path)
        self.items[key] = item
        item.connect("ready", lambda it: self.emit("item-added", it))
        item.connect("changed", lambda it: it.ready and self.emit("item-changed", it))
        conn.emit_signal(None, WATCHER_PATH, WATCHER_NAME, "StatusNotifierItemRegistered", GLib.Variant("(s)", (key,)))
        if bus not in self._watches:
            self._watches[bus] = Gio.bus_watch_name_on_connection(
                conn, bus, Gio.BusNameWatcherFlags.NONE, None, lambda c, n, b=bus: self._vanished(b))

    def _vanished(self, bus: str) -> None:
        for key, item in list(self.items.items()):
            if item.bus_name == bus:
                del self.items[key]
                self.emit("item-removed", item)
                if self._conn:
                    self._conn.emit_signal(None, WATCHER_PATH, WATCHER_NAME, "StatusNotifierItemUnregistered",
                                           GLib.Variant("(s)", (key,)))
        wid = self._watches.pop(bus, None)
        if wid and self._conn:
            Gio.bus_unwatch_name(wid)

    def find(self, item_id: str) -> SNIItem | None:
        return next((i for i in self.items.values() if i.id == item_id and i.ready), None)
