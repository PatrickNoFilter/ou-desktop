"""Small helpers to build settings rows bound to the shared Config."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402


class Page(Gtk.ScrolledWindow):
    def __init__(self, title: str, subtitle: str = ""):
        super().__init__()
        self.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.box.set_border_width(24)
        self.box.set_halign(Gtk.Align.FILL)
        clamp = Gtk.Box()
        clamp.pack_start(self.box, True, True, 0)
        self.add(clamp)
        h = Gtk.Label(xalign=0)
        h.set_markup(f"<span size='x-large' weight='bold'>{GLib.markup_escape_text(title)}</span>")
        self.box.pack_start(h, False, False, 0)
        if subtitle:
            s = Gtk.Label(label=subtitle, xalign=0)
            s.get_style_context().add_class("dim-label")
            s.set_line_wrap(True)
            self.box.pack_start(s, False, False, 0)

    def section(self, title: str = "") -> "Section":
        sec = Section(title)
        self.box.pack_start(sec, False, False, 0)
        return sec


class Section(Gtk.Box):
    def __init__(self, title: str):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        if title:
            l = Gtk.Label(xalign=0)
            l.set_markup(f"<b>{GLib.markup_escape_text(title)}</b>")
            self.pack_start(l, False, False, 0)
        self.frame = Gtk.Frame()
        self.frame.set_shadow_type(Gtk.ShadowType.IN)
        self.list = Gtk.ListBox()
        self.list.set_selection_mode(Gtk.SelectionMode.NONE)
        self.frame.add(self.list)
        self.pack_start(self.frame, False, False, 0)

    def row(self, label: str, widget: Gtk.Widget | None = None, desc: str = "") -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow()
        row.set_activatable(False)
        box = Gtk.Box(spacing=12)
        box.set_border_width(10)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        l = Gtk.Label(label=label, xalign=0)
        col.pack_start(l, False, False, 0)
        if desc:
            d = Gtk.Label(label=desc, xalign=0)
            d.get_style_context().add_class("dim-label")
            d.set_line_wrap(True)
            d.set_max_width_chars(60)
            col.pack_start(d, False, False, 0)
        box.pack_start(col, True, True, 0)
        if widget is not None:
            widget.set_valign(Gtk.Align.CENTER)
            box.pack_end(widget, False, False, 0)
        row.add(box)
        self.list.add(row)
        row.show_all()
        return row

    def add_widget(self, widget: Gtk.Widget):
        row = Gtk.ListBoxRow()
        row.set_activatable(False)
        widget.set_margin_start(10)
        widget.set_margin_end(10)
        widget.set_margin_top(10)
        widget.set_margin_bottom(10)
        row.add(widget)
        self.list.add(row)
        row.show_all()


def switch(cfg, path: str, default=False) -> Gtk.Switch:
    sw = Gtk.Switch()
    sw.set_active(bool(cfg.get(path, default)))
    sw.connect("notify::active", lambda w, _p: cfg.set(path, w.get_active()))
    return sw


def combo(cfg, path: str, options: list[tuple[str, str]], default=None, convert=None) -> Gtk.ComboBoxText:
    cb = Gtk.ComboBoxText()
    cur = cfg.get(path, default)
    for value, label in options:
        cb.append(str(value), label)
    if not cb.set_active_id(str(cur)):
        cb.set_active(0)
    cb.connect("changed", lambda w: cfg.set(path, (convert or str)(w.get_active_id())) if w.get_active_id() is not None else None)
    return cb


def scale(cfg, path: str, lo: float, hi: float, step: float, default, digits=0, width=220) -> Gtk.Scale:
    s = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lo, hi, step)
    s.set_value(float(cfg.get(path, default)))
    s.set_digits(digits)
    s.set_value_pos(Gtk.PositionType.RIGHT)
    s.set_size_request(width, -1)
    last = {"v": None}
    def changed(w):
        v = w.get_value()
        v = round(v, digits) if digits else int(round(v))
        cfg.set(path, v)
    s.connect("value-changed", changed)
    return s


def entry(cfg, path: str, default="", width=24) -> Gtk.Entry:
    e = Gtk.Entry()
    e.set_text(str(cfg.get(path, default)))
    e.set_width_chars(width)
    e.connect("changed", lambda w: cfg.set(path, w.get_text()))
    return e


def info_button(label: str, cb) -> Gtk.Button:
    b = Gtk.Button(label=label)
    b.connect("clicked", lambda *_: cb())
    return b


def reorder_list(cfg, path: str, labels: dict[str, str], allowed: list[str] | None = None, checkboxes: bool = False,
                 all_ids: list[str] | None = None) -> Gtk.Widget:
    """A list whose order can be changed with ▲/▼.  With checkboxes the list shows every id in
    all_ids and the config stores only the enabled ones, in order."""
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
    state = {"order": list(all_ids or cfg.get(path, [])) if checkboxes else list(cfg.get(path, []))}
    if checkboxes:
        enabled = list(cfg.get(path, []))
        state["order"] = enabled + [i for i in all_ids if i not in enabled]
        state["on"] = set(enabled)

    def save():
        if checkboxes:
            cfg.set(path, [i for i in state["order"] if i in state["on"]])
        else:
            cfg.set(path, list(state["order"]))

    def build():
        for c in box.get_children():
            c.destroy()
        for i, ident in enumerate(state["order"]):
            row = Gtk.Box(spacing=8)
            if checkboxes:
                cb = Gtk.CheckButton()
                cb.set_active(ident in state["on"])
                def toggled(w, ident=ident):
                    (state["on"].add if w.get_active() else state["on"].discard)(ident)
                    save()
                cb.connect("toggled", toggled)
                row.pack_start(cb, False, False, 0)
            row.pack_start(Gtk.Label(label=labels.get(ident, ident), xalign=0), True, True, 0)
            up = Gtk.Button.new_from_icon_name("go-up-symbolic", Gtk.IconSize.BUTTON)
            dn = Gtk.Button.new_from_icon_name("go-down-symbolic", Gtk.IconSize.BUTTON)
            for b in (up, dn):
                b.set_relief(Gtk.ReliefStyle.NONE)
            up.set_sensitive(i > 0)
            dn.set_sensitive(i < len(state["order"]) - 1)
            def move(_b, i=i, d=0):
                o = state["order"]
                o[i], o[i + d] = o[i + d], o[i]
                save()
                build()
            up.connect("clicked", lambda b, i=i: move(b, i, -1))
            dn.connect("clicked", lambda b, i=i: move(b, i, 1))
            row.pack_end(dn, False, False, 0)
            row.pack_end(up, False, False, 0)
            if not checkboxes:
                rm = Gtk.Button.new_from_icon_name("list-remove-symbolic", Gtk.IconSize.BUTTON)
                rm.set_relief(Gtk.ReliefStyle.NONE)
                def remove(_b, i=i):
                    state["order"].pop(i)
                    save()
                    build()
                rm.connect("clicked", remove)
                row.pack_end(rm, False, False, 0)
            box.pack_start(row, False, False, 0)
        box.show_all()

    box.add_item = lambda ident: (state["order"].append(ident), save(), build()) if ident not in state["order"] else None
    build()
    return box
