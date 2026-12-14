"""Tile the windows of the current workspace into columns, rows or a grid.

  ou-tile auto|2|3|4|rows-2|rows-3|grid-2x2|grid-3x2|grid-4x2
  ou-tile CxR            columns and rows given explicitly
  ou-tile restore        put the windows back where they were before tiling
  ou-tile status         print the layout of this workspace as JSON

Only the windows of the active workspace on one monitor are tiled; the
topmost ones fill the layout in reading order, the rest go into the cell
under their middle, behind them.  Maximised and fullscreen windows are
restored first.  The geometry a window had before the first tiling is kept
until `restore`, so tiling twice does not lose the original positions.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time
from collections import namedtuple

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
gi.require_version("Wnck", "3.0")
from gi.repository import Gdk, GLib, Gtk, Wnck  # noqa: E402

from . import util  # noqa: E402
from .config import Config  # noqa: E402

Area = namedtuple("Area", "x y width height")

LAYOUTS = [("auto", "Automatic"), ("2", "Two columns"), ("3", "Three columns"), ("4", "Four columns"),
           ("rows-2", "Two rows"), ("rows-3", "Three rows"), ("grid-2x2", "Grid 2 × 2"),
           ("grid-3x2", "Grid 3 × 2"), ("grid-4x2", "Grid 4 × 2")]

GEOMETRY_MASK = (Wnck.WindowMoveResizeMask.X | Wnck.WindowMoveResizeMask.Y
                 | Wnck.WindowMoveResizeMask.WIDTH | Wnck.WindowMoveResizeMask.HEIGHT)

_RUNTIME = os.environ.get("XDG_RUNTIME_DIR") or os.path.expanduser("~/.cache")
STATE_DIR = os.path.join(_RUNTIME, "ou-desktop")
STATE_FILE = os.path.join(STATE_DIR, "tiling.json")


# -- configuration ---------------------------------------------------------------------------
def _config() -> Config:
    return Config(watch=False)


def gap_for(cfg) -> int:
    return max(0, int(cfg.get("tiling.gap", 8)))


def workspace_layout(cfg, number: int) -> str:
    """The layout a workspace uses for "auto"; "auto" when it has no preference."""
    layouts = cfg.get("tiling.workspaces", {}) or {}
    return str(layouts.get(str(number)) or "auto")


def set_workspace_layout(cfg, number: int, spec: str) -> None:
    """Remember a workspace's own layout; "auto" removes the preference."""
    layouts = dict(cfg.get("tiling.workspaces", {}) or {})
    if spec in ("", "auto"):
        layouts.pop(str(number), None)
    else:
        layouts[str(number)] = spec
    cfg.set("tiling.workspaces", layouts)


def layout_label(spec: str) -> str:
    return dict(LAYOUTS).get(spec, spec)


def columns_for(monitor, cfg) -> int:
    """Columns "automatic" uses: more on a wide screen."""
    wide = monitor.get_geometry().width >= int(cfg.get("tiling.wide_min_width", 2560))
    columns = int(cfg.get("tiling.wide_columns" if wide else "tiling.normal_columns", 3 if wide else 2))
    return min(max(columns, 1), 6)


def _try_quad(area: Area, gap: int, windows) -> tuple[int, int] | None:
    """Try a 2x2 quad; return (2, 2) if all windows fit, else None."""
    widest, tallest = window_minimum(windows)
    cols, rows = fit_cells(area, 2, 2, gap, widest, tallest, len(windows))
    return (2, 2) if (cols, rows) == (2, 2) else None


def resolve(spec: str, monitor, cfg) -> tuple[int, int]:
    """Turn a layout name into (columns, rows)."""
    spec = (spec or "auto").strip().lower()
    if spec == "auto":
        return columns_for(monitor, cfg), 1
    match = re.fullmatch(r"grid-(\d+)x(\d+)", spec) or re.fullmatch(r"(\d+)x(\d+)", spec)
    if match:
        return (_clamp(match.group(1)), _clamp(match.group(2)))
    match = re.fullmatch(r"rows-(\d+)", spec)
    if match:
        return 1, _clamp(match.group(1))
    match = re.fullmatch(r"(\d+)", spec)
    if match:
        return _clamp(match.group(1)), 1
    raise ValueError(f"unknown layout: {spec}")


def _clamp(value) -> int:
    return min(max(int(value), 1), 6)


# -- geometry --------------------------------------------------------------------------------
def usable(monitor) -> Area:
    """Monitor area the window manager keeps free for windows.

    Only _NET_WORKAREA is used: a dock in intellihide or autohide mode does not
    reserve screen space, so subtracting every DOCK window (as the XFCE plugin
    does) would wrongly shrink the grid under a hidden dock.
    """
    geo, wa = monitor.get_geometry(), monitor.get_workarea()
    x, y = max(geo.x, wa.x), max(geo.y, wa.y)
    right = min(geo.x + geo.width, wa.x + wa.width)
    bottom = min(geo.y + geo.height, wa.y + wa.height)
    if right - x < 80 or bottom - y < 80:      # workarea not reported yet
        return Area(geo.x, geo.y, geo.width, geo.height)
    return Area(x, y, right - x, bottom - y)


def split(start: int, length: int, count: int, gap: int) -> list[tuple[int, int]]:
    """(offset, size) of count spans across length, with a gap between and around."""
    size = (length - gap * (count + 1)) // count
    spans = []
    for i in range(count):
        pos = start + gap + i * (size + gap)
        spans.append((pos, size if i < count - 1 else max(start + length - gap - pos, 1)))
    return spans


def cell_box(area: Area, columns: int, rows: int, col: int, row: int, gap: int) -> Area:
    x, width = split(area.x, area.width, columns, gap)[col]
    y, height = split(area.y, area.height, rows, gap)[row]
    return Area(x, y, width, height)


def cell_at(area: Area, columns: int, rows: int, x: float, y: float) -> tuple[int, int]:
    """(col, row) of the cell under the point x, y."""
    col = min(max(int((x - area.x) * columns // max(area.width, 1)), 0), columns - 1)
    row = min(max(int((y - area.y) * rows // max(area.height, 1)), 0), rows - 1)
    return col, row


def layout_cells(area: Area, columns: int, rows: int, gap: int) -> list[Area]:
    return [cell_box(area, columns, rows, col, row, gap)
            for row in range(rows) for col in range(columns)]


def fit_cells(area: Area, columns: int, rows: int, gap: int,
              widest: int, tallest: int, count: int = 0) -> tuple[int, int]:
    """The grid every window can actually fit in, with room for all of them.

    A window cannot be made narrower than the minimum size it asks for, so four
    columns on a 1920 px screen (470 px cells) would leave a 640 px window
    overlapping its neighbour: fewer columns are used instead.  If the windows
    outnumber the cells, rows are added so each one gets a cell of its own.
    """
    while columns > 1 and split(area.x, area.width, columns, gap)[0][1] < widest:
        columns -= 1
    if count > columns * rows:
        rows = -(-count // columns)                      # ceiling division
    while rows > 1 and split(area.y, area.height, rows, gap)[0][1] < tallest:
        rows -= 1
    return columns, rows


# -- windows ---------------------------------------------------------------------------------
def screen() -> Wnck.Screen:
    Wnck.set_client_type(Wnck.ClientType.PAGER)
    scr = Wnck.Screen.get_default()
    scr.force_update()
    return scr


def monitor_under_pointer() -> Gdk.Monitor | None:
    display = Gdk.Display.get_default()
    if display is None:
        return None
    _seat, x, y = display.get_default_seat().get_pointer().get_position()
    return display.get_monitor_at_point(int(x), int(y)) or display.get_primary_monitor()


def monitor_key(monitor) -> str:
    """Stable name for a monitor, so layouts survive a resolution change."""
    display = Gdk.Display.get_default()
    for i in range(display.get_n_monitors()):
        if display.get_monitor(i) == monitor:
            model = (monitor.get_model() or "").strip()
            return f"{model}@{i}" if model else f"monitor@{i}"
    geo = monitor.get_geometry()
    return f"{geo.x},{geo.y}"


def center(w) -> tuple[float, float]:
    x, y, width, height = w.get_geometry()
    return x + width / 2, y + height / 2


def tileable(w) -> bool:
    if (w.get_window_type() != Wnck.WindowType.NORMAL or w.is_skip_tasklist()
            or w.is_minimized() or w.get_transient() is not None):
        return False
    # xfwm4 drops RESIZE from the allowed actions of a maximised window, and a
    # maximised window is exactly what people tile: it is unmaximised first.
    return (bool(w.get_actions() & Wnck.WindowActions.RESIZE)
            or w.is_maximized() or w.is_maximized_horizontally() or w.is_maximized_vertically())


def candidates(scr, monitor) -> list:
    """Tileable windows of the active workspace on this monitor, topmost first."""
    workspace, key = scr.get_active_workspace(), monitor_key(monitor)
    display = Gdk.Display.get_default()
    found = []
    for w in reversed(scr.get_windows_stacked()):
        if not tileable(w):
            continue
        if workspace is not None and not w.is_on_workspace(workspace):
            continue
        cx, cy = center(w)
        if monitor_key(display.get_monitor_at_point(int(cx), int(cy))) != key:
            continue
        found.append(w)
    return found


def frame_extra(w) -> tuple[int, int]:
    """Width and height the window manager adds around the client area."""
    _fx, _fy, fw, fh = w.get_geometry()
    _cx, _cy, cw, ch = w.get_client_window_geometry()
    return max(fw - cw, 0), max(fh - ch, 0)


def minimum_size(w) -> tuple[int, int]:
    """Smallest client size the window accepts, from WM_NORMAL_HINTS; (0, 0) if it does not say."""
    proc = util.run(["xprop", "-id", hex(w.get_xid()), "WM_NORMAL_HINTS"])
    if proc.returncode != 0:
        return 0, 0
    match = re.search(r"minimum size:\s*(\d+)\s*by\s*(\d+)", proc.stdout)
    return (int(match.group(1)), int(match.group(2))) if match else (0, 0)


def window_minimum(windows) -> tuple[int, int]:
    """Widest and tallest frame among the windows, so the grid fits all of them."""
    widest = tallest = 0
    for w in windows:
        (min_w, min_h), (extra_w, extra_h) = minimum_size(w), frame_extra(w)
        widest, tallest = max(widest, min_w + extra_w), max(tallest, min_h + extra_h)
    return widest, tallest


def unmaximize(windows) -> None:
    changed = False
    for w in windows:
        if w.is_maximized() or w.is_maximized_horizontally() or w.is_maximized_vertically():
            w.unmaximize()
            changed = True
        if w.is_fullscreen():
            w.set_fullscreen(False)
            changed = True
    if changed:
        pump(0.3)


def pump(seconds: float = 0.0) -> None:
    """Let Wnck process pending X events, optionally for a while.

    Safe here because ou-tile is a short-lived process of its own; the shell
    never re-enters its main loop this way.
    """
    context = GLib.MainContext.default()
    end = time.monotonic() + seconds
    while True:
        while context.pending():
            context.iteration(False)
        if time.monotonic() >= end:
            return
        time.sleep(0.01)


def place(targets) -> None:
    """Move each (window, Area) so the window's frame fills that box.

    Window managers differ in how they apply frame borders to move requests, so
    after the first attempt measure where each frame landed and correct once.
    """
    requests = []
    for w, box in targets:
        dw, dh = frame_extra(w)
        req = [box.x, box.y, max(box.width - dw, 1), max(box.height - dh, 1)]
        w.set_geometry(Wnck.WindowGravity.NORTHWEST, GEOMETRY_MASK, *req)
        requests.append(req)
    pump(0.3)
    for (w, box), req in zip(targets, requests):
        ax, ay, aw, ah = w.get_geometry()
        if (ax, ay, aw, ah) != tuple(box):
            w.set_geometry(Wnck.WindowGravity.NORTHWEST, GEOMETRY_MASK,
                           req[0] + box.x - ax, req[1] + box.y - ay,
                           max(req[2] + box.width - aw, 1), max(req[3] + box.height - ah, 1))


# -- state -----------------------------------------------------------------------------------
def _empty_state() -> dict:
    return {"version": 1, "layouts": {}, "saved": {}}


def load_state() -> dict:
    try:
        with open(STATE_FILE, encoding="utf-8") as fh:
            state = json.load(fh)
    except (OSError, ValueError):
        return _empty_state()
    if not isinstance(state, dict):
        return _empty_state()
    for key, default in _empty_state().items():
        state.setdefault(key, default)
    return state


def save_state(state: dict) -> None:
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        tmp = STATE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=2, sort_keys=True)
        os.replace(tmp, STATE_FILE)
    except OSError as exc:
        util.log("cannot save tiling state:", exc)


def _key(scr, monitor) -> str:
    workspace = scr.get_active_workspace()
    number = workspace.get_number() if workspace is not None else 0
    return f"{number}|{monitor_key(monitor)}"


# -- actions ---------------------------------------------------------------------------------
def _maximized_flags(w) -> int:
    """1 = horizontally, 2 = vertically, so restore can bring maximising back."""
    return ((1 if w.is_maximized_horizontally() else 0)
            | (2 if w.is_maximized_vertically() else 0))


def _spec_name(columns: int, rows: int) -> str:
    if rows == 1:
        return str(columns)
    if columns == 1:
        return f"rows-{rows}"
    return f"grid-{columns}x{rows}"


def _explain(area: Area, gap: int, requested: tuple[int, int],
             actual: tuple[int, int], widest: int, tallest: int, count: int) -> None:
    """Say why the layout is not the one that was asked for."""
    if requested[0] != actual[0]:
        why = (f"{requested[0]} columns would be {split(area.x, area.width, requested[0], gap)[0][1]} px "
               f"wide, but a window here needs {widest} px")
    elif count > requested[0] * requested[1]:
        why = f"{count} windows do not fit in {requested[0]}×{requested[1]} cells"
    else:
        why = (f"{requested[1]} rows would be {split(area.y, area.height, requested[1], gap)[0][1]} px "
               f"high, but a window here needs {tallest} px")
    text = f"{why}. Tiled {actual[0]}×{actual[1]} instead."
    util.log(text)
    if util.have("notify-send"):
        util.spawn(["notify-send", "-a", "OU Desktop", "-i", "view-grid-symbolic",
                    "Window layout adjusted", text])


def tile(spec: str = "auto", monitor=None) -> int:
    """Tile the windows of the active workspace on one monitor; returns how many moved."""
    cfg = _config()
    scr = screen()
    monitor = monitor or monitor_under_pointer()
    if monitor is None:
        return 0
    workspace = scr.get_active_workspace()
    if spec == "auto":
        spec = workspace_layout(cfg, workspace.get_number() if workspace is not None else 0)
    area = usable(monitor)
    columns, rows = resolve(spec, monitor, cfg)
    gap = gap_for(cfg)
    windows = candidates(scr, monitor)
    if not windows:
        return 0

    # "4" = try quad (2x2), fall back to 4 columns, then 2 columns
    if spec == "4":
        quad = _try_quad(area, gap, windows)
        if quad:
            columns, rows = quad
            requested = (2, 2)
        else:
            requested = (4, 1)
            widest, tallest = window_minimum(windows)
            c4, r4 = fit_cells(area, 4, 1, gap, widest, tallest, len(windows))
            if (c4, r4) == (4, 1):
                columns, rows = c4, r4
            else:
                columns, rows = 2, 1
            _explain(area, gap, requested, (columns, rows), widest, tallest, len(windows))
    else:
        requested = (columns, rows)
        widest, tallest = window_minimum(windows)
        columns, rows = fit_cells(area, columns, rows, gap, widest, tallest, len(windows))
        if (columns, rows) != requested:
            _explain(area, gap, requested, (columns, rows), widest, tallest, len(windows))

    state = load_state()
    key = _key(scr, monitor)
    state["layouts"][key] = spec if (columns, rows) == requested else _spec_name(columns, rows)
    # Remember where the windows were before tiling.  A window already in the
    # list keeps its first position; one that appeared since (opened, unminimised)
    # is added now, so restore can put every window back.
    saved = state["saved"].setdefault(key, [])
    known = {entry[0] for entry in saved}
    saved.extend([w.get_xid(), *w.get_geometry(), _maximized_flags(w)]
                 for w in windows if w.get_xid() not in known)

    cells = layout_cells(area, columns, rows, gap)
    targets = []
    for i, w in enumerate(windows):
        box = cells[i] if i < len(cells) else cell_box(area, columns, rows,
                                                       *cell_at(area, columns, rows, *center(w)), gap)
        targets.append((w, box))
    unmaximize([w for w, _ in targets])
    place(targets)
    save_state(state)
    return len(targets)


def restore() -> int:
    """Put the windows of the active workspace back where they were before tiling."""
    scr = screen()
    state = load_state()
    workspace = scr.get_active_workspace()
    prefix = f"{workspace.get_number() if workspace is not None else 0}|"
    by_xid = {w.get_xid(): w for w in scr.get_windows()}
    targets, maximized = [], []
    for key in [k for k in state["saved"] if k.startswith(prefix)]:
        left = []
        for entry in state["saved"][key]:
            window = by_xid.get(entry[0])
            if window is None:
                continue                     # closed since: nothing to restore
            if not tileable(window):
                left.append(entry)           # minimised just now: keep it for the next restore
                continue
            flags = entry[5] if len(entry) > 5 else 0
            if flags:
                maximized.append((window, flags))
            else:
                targets.append((window, Area(*entry[1:5])))
        if left:
            state["saved"][key] = left
        else:
            state["saved"].pop(key)
            state["layouts"].pop(key, None)
    if targets:
        unmaximize([w for w, _ in targets])
        place(targets)
    for window, flags in maximized:          # bring maximising back as it was
        if flags == 3:
            window.maximize()
        elif flags & 1:
            window.maximize_horizontally()
        else:
            window.maximize_vertically()
    if targets or maximized:
        save_state(state)
    return len(targets) + len(maximized)


def status() -> dict:
    """What the menus need to show a check mark."""
    scr = screen()
    monitor = monitor_under_pointer()
    if monitor is None:
        return {"layout": None, "saved": False}
    state = load_state()
    key = _key(scr, monitor)
    workspace = scr.get_active_workspace()
    prefix = f"{workspace.get_number() if workspace is not None else 0}|"
    return {"layout": state["layouts"].get(key), "saved": any(k.startswith(prefix) for k in state["saved"])}


# -- menus -----------------------------------------------------------------------------------
def command() -> list[str]:
    """How to start ou-tile from here: on PATH, or from the checkout we run in."""
    found = shutil.which("ou-tile")
    if found:
        return [found]
    return [sys.executable, os.path.join(util.ROOT_DIR, "bin", "ou-tile")]


def run(spec: str) -> bool:
    return util.spawn(command() + [spec])


def layout_menu(cfg) -> Gtk.Menu:
    """Menu of layouts, with the one in use checked, for the panel and the desktop."""
    menu = Gtk.Menu()
    menu.get_style_context().add_class("ou-menu")
    try:
        current = status()
    except (GLib.Error, AttributeError):
        current = {"layout": None, "saved": False}
    first = None
    for spec, label in LAYOUTS:
        item = Gtk.RadioMenuItem.new_with_label_from_widget(first, label)
        first = first or item
        if current.get("layout") == spec:
            item.set_active(True)
        item.connect("activate", lambda _w, s=spec: run(s))
        menu.append(item)
    menu.append(Gtk.SeparatorMenuItem())
    restore_item = Gtk.MenuItem(label="Restore window positions")
    restore_item.set_sensitive(bool(current.get("saved")))
    restore_item.connect("activate", lambda _w: run("restore"))
    menu.append(restore_item)
    menu.show_all()
    return menu


# -- command line ----------------------------------------------------------------------------
def main(argv=None) -> int:
    argv = list(argv or [])
    spec = argv[0].lower() if argv else "auto"
    if spec in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    try:
        if spec == "restore":
            moved = restore()
        elif spec == "status":
            print(json.dumps(status()))
            return 0
        else:
            resolve(spec, monitor_under_pointer() or Gdk.Display.get_default().get_primary_monitor(), _config())
            moved = tile(spec)
    except ValueError as exc:
        print(f"ou-tile: {exc}", file=sys.stderr)
        return 2
    util.log(f"tiled {moved} window(s)" if spec != "restore" else f"restored {moved} window(s)")
    return 0
