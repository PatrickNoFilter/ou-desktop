"""Screenshot capture: full screen, active window or a selected region.

Implemented natively with GDK/Wnck (plus a Cairo selection overlay and a GTK
dialog with a preview), so it keeps working now that the XFCE screenshot
programs are gone from the image.

Captures are saved under ~/Pictures/Screenshots and copied to the clipboard;
ouclipd picks the image up from the clipboard, so it can be pasted later into
any app (e.g. an AI chat).
"""

from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
import time

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk  # noqa: E402

from . import util  # noqa: E402

MODES = ("region", "full", "window")

# minimum drag size for a region selection, in logical pixels
MIN_SELECTION = 4
# how long a short-lived process keeps owning the clipboard so ouclipd poll it
CLIPBOARD_HOLD_MS = 1200


# -- capture -------------------------------------------------------------------------------
def capture_screen() -> GdkPixbuf.Pixbuf | None:
    """Capture the whole X root window (all monitors)."""
    root = Gdk.get_default_root_window()
    if root is None:
        return None
    return Gdk.pixbuf_get_from_window(root, 0, 0, root.get_width(), root.get_height())


def crop(pb: GdkPixbuf.Pixbuf, x: int, y: int, width: int, height: int) -> GdkPixbuf.Pixbuf:
    """The visible part of the rect, clamped to the pixbuf bounds (never empty)."""
    x1, y1 = max(0, int(x)), max(0, int(y))
    x2 = min(int(x) + int(width), pb.get_width())
    y2 = min(int(y) + int(height), pb.get_height())
    if x2 <= x1 or y2 <= y1:  # completely outside: keep a 1x1 corner
        x1 = min(max(0, int(x)), pb.get_width() - 1)
        y1 = min(max(0, int(y)), pb.get_height() - 1)
        x2, y2 = x1 + 1, y1 + 1
    return pb.new_subpixbuf(x1, y1, x2 - x1, y2 - y1).copy()


def active_window_rect():
    """Geometry of the focused window as (x, y, w, h), or None."""
    try:
        gi.require_version("Wnck", "3.0")
        from gi.repository import Wnck
    except (ValueError, ImportError):
        return None
    screen = Wnck.Screen.get_default()
    if screen is None:
        return None
    screen.force_update()
    win = screen.get_active_window()
    if win is None:
        return None
    return win.get_client_window_geometry()


def fit(pb: GdkPixbuf.Pixbuf, max_w: int, max_h: int) -> GdkPixbuf.Pixbuf:
    """Scale down to fit a box (never up), keeping the aspect ratio."""
    w, h = pb.get_width(), pb.get_height()
    scale = min(max_w / w, max_h / h, 1.0)
    if scale >= 1.0:
        return pb
    return pb.scale_simple(max(1, int(w * scale)), max(1, int(h * scale)), GdkPixbuf.InterpType.BILINEAR)


# -- output --------------------------------------------------------------------------------
def screenshot_dir() -> str:
    pictures = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES)
    return os.path.join(pictures or os.path.join(GLib.get_home_dir(), "Pictures"), "Screenshots")


def unique_name(directory: str) -> str:
    stamp = time.strftime("%Y-%m-%d_%H-%M-%S")
    path = os.path.join(directory, f"Screenshot_{stamp}.png")
    n = 1
    while os.path.exists(path):
        path = os.path.join(directory, f"Screenshot_{stamp}-{n}.png")
        n += 1
    return path


def save(pb: GdkPixbuf.Pixbuf, directory: str | None = None) -> str:
    directory = directory or screenshot_dir()
    os.makedirs(directory, exist_ok=True)
    path = unique_name(directory)
    pb.savev(path, "png", [], [])
    return path


def copy_to_clipboard(pb: GdkPixbuf.Pixbuf) -> None:
    clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
    clipboard.set_image(pb)
    clipboard.store()


def notify(summary: str, body: str = "") -> None:
    if util.have("notify-send"):
        util.spawn(["notify-send", "-i", "camera-photo", summary, body])
    else:
        util.log(summary, body)


# -- text recognition (OCR) ----------------------------------------------------------------
# Best engine first: rapidocr (ONNX based, much better on screen content) when it is
# installed, then tesseract, then the tiny gocr/ocrad fallbacks.
def ocr_engines() -> list[str]:
    engines = []
    if importlib.util.find_spec("rapidocr") or importlib.util.find_spec("rapidocr_onnxruntime"):
        engines.append("rapidocr")
    for name in ("tesseract", "gocr", "ocrad"):
        if util.have(name):
            engines.append(name)
    return engines


def _rapidocr_text(path: str) -> str:
    try:
        from rapidocr import RapidOCR

        out = RapidOCR()(path)
        txts = getattr(out, "txts", None)
        if txts is None and isinstance(out, tuple):  # older API: (results, elapsed)
            txts = [t for _box, t, _score in (out[0] or [])]
        return "\n".join(txts or [])
    except Exception:  # noqa: BLE001 - try the older package name
        pass
    try:
        from rapidocr_onnxruntime import RapidOCR

        res, _ = RapidOCR()(path)
        return "\n".join(t for _box, t, _score in (res or []))
    except Exception:  # noqa: BLE001
        return ""


def ocr(pb: GdkPixbuf.Pixbuf) -> str:
    """Extract the text in a capture with the best available engine ('' when none)."""
    fd, path = tempfile.mkstemp(prefix="ou-shot-", suffix=".png")
    os.close(fd)
    pb.savev(path, "png", [], [])
    try:
        for engine in ocr_engines():
            if engine == "rapidocr":
                text = _rapidocr_text(path)
            elif engine == "tesseract":
                text = util.run(["tesseract", path, "stdout"], timeout=60).stdout
            elif engine == "gocr":
                text = util.run(["gocr", path], timeout=60).stdout
            else:
                text = util.run(["ocrad", path], timeout=60).stdout
            if text.strip():
                return text.strip()
        return ""
    finally:
        os.unlink(path)


def copy_text_to_clipboard(text: str) -> None:
    clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
    clipboard.set_text(text, -1)
    clipboard.store()


# -- region selection ----------------------------------------------------------------------
class _RegionSelector(Gtk.Window):
    """Fullscreen dimmed overlay: drag a rectangle, Esc or right click cancels."""

    def __init__(self, pixbuf: GdkPixbuf.Pixbuf, done):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.pixbuf = pixbuf
        self.done = done
        self.start = None
        self.end = None
        self.set_decorated(False)
        self.set_keep_above(True)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_can_focus(True)
        self.set_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK
                        | Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.KEY_PRESS_MASK)
        self.connect_after("draw", self._draw)   # after the theme background
        self.connect("button-press-event", self._press)
        self.connect("button-release-event", self._release)
        self.connect("motion-notify-event", self._motion)
        self.connect("key-press-event", self._key)
        self.move(0, 0)
        self.set_default_size(self.get_screen().get_width(), self.get_screen().get_height())
        self.show_all()
        self.present()
        self.grab_focus()

    def _scale(self) -> float:
        width = self.get_screen().get_width()
        return self.pixbuf.get_width() / width if width else 1.0

    def _rect(self):
        if not (self.start and self.end):
            return None
        x1, y1 = self.start
        x2, y2 = self.end
        return int(min(x1, x2)), int(min(y1, y2)), int(abs(x2 - x1)), int(abs(y2 - y1))

    def _draw(self, _widget, cr):
        Gdk.cairo_set_source_pixbuf(cr, self.pixbuf, 0, 0)
        cr.paint()
        cr.set_source_rgba(0, 0, 0, 0.45)
        cr.paint()
        rect = self._rect()
        if rect and rect[2] >= 1 and rect[3] >= 1:
            x, y, w, h = rect
            cr.save()
            cr.rectangle(x, y, w, h)
            cr.clip()
            Gdk.cairo_set_source_pixbuf(cr, self.pixbuf, 0, 0)
            cr.paint()
            cr.restore()
            cr.set_source_rgba(1, 1, 1, 0.9)
            cr.set_line_width(1)
            cr.rectangle(x + 0.5, y + 0.5, w, h)
            cr.stroke()
            label = f"{int(w * self._scale())} x {int(h * self._scale())}"
            cr.set_font_size(12)
            ext = cr.text_extents(label)
            pad = 6
            lx = x + 6
            ly = y + h - 6 if y + h + 24 < self.get_screen().get_height() else y - 8
            cr.set_source_rgba(0, 0, 0, 0.65)
            cr.rectangle(lx - pad, ly - ext.height - pad / 2, ext.width + 2 * pad, ext.height + pad)
            cr.fill()
            cr.set_source_rgba(1, 1, 1, 1)
            cr.move_to(lx, ly - ext.y_bearing - 2)
            cr.show_text(label)
        return False

    def _press(self, _widget, ev):
        if ev.button == 3:
            self.done(None)
            return True
        if ev.button != 1:
            return False
        self.start = self.end = (ev.x, ev.y)
        self.queue_draw()
        return True

    def _motion(self, _widget, ev):
        if self.start is not None:
            self.end = (ev.x, ev.y)
            self.queue_draw()
        return True

    def _release(self, _widget, ev):
        rect = self._rect()
        if rect and rect[2] >= MIN_SELECTION and rect[3] >= MIN_SELECTION:
            self.done(rect)
        else:
            self.done(None)
        return True

    def _key(self, _widget, ev):
        if ev.keyval == Gdk.KEY_Escape:
            self.done(None)
            return True
        return False


def select_region(prefetched: GdkPixbuf.Pixbuf | None = None) -> GdkPixbuf.Pixbuf | None:
    """Let the user drag a rectangle; returns the cropped capture or None.

    With prefetched, the selection runs on that frozen image instead of a new
    capture (so popups that were open can be selected after they closed)."""
    pb = prefetched if prefetched is not None else capture_screen()
    if pb is None:
        return None
    loop = GLib.MainLoop()
    result = {}

    def done(rect):
        result["rect"] = rect
        loop.quit()

    selector = _RegionSelector(pb, done)
    loop.run()
    selector.destroy()
    rect = result.get("rect")
    if not rect:
        return None
    scale = pb.get_width() / selector.get_screen().get_width()
    x, y, w, h = rect
    return crop(pb, round(x * scale), round(y * scale), round(w * scale), round(h * scale))


# -- GTK dialog ----------------------------------------------------------------------------
class CaptureWindow(Gtk.Window):
    """Screenshot dialog: pick a mode, capture, then preview with Copy/Save As."""

    def __init__(self, prefetched: GdkPixbuf.Pixbuf | None = None):
        super().__init__(title="Screenshot")
        self.prefetched = prefetched
        self.set_border_width(12)
        self.set_default_size(440, -1)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.set_keep_above(True)
        self.shot = None
        self.saved_path = None
        self.copied = False
        self.connect("key-press-event", self._escape)
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.add(self.body)
        self._build_options()

    def _escape(self, _w, ev):
        if ev.keyval == Gdk.KEY_Escape:
            self.destroy()
            return True
        return False

    def _clear(self):
        for child in self.body.get_children():
            child.destroy()

    # -- options page ---------------------------------------------------------------------
    def _build_options(self):
        self._clear()
        self.mode_buttons = {}
        grid = Gtk.Grid(row_spacing=6, column_spacing=10)
        row = 0
        grid.attach(Gtk.Label(label="Capture", xalign=0), 0, row, 2, 1)
        row += 1
        group = None
        for mode, label in (("region", "Select a region"), ("full", "Entire screen"), ("window", "Active window")):
            btn = Gtk.RadioButton.new_with_label_from_widget(group, label)
            btn.set_active(mode == "region")
            self.mode_buttons[mode] = btn
            grid.attach(btn, 0, row, 2, 1)
            row += 1
            group = group or btn
        grid.attach(Gtk.Label(label="Delay (seconds)", xalign=0), 0, row, 1, 1)
        self.delay_spin = Gtk.SpinButton.new_with_range(0, 10, 1)
        self.delay_spin.set_value(0)
        if self.prefetched is not None:
            self.delay_spin.set_sensitive(False)
            self.delay_spin.set_tooltip_text("Not available: the screen was already captured with the popup open")
        grid.attach(self.delay_spin, 1, row, 1, 1)
        row += 1
        self.save_check = Gtk.CheckButton(label="Save to Pictures")
        self.save_check.set_active(True)
        grid.attach(self.save_check, 0, row, 2, 1)
        row += 1
        self.copy_check = Gtk.CheckButton(label="Copy to clipboard (ou-clip)")
        self.copy_check.set_active(True)
        grid.attach(self.copy_check, 0, row, 2, 1)
        self.body.pack_start(grid, False, False, 0)

        buttons = Gtk.ButtonBox(spacing=6)
        buttons.set_layout(Gtk.ButtonBoxStyle.END)
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda _b: self.destroy())
        self.capture_btn = Gtk.Button(label="Capture")
        self.capture_btn.get_style_context().add_class("suggested-action")
        self.capture_btn.connect("clicked", self._capture)
        buttons.add(cancel)
        buttons.add(self.capture_btn)
        self.body.pack_start(buttons, False, False, 0)
        self.show_all()

    # -- capture --------------------------------------------------------------------------
    def _capture(self, _btn=None):
        mode = next(m for m, b in self.mode_buttons.items() if b.get_active())
        delay = int(self.delay_spin.get_value())
        save_it = self.save_check.get_active()
        copy_it = self.copy_check.get_active()
        self.hide()
        if delay:
            self.capture_btn.set_label(f"Capturing in {delay}...")
            GLib.timeout_add_seconds(1, self._countdown, delay, mode, save_it, copy_it)
        else:
            GLib.timeout_add(350, self._do_capture, mode, save_it, copy_it)

    def _countdown(self, remaining, mode, save_it, copy_it):
        remaining -= 1
        if remaining > 0:
            self.capture_btn.set_label(f"Capturing in {remaining}...")
            GLib.timeout_add_seconds(1, self._countdown, remaining, mode, save_it, copy_it)
            return False
        self._do_capture(mode, save_it, copy_it)
        return False

    def _do_capture(self, mode, save_it, copy_it):
        if self.get_mapped():
            # the dialog must really be gone from the screen before capturing,
            # otherwise it ends up (white) in the picture
            GLib.timeout_add(100, self._do_capture, mode, save_it, copy_it)
            return False
        pb = None
        try:
            if mode == "region":
                pb = select_region(self.prefetched)
            elif mode == "window":
                rect = active_window_rect()
                full = self.prefetched or capture_screen()
                pb = crop(full, *rect) if (rect and full) else full
            else:
                pb = self.prefetched or capture_screen()
        except Exception as exc:  # noqa: BLE001
            util.log("capture failed:", exc)
        self.capture_btn.set_label("Capture")
        if pb is None:
            self.show_all()
            return False
        self.shot = pb
        self.saved_path = save(pb) if save_it else None
        self.copied = False
        if copy_it:
            try:
                copy_to_clipboard(pb)
                self.copied = True
            except Exception:  # noqa: BLE001 - clipboard is best effort
                util.log("could not copy the screenshot to the clipboard")
        self._build_preview()
        return False

    # -- preview page ---------------------------------------------------------------------
    def _build_preview(self):
        self._clear()
        image = Gtk.Image.new_from_pixbuf(fit(self.shot, 420, 280))
        image.set_halign(Gtk.Align.CENTER)
        self.body.pack_start(image, False, False, 0)

        lines = []
        if self.saved_path:
            lines.append(f"Saved to {self.saved_path}")
        if self.copied:
            lines.append("Copied to clipboard - paste it anywhere (e.g. into an AI chat)")
        info = Gtk.Label(label="\n".join(lines) or "Captured", xalign=0)
        info.set_line_wrap(True)
        info.set_selectable(True)
        self.body.pack_start(info, False, False, 0)

        # text recognition: lets the capture be read as text (paste into AI, search, ...)
        self.ocr_buffer = Gtk.TextBuffer()
        engines = ocr_engines()
        if engines:
            frame = Gtk.Frame(label=f"Text ({', '.join(engines)})")
            scroller = Gtk.ScrolledWindow()
            scroller.set_min_content_height(90)
            scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            view = Gtk.TextView(buffer=self.ocr_buffer)
            view.set_editable(False)
            view.set_cursor_visible(False)
            view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
            scroller.add(view)
            frame.add(scroller)
            self.body.pack_start(frame, False, False, 0)
            self.ocr_buffer.set_text("Reading text...")
            util.in_thread(ocr, self.shot, done=self._ocr_done)

        buttons = Gtk.ButtonBox(spacing=6)
        buttons.set_layout(Gtk.ButtonBoxStyle.END)
        if engines:
            copy_text = Gtk.Button(label="Copy Text")
            copy_text.connect("clicked", self._copy_text)
            buttons.add(copy_text)
        copy = Gtk.Button(label="Copy")
        copy.connect("clicked", self._copy_again)
        buttons.add(copy)
        save_as = Gtk.Button(label="Save As...")
        save_as.connect("clicked", self._save_as)
        buttons.add(save_as)
        if self.saved_path:
            folder = Gtk.Button(label="Open Folder")
            folder.connect("clicked", lambda _b: util.spawn(["xdg-open", os.path.dirname(self.saved_path)]))
            buttons.add(folder)
        again = Gtk.Button(label="New")
        again.connect("clicked", lambda _b: self._build_options())
        buttons.add(again)
        close = Gtk.Button(label="Close")
        close.connect("clicked", lambda _b: self.destroy())
        buttons.add(close)
        self.body.pack_start(buttons, False, False, 0)
        self.show_all()

    def _copy_again(self, _btn):
        try:
            copy_to_clipboard(self.shot)
            self.copied = True
            self._build_preview()
        except Exception:  # noqa: BLE001
            util.log("could not copy the screenshot to the clipboard")

    def _ocr_done(self, text):
        self.ocr_buffer.set_text(text or "No text found")

    def _copy_text(self, _btn):
        start, end = self.ocr_buffer.get_bounds()
        copy_text_to_clipboard(self.ocr_buffer.get_text(start, end, False))

    def _save_as(self, _btn):
        chooser = Gtk.FileChooserDialog(title="Save screenshot", parent=self,
                                       action=Gtk.FileChooserAction.SAVE)
        chooser.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Save", Gtk.ResponseType.ACCEPT)
        chooser.set_do_overwrite_confirmation(True)
        directory = screenshot_dir()
        os.makedirs(directory, exist_ok=True)
        chooser.set_current_folder(directory)
        chooser.set_current_name(os.path.basename(unique_name(directory)))
        file_filter = Gtk.FileFilter()
        file_filter.set_name("PNG images")
        file_filter.add_pattern("*.png")
        chooser.add_filter(file_filter)
        if chooser.run() == Gtk.ResponseType.ACCEPT:
            path = chooser.get_filename()
            if not path.lower().endswith(".png"):
                path += ".png"
            self.shot.savev(path, "png", [], [])
            self.saved_path = path
        chooser.destroy()
        self._build_preview()


def unique_name(directory: str) -> str:
    stamp = time.strftime("%Y-%m-%d_%H-%M-%S")
    path = os.path.join(directory, f"Screenshot_{stamp}.png")
    n = 1
    while os.path.exists(path):
        path = os.path.join(directory, f"Screenshot_{stamp}-{n}.png")
        n += 1
    return path


def open_window(run_loop: bool = True) -> int:
    """Open the screenshot dialog; run a GTK loop when standalone."""
    win = CaptureWindow()
    if not run_loop:
        return 0
    win.connect("destroy", Gtk.main_quit)
    Gtk.main()
    return 0


# -- entry point ---------------------------------------------------------------------------
def take(mode: str = "region", clipboard: bool = True, ocr_it: bool = False,
         prefetched: GdkPixbuf.Pixbuf | None = None) -> str | None:
    """Capture in the given mode, save the PNG and (optionally) copy it to the clipboard.

    With ocr_it the recognized text is copied instead of the image, so it can be
    pasted into an AI chat as text.  With prefetched the already-captured image
    is used instead of grabbing the screen again.  Returns the saved file path.
    """
    if mode == "region":
        pb = select_region(prefetched)
    elif mode == "window":
        rect = active_window_rect()
        full = prefetched if prefetched is not None else capture_screen()
        pb = crop(full, *rect) if (rect and full) else full
    else:
        pb = prefetched if prefetched is not None else capture_screen()
    if pb is None:
        return None
    path = save(pb)
    text = ocr(pb) if ocr_it else ""
    if clipboard:
        try:
            if text:
                copy_text_to_clipboard(text)
            else:
                copy_to_clipboard(pb)
        except Exception:  # noqa: BLE001 - clipboard is best effort
            util.log("could not copy the capture to the clipboard")
    if text:
        print(text)
    notify("Screenshot saved", path)
    return path


def main(argv=None) -> int:
    args = list(argv if argv is not None else sys.argv[1:])
    mode, clipboard, ocr_it = None, True, False
    for a in args:
        if a in ("--full", "-f", "full"):
            mode = "full"
        elif a in ("--region", "-r", "region"):
            mode = "region"
        elif a in ("--window", "-w", "window"):
            mode = "window"
        elif a in ("--gui", "-g", "gui"):
            mode = "gui"
        elif a == "--no-clipboard":
            clipboard = False
        elif a in ("--ocr", "-o", "ocr"):
            ocr_it = True
        elif a in ("-h", "--help"):
            print("ou-screenshot [--gui|--region|--full|--window] [--ocr] [--no-clipboard]\n"
                  "  with no arguments the GTK dialog opens\n"
                  "  --ocr copies the recognized text instead of the image")
            return 0
        else:
            print(f"ou-screenshot: unknown option {a}", file=sys.stderr)
            return 2
    if not Gtk.init_check(sys.argv):
        print("ou-screenshot: no display", file=sys.stderr)
        return 1
    if mode in (None, "gui"):
        return open_window(run_loop=True)
    path = take(mode, clipboard, ocr_it)
    if path and clipboard:
        # keep owning the selection briefly so ouclipd can persist the image
        loop = GLib.MainLoop()
        GLib.timeout_add(CLIPBOARD_HOLD_MS, lambda: (loop.quit(), False)[1])
        loop.run()
    if path:
        print(path)
        return 0
    return 1
