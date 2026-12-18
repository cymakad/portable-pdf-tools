#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Print At Exact Size — v15.3 saved-locate Custom hidden-option hotfix
================================================================

Create 100% / Actual Size PDF files from JPG/JPEG/PNG images using Tkinter for
GUI controls and ReportLab for PDF output.

Main capabilities
-----------------
- Standard exact-size print with image-size presets, custom sizes, copies, gap,
  margin, paper presets, page orientation, locate anchors, and a margin-safe
  draggable Paper Layout preview.
- Paper Layout Custom placement now uses absolute bottom-left PDF coordinates,
  not Centre plus an offset. Arrow keys and mouse drag therefore continue from
  the current visible position and cannot jump to centre first.
- Calibrated target-area print includes a movable/resizable target selector,
  pixel entry editing, zoom controls, scale modes, paper presets, and independent
  calibrated-paper orientation.
- Output controls separate folder and PDF file name. Create PDF writes to the
  displayed folder/name. Save as... asks for a complete path and immediately
  creates the PDF there.
- Create and Save as buttons remain disabled until a valid input image exists.
- Input image path is intentionally not persisted to settings.

Important print instruction
---------------------------
Generated PDFs must be printed at 100% / Actual Size. Do not use Fit to Page.
"""

from __future__ import print_function


# --- Release layout: make the sibling workbench/ package importable ---
import os as _os, sys as _sys
_RELEASE_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _RELEASE_ROOT not in _sys.path:
    _sys.path.insert(0, _RELEASE_ROOT)

import sys
import os
import math
import tempfile
import subprocess
import importlib.util
import json


def relaunch_with_pythonw_if_possible():
    if os.name != "nt":
        return
    if os.environ.get("PRINT_AT_SIZE_NO_CONSOLE") == "1":
        return
    if os.path.basename(sys.executable).lower() != "python.exe":
        return
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.exists(pythonw):
        return
    if not sys.argv[0].lower().endswith((".py", ".pyw")):
        return
    env = os.environ.copy()
    env["PRINT_AT_SIZE_NO_CONSOLE"] = "1"
    try:
        subprocess.Popen([pythonw] + sys.argv, env=env, close_fds=True)
        sys.exit(0)
    except Exception:
        return


relaunch_with_pythonw_if_possible()

if sys.version_info < (3, 6):
    print("This script requires Python 3.6 or newer.", file=sys.stderr)
    sys.exit(1)


def ensure_tkinter():
    try:
        import tkinter  # noqa
        import tkinter.ttk  # noqa
        import tkinter.font  # noqa
    except Exception as exc:
        print("Tkinter is missing or cannot be loaded.", file=sys.stderr)
        print("Ubuntu/Debian: sudo apt install python3-tk", file=sys.stderr)
        print("Fedora: sudo dnf install python3-tkinter", file=sys.stderr)
        print("Arch: sudo pacman -S tk", file=sys.stderr)
        print("Windows/macOS: reinstall Python with Tcl/Tk support", file=sys.stderr)
        print("Original error: {}".format(exc), file=sys.stderr)
        sys.exit(1)


def compatible_package_name(package_name):
    if package_name == "pillow":
        if sys.version_info < (3, 7):
            return "pillow<9"
        if sys.version_info < (3, 8):
            return "pillow<10"
        if sys.version_info < (3, 9):
            return "pillow<11"
        if sys.version_info < (3, 10):
            return "pillow<12"
        return "pillow"
    if package_name == "reportlab":
        if sys.version_info < (3, 8):
            return "reportlab<4"
        return "reportlab"
    return package_name


def ensure_package(import_name, package_name):
    # [Phase 2f migration] Ported for clean pip install: the original
    # auto-installed missing packages at runtime via pip. The migrated
    # copy never installs anything; dependencies are declared for pip
    # (Pillow, reportlab - both permissive) and a missing package is a
    # clear, actionable error instead of a silent network install.
    if importlib.util.find_spec(import_name) is not None:
        return
    install_name = compatible_package_name(package_name)
    raise RuntimeError(
        "Missing required package {}.\n\nPlease install manually:\n{} -m pip install {}".format(
            package_name, sys.executable, install_name
        )
    )


ensure_tkinter()
ensure_package("PIL", "pillow")
ensure_package("reportlab", "reportlab")

import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, filedialog, messagebox
from PIL import Image, ImageTk, ImageOps
from reportlab.pdfgen import canvas as pdf_canvas
from reportlab.lib.utils import ImageReader

POINTS_PER_INCH = 72.0
MM_PER_INCH = 25.4
CM_PER_INCH = 2.54
SUPPORTED_IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png")
APP_NAME = "Print At Exact Size"
APP_VERSION = "15.4.1-layout-drag-fix"
# Output-guard caps: beyond these a layout is a hang/OOM, not a print job
# (audit probe: tiny photo + Fill produced 500,990 positions).
MAX_COPIES = 10000
MAX_POSITIONS = 10000
SCALE_MODES = ("Exact width and height", "Uniform scale by height",
               "Uniform scale by width")


# ---------------------------------------------------------------------
# Native drag-and-drop for image files (Windows)
# ---------------------------------------------------------------------

# Module-level keep-alive: Windows holds a raw pointer to this callback;
# if Python garbage-collects the thunk, invoking it crashes the process.
_DND_CALLBACK_REFS = []
def hook_native_drag_drop(tkwin, on_files):
    """Hook Explorer file drops (WM_DROPFILES) onto tkwin's OS window.

    on_files(paths, skipped_count) runs on the Tk thread shortly after each
    drop. The Windows callback never touches Tk; a lightweight poller delivers
    batches on the interpreter thread, which keeps the app crash-safe.
    Returns True when the hook is active.
    """
    if os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import wintypes
        user = ctypes.windll.user32; shell = ctypes.windll.shell32
        is64 = ctypes.sizeof(ctypes.c_void_p) == 8
        LONG_PTR = ctypes.c_ssize_t; WPARAM = ctypes.c_size_t; LPARAM = ctypes.c_ssize_t
        HWND = wintypes.HWND; UINT = wintypes.UINT; BOOL = wintypes.BOOL; HANDLE = wintypes.HANDLE
        GetWL = user.GetWindowLongPtrW if is64 else user.GetWindowLongW
        SetWL = user.SetWindowLongPtrW if is64 else user.SetWindowLongW
        GetWL.argtypes = [HWND, ctypes.c_int]; GetWL.restype = LONG_PTR
        SetWL.argtypes = [HWND, ctypes.c_int, ctypes.c_void_p]; SetWL.restype = LONG_PTR
        user.CallWindowProcW.argtypes = [LONG_PTR, HWND, UINT, WPARAM, LPARAM]
        user.CallWindowProcW.restype = LONG_PTR
        shell.DragAcceptFiles.argtypes = [HWND, BOOL]
        shell.DragQueryFileW.argtypes = [HANDLE, UINT, wintypes.LPWSTR, UINT]
        shell.DragQueryFileW.restype = UINT
        shell.DragFinish.argtypes = [HANDLE]
        proto = ctypes.WINFUNCTYPE(LONG_PTR, HWND, UINT, WPARAM, LPARAM)
        WM_DROPFILES = 0x0233; GWL_WNDPROC = -4
        pending = []

        def wnd_proc(hwnd, msg, wp, lp):
            # Runs while Tcl dispatches messages: never touch Tk here.
            try:
                if msg == WM_DROPFILES and wp:
                    try:
                        count = int(shell.DragQueryFileW(wp, 0xFFFFFFFF, None, 0))
                        buf = ctypes.create_unicode_buffer(1024); names = []
                        for i in range(count):
                            n = int(shell.DragQueryFileW(wp, i, buf, ctypes.sizeof(buf)))
                            if n:
                                names.append(buf.value)
                        shell.DragFinish(wp)
                        pending.append(names)
                    except Exception:
                        pass
                return int(user.CallWindowProcW(old_proc, hwnd, msg, wp, lp))
            except Exception:
                return 0

        hwnd = int(tkwin.winfo_id())
        if not hwnd:
            return False
        shell.DragAcceptFiles(hwnd, True)
        old_proc = GetWL(hwnd, GWL_WNDPROC)
        proc_ref = proto(wnd_proc)
        _DND_CALLBACK_REFS.append((proc_ref, old_proc))          # keep alive for the app lifetime
        SetWL(hwnd, GWL_WNDPROC, ctypes.cast(proc_ref, ctypes.c_void_p))

        def _restore_wndproc(_event=None):
            """Unsubclass on window destruction so no callback outlives Tk."""
            try:
                if old_proc:
                    SetWL(hwnd, GWL_WNDPROC, old_proc)
            except Exception:
                pass
        try:
            tkwin.bind("<Destroy>", _restore_wndproc, add="+")
        except Exception:
            pass

        def drain():
            if not bool(tkwin.winfo_exists()):
                return
            try:
                while pending:
                    names = pending.pop(0)
                    try:
                        on_files(names)
                    except Exception:
                        pass
            except Exception:
                pass
            try:
                tkwin.after(80, drain)
            except Exception:
                pass

        drain()
        return True
    except Exception:
        return False


# --- Phase 2e migration: shared app-dir helper (see header) ---
from workbench.core.app_dir_helpers import app_dir_for
from workbench.core.output_guards import (
    NoOutputError, reject_output_collisions, require_positive,
    verify_pdf_output, write_pdf_atomically)
def get_app_dir():
    return app_dir_for(__file__)


SETTINGS_FILE = os.path.join(get_app_dir(), "print_at_size_settings.json")
PRESET_CATEGORIES = ["Print size", "Paper"]
LOCATE_OPTIONS = ["Centre", "Left top", "Right top", "Left bottom", "Right bottom"]
# User-visible locate choices. "Custom" is intentionally hidden from this list.
# The app sets locate to "Custom" internally only after user moves the layout
# by mouse or arrow keys.
INTERNAL_LOCATE_OPTIONS = LOCATE_OPTIONS + ["Custom"]
ORIENTATION_OPTIONS = ["Portrait", "Horizontal"]

PRESET_SIZES = {
    "4 x 6 in": (4, 6, "in"),
    "5 x 7 in": (5, 7, "in"),
    "8 x 10 in": (8, 10, "in"),
    "2 x 2 in": (2, 2, "in"),
    "Passport / 2 x 2 in": (2, 2, "in"),
    "Wallet 2.5 x 3.5 in": (2.5, 3.5, "in"),
    "10 x 15 cm": (10, 15, "cm"),
    "13 x 18 cm": (13, 18, "cm"),
    "A5": (14.8, 21.0, "cm"),
    "Custom": None,
}

PAPER_SIZES = {
    "A4": (210, 297, "mm"),
    "A3": (297, 420, "mm"),
    "Letter": (8.5, 11.0, "in"),
    "Custom": None,
}

LIGHT_THEME = {
    "bg": "#f3f4f6",
    "panel": "#ffffff",
    "panel_alt": "#f8fafc",
    "text": "#000000",
    "muted": "#111827",
    "accent": "#003ea8",
    "accent_text": "#ffffff",
    "border": "#374151",
    "entry_bg": "#ffffff",
    "entry_fg": "#000000",
    "button_bg": "#e5e7eb",
    "button_fg": "#000000",
    "canvas": "#e5e7eb",
    "paper": "#ffffff",
    "paper_outline": "#111827",
    "photo": "#c7dcff",
    "photo_outline": "#003ea8",
    "select": "#d00000",
    "handle_fill": "#ffffff",
    "handle_outline": "#d00000",
    "overlay": "#000000",
    "danger": "#b00020",
}

DARK_THEME = {
    "bg": "#000000",
    "panel": "#111827",
    "panel_alt": "#1f2937",
    "text": "#ffffff",
    "muted": "#f9fafb",
    "accent": "#93c5fd",
    "accent_text": "#000000",
    "border": "#d1d5db",
    "entry_bg": "#000000",
    "entry_fg": "#ffffff",
    "button_bg": "#374151",
    "button_fg": "#ffffff",
    "canvas": "#030712",
    "paper": "#ffffff",
    "paper_outline": "#ffffff",
    "photo": "#bfdbfe",
    "photo_outline": "#60a5fa",
    "select": "#ff5c5c",
    "handle_fill": "#ffffff",
    "handle_outline": "#ff5c5c",
    "overlay": "#000000",
    "danger": "#ffb4ab",
}


def to_points(value, unit):
    value = require_positive(value, "Length", allow_zero=True)
    unit = str(unit).lower().strip()
    if unit in ("in", "inch", "inches"):
        return value * POINTS_PER_INCH
    if unit in ("cm", "centimeter", "centimeters"):
        return value / CM_PER_INCH * POINTS_PER_INCH
    if unit in ("mm", "millimeter", "millimeters"):
        return value / MM_PER_INCH * POINTS_PER_INCH
    raise NoOutputError(
        "Unsupported unit %r. Choose mm, cm or in." % (unit,))


def parse_length(value_text, unit, what="Length", allow_zero=False):
    """Parse a length entry on the UI thread, naming the field.

    Blank, non-numeric, NaN/inf, negative and (unless ``allow_zero``)
    zero values are rejected before anything is written.  Margin and
    gap pass ``allow_zero=True``: 0 (borderless / no gap) is a
    legitimate layout the old ``<= 0`` check falsely rejected
    (Victor-approved audit default).
    """
    if value_text is None or str(value_text).strip() == "":
        raise NoOutputError(
            "%s is blank. Enter a %s value." % (
                what, "zero or greater" if allow_zero else "greater than zero"))
    value = require_positive(value_text, what, allow_zero=allow_zero)
    points = to_points(value, unit)
    if not math.isfinite(points):
        raise NoOutputError("%s is too large (got %r)." % (what, value_text))
    return points


def parse_copies(value_text):
    """Copies must be a whole number >= 1, even with Fill page on.

    The preview already rejected copies < 1 while generation wrote a
    blank PDF (Fill off) or silently substituted the per-page maximum
    (Fill on); generation now matches the preview, and non-finite /
    fractional / huge counts are rejected instead of clamped.
    """
    if value_text is None or str(value_text).strip() == "":
        raise NoOutputError("Copies is blank. Enter a whole number of copies (at least 1).")
    number = require_positive(value_text, "Copies", maximum=MAX_COPIES)
    if number != int(number):
        raise NoOutputError(
            "Copies must be a whole number (got %r)." % (value_text,))
    return int(number)


def _finite(value, what, allow_zero=False):
    return require_positive(value, what, allow_zero=allow_zero)


def points_to_inches(points):
    return points / POINTS_PER_INCH


def points_to_mm(points):
    return points / POINTS_PER_INCH * MM_PER_INCH


def get_paper_points(preset, w_text, h_text, unit):
    if preset in PAPER_SIZES and PAPER_SIZES[preset] is not None:
        w, h, u = PAPER_SIZES[preset]
        return to_points(w, u), to_points(h, u)
    if preset != "Custom":
        raise NoOutputError(
            "Unknown paper preset %r. Choose a listed paper size or Custom."
            % (preset,))
    return (parse_length(w_text, unit, "Custom paper width"),
            parse_length(h_text, unit, "Custom paper height"))


def apply_page_orientation(paper_w, paper_h, orientation):
    """Return paper dimensions for Portrait or Horizontal orientation."""
    _finite(paper_w, "Paper width")
    _finite(paper_h, "Paper height")
    if orientation == "Horizontal":
        return max(paper_w, paper_h), min(paper_w, paper_h)
    if orientation == "Portrait":
        return min(paper_w, paper_h), max(paper_w, paper_h)
    raise NoOutputError(
        "Unknown orientation %r. Choose Portrait or Horizontal."
        % (orientation,))


def load_oriented_rgb(path):
    """Open an image, apply EXIF orientation, and return RGB image."""
    check_image_path(path)
    try:
        img = Image.open(path)
        img.load()
    except Exception as exc:
        raise NoOutputError(
            "The selected image cannot be read (%s): %s"
            % (os.path.basename(str(path)), exc))
    img = ImageOps.exif_transpose(img)
    img = img.convert("RGB")
    if img.size[0] <= 0 or img.size[1] <= 0:
        raise NoOutputError(
            "The selected image has zero size (%s x %s px); nothing to print."
            % img.size)
    return img


def save_temp_jpeg(img):
    """Save a PIL image to a temporary high-quality JPEG and return the path."""
    if img is None or img.size[0] <= 0 or img.size[1] <= 0:
        raise NoOutputError("The image to print is empty (zero size).")
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".jpg")
    tmp.close()
    try:
        img.save(tmp.name, "JPEG", quality=95)
    except Exception:
        try:
            os.remove(tmp.name)
        except Exception:
            pass
        raise
    return tmp.name


def check_image_path(path):
    """Validate an input image path selected by the user."""
    if not path or not str(path).strip():
        raise NoOutputError("No image selected. Please select a JPG or PNG image first.")
    if not os.path.isfile(path):
        raise NoOutputError(
            "The selected image does not exist (or is not a file): %s" % path)
    if os.path.splitext(path)[1].lower() not in SUPPORTED_IMAGE_EXTENSIONS:
        raise NoOutputError("Please select a JPG, JPEG, or PNG image.")


def normalize_box(box, img_w, img_h):
    """Validate a selected pixel box; reject, never silently clamp.

    A selection partly or wholly outside the image, non-finite, or
    no larger than 2 px in either dimension would scale a different
    area than the user selected, so it is refused naming the cause.
    """
    _finite(img_w, "Image width")
    _finite(img_h, "Image height")
    try:
        raw = [float(v) for v in box]
    except Exception:
        raise NoOutputError("The selected target area is not numeric: %r." % (box,))
    if len(raw) != 4 or not all(math.isfinite(v) for v in raw):
        raise NoOutputError("The selected target area must be four finite numbers.")
    x1, y1, x2, y2 = (int(round(v)) for v in raw)
    if x2 < x1:
        x1, x2 = x2, x1
    if y2 < y1:
        y1, y2 = y2, y1
    if x1 < 0 or y1 < 0 or x2 > img_w or y2 > img_h:
        raise NoOutputError(
            "The selected target area (%d,%d)-(%d,%d) lies outside the "
            "%d x %d px image. Select an area inside the image."
            % (x1, y1, x2, y2, img_w, img_h))
    if x2 - x1 <= 2 or y2 - y1 <= 2:
        raise NoOutputError(
            "Please select a larger target area (selected %d x %d px; "
            "more than 2 px each way is required)." % (x2 - x1, y2 - y1))
    return x1, y1, x2, y2


def rectangle_reference_points(x, y, w, h):
    """Return the five anchor points of a rectangle in PDF coordinates.

    ReportLab uses bottom-left page origin.  The image is still drawn from the
    bottom-left coordinate, but locate placement is calculated by matching an
    image/grid reference point to a paper reference point.
    """
    return {
        "left_bottom": (x, y),
        "right_bottom": (x + w, y),
        "left_top": (x, y + h),
        "right_top": (x + w, y + h),
        "centre": (x + w / 2.0, y + h / 2.0),
    }


def page_reference_points(paper_w, paper_h, margin):
    """Return paper reference points after accounting for margin.

    Centre uses the whole paper centre; edge/corner locate modes use the paper
    edge after the requested margin, because margin means empty paper-edge
    space.
    """
    return {
        "left_bottom": (margin, margin),
        "right_bottom": (paper_w - margin, margin),
        "left_top": (margin, paper_h - margin),
        "right_top": (paper_w - margin, paper_h - margin),
        "centre": (paper_w / 2.0, paper_h / 2.0),
    }


def clamp_rect_inside_margin(x, y, rect_w, rect_h, paper_w, paper_h, margin):
    """Clamp a rectangle/grid so it stays fully inside the margin box."""
    _finite(rect_w, "Layout width")
    _finite(rect_h, "Layout height")
    _finite(paper_w, "Paper width")
    _finite(paper_h, "Paper height")
    _finite(margin, "Margin", allow_zero=True)
    min_x = margin
    min_y = margin
    max_x = paper_w - margin - rect_w
    max_y = paper_h - margin - rect_h
    if max_x < min_x or max_y < min_y:
        raise NoOutputError("The selected print layout is larger than the printable area inside the margin.")
    return max(min_x, min(x, max_x)), max(min_y, min(y, max_y))


def locate_rect(paper_w, paper_h, rect_w, rect_h, locate, margin=0, offset_x=0, offset_y=0, custom_base_locate="Centre"):
    """Return bottom-left drawing coordinates for an image or image grid.

    Preset locate modes use anchor matching:
    - Centre, Left top, Right top, Left bottom, and Right bottom align the
      rectangle/grid anchor to the same paper anchor.

    Custom mode uses a saved base locate:
    - custom_base_locate stores the latest non-Custom locate selected by the
      user, e.g. Right top.
    - offset_x and offset_y are then applied relative to that saved base locate.
    - Selecting Custom therefore keeps the previous visible location instead of
      falling back to Centre.

    The final rectangle/grid is always clamped inside the paper margin.
    """
    _finite(paper_w, "Paper width")
    _finite(paper_h, "Paper height")
    _finite(rect_w, "Layout width")
    _finite(rect_h, "Layout height")
    _finite(margin, "Margin", allow_zero=True)
    for _v, _n in ((offset_x, "Custom offset X"), (offset_y, "Custom offset Y")):
        if isinstance(_v, bool) or not math.isfinite(float(_v)):
            raise NoOutputError("%s must be a finite number (got %r)." % (_n, _v))
    if locate not in INTERNAL_LOCATE_OPTIONS:
        raise NoOutputError(
            "Unknown locate option %r. Choose one of: %s."
            % (locate, ", ".join(LOCATE_OPTIONS)))
    if locate == "Custom" and custom_base_locate not in LOCATE_OPTIONS:
        raise NoOutputError(
            "Unknown custom base locate %r. Choose one of: %s."
            % (custom_base_locate, ", ".join(LOCATE_OPTIONS)))
    key_map = {
        "Centre": "centre",
        "Left top": "left_top",
        "Right top": "right_top",
        "Left bottom": "left_bottom",
        "Right bottom": "right_bottom",
    }
    if locate == "Custom":
        base_locate = custom_base_locate if custom_base_locate in key_map else "Centre"
        key = key_map[base_locate]
    else:
        key = key_map.get(locate, "centre")

    page_refs = page_reference_points(paper_w, paper_h, margin)
    rect_refs = rectangle_reference_points(0, 0, rect_w, rect_h)
    target_x, target_y = page_refs[key]
    ref_x, ref_y = rect_refs[key]
    x = target_x - ref_x
    y = target_y - ref_y
    if locate == "Custom":
        x += offset_x
        y += offset_y
    # Reject, do not clamp: a custom offset that pushes the layout
    # outside the margin would print at a different place than asked.
    # (Interactive dragging still constrains via clamp_rect_inside_margin
    # before it ever sets the offset.)
    eps = 1e-6
    if (x < margin - eps or y < margin - eps
            or x + rect_w > paper_w - margin + eps
            or y + rect_h > paper_h - margin + eps):
        raise NoOutputError(
            "The layout would fall outside the printable area inside "
            "the margin (custom offset %.1f, %.1f pt). Reduce the "
            "offset, margin or print size." % (offset_x, offset_y))
    return x, y


def maybe_rotate_to_fit(paper_w, paper_h, photo_w, photo_h, margin, rotate):
    _finite(paper_w, "Paper width")
    _finite(paper_h, "Paper height")
    _finite(photo_w, "Print width")
    _finite(photo_h, "Print height")
    _finite(margin, "Margin", allow_zero=True)
    if not rotate:
        return photo_w, photo_h
    usable_w = paper_w - 2 * margin
    usable_h = paper_h - 2 * margin
    if not (photo_w <= usable_w and photo_h <= usable_h) and photo_h <= usable_w and photo_w <= usable_h:
        return photo_h, photo_w
    return photo_w, photo_h

def calculate_grid_positions(paper_w, paper_h, photo_w, photo_h, margin, gap, copies, fill_page, locate="Centre", offset_x=0, offset_y=0, custom_base_locate="Centre"):
    """Calculate page/index/x/y positions for standard-print copies.

    copies      = requested image copy count (whole number >= 1, also
                  when fill_page replaces it with the per-page maximum).
    margin      = empty space that must remain between paper edge and
                  layout (0 = borderless, allowed).
    gap         = spacing between copies (0 = no gap, allowed).
    fill_page   = replace requested copies with maximum copies on one page.
    locate      = anchor preset or Custom.
    offset_x/y  = Custom offset from the saved Custom base locate, in PDF points.

    The entire used grid, not the theoretical maximum grid, is placed by locate.
    The used grid must lie inside the paper margin; out-of-margin
    layouts are rejected, never clamped.  A zero/negative/non-finite
    copy count or size, or a layout over MAX_POSITIONS, is rejected
    before any PDF is created - a blank PDF is never a success.
    """
    _finite(paper_w, "Paper width")
    _finite(paper_h, "Paper height")
    _finite(photo_w, "Print width")
    _finite(photo_h, "Print height")
    _finite(margin, "Margin", allow_zero=True)
    _finite(gap, "Gap", allow_zero=True)
    copies = parse_copies(copies)
    usable_w = paper_w - 2 * margin
    usable_h = paper_h - 2 * margin
    if usable_w <= 0 or usable_h <= 0:
        raise NoOutputError(
            "Margins are too large for the selected paper (margin %.2f pt "
            "leaves %.2f x %.2f pt printable)." % (margin, usable_w, usable_h))
    if photo_w > usable_w or photo_h > usable_h:
        raise NoOutputError(
            "The selected print size (%.2f x %.2f pt) is larger than the "
            "printable area inside the margin (%.2f x %.2f pt)."
            % (photo_w, photo_h, usable_w, usable_h))

    max_cols = int((usable_w + gap) // (photo_w + gap))
    max_rows = int((usable_h + gap) // (photo_h + gap))
    if max_cols < 1 or max_rows < 1:
        raise NoOutputError(
            "The selected print size does not fit inside the margin; "
            "no copy would be printed.")
    per_page = max_cols * max_rows
    if fill_page:
        copies = per_page
    if copies > MAX_POSITIONS:
        raise NoOutputError(
            "This layout would place %d copies (%d per page), over the "
            "%d-copy safety limit. Increase the print size or gap, or "
            "reduce copies." % (copies, per_page, MAX_POSITIONS))

    positions = []
    remaining = copies
    page = 0
    while remaining > 0:
        page_copies = min(per_page, remaining)
        used_cols = min(max_cols, page_copies)
        used_rows = int(math.ceil(page_copies / float(max_cols)))
        grid_w = used_cols * photo_w + max(0, used_cols - 1) * gap
        grid_h = used_rows * photo_h + max(0, used_rows - 1) * gap
        grid_x, grid_y_bottom = locate_rect(paper_w, paper_h, grid_w, grid_h, locate, margin, offset_x, offset_y, custom_base_locate)
        start_x = grid_x
        start_y = grid_y_bottom + grid_h - photo_h

        for slot in range(page_copies):
            row = slot // max_cols
            col = slot % max_cols
            positions.append((page, start_x + col * (photo_w + gap), start_y - row * (photo_h + gap)))
        remaining -= page_copies
        page += 1

    if not positions:
        raise NoOutputError("No copies would be printed; nothing was written.")
    return positions, per_page, max_cols, max_rows


def _validate_output_path(output_path, image_path):
    """Validate the destination before makedirs/temp/settings writes."""
    if not output_path or not str(output_path).strip():
        raise NoOutputError("Please choose an output PDF path.")
    out = str(output_path).strip()
    # Choosing the input image itself is a collision, even though
    # appending .pdf would silently write a differently-named file.
    reject_output_collisions([out], [image_path])
    if not out.lower().endswith(".pdf"):
        out += ".pdf"
    name = os.path.basename(out)
    if name.lower() == ".pdf" or not os.path.splitext(name)[0].strip(" ."):
        raise NoOutputError(
            "The output file name %r has no name before .pdf. "
            "Enter a file name." % name)
    folder = os.path.dirname(os.path.abspath(out))
    if os.path.exists(folder) and not os.path.isdir(folder):
        raise NoOutputError(
            "The output folder is not a folder: %s" % folder)
    reject_output_collisions([out], [image_path])
    return out


def _letterbox_warning(img_size, photo_w, photo_h):
    """Aspect-mismatch / resolution warnings (output itself unchanged).

    preserveAspectRatio letterboxes a mismatched image inside the
    requested rectangle, so the printed image is smaller than the
    exact size asked for.  Victor-approved default: warn with the
    effective printed size, do not stretch or crop.
    """
    warnings = []
    iw, ih = img_size
    if iw <= 0 or ih <= 0:
        return warnings
    scale = min(photo_w / float(iw), photo_h / float(ih))
    eff_w, eff_h = iw * scale, ih * scale
    if eff_w < photo_w * 0.995 or eff_h < photo_h * 0.995:
        warnings.append(
            "Aspect ratio differs: the image is letterboxed inside the "
            "requested %.2f x %.2f in, so it will print at %.2f x %.2f in. "
            "Match the print size to the image aspect for exact size."
            % (points_to_inches(photo_w), points_to_inches(photo_h),
               points_to_inches(eff_w), points_to_inches(eff_h)))
    dpi = min(iw / max(points_to_inches(eff_w), 1e-9),
              ih / max(points_to_inches(eff_h), 1e-9))
    if dpi < 150:
        warnings.append(
            "Effective resolution is about %d dpi at this print size; "
            "the print may look soft or pixelated." % int(round(dpi)))
    if photo_w < 10 or photo_h < 10:
        warnings.append(
            "Print size is very small (%.2f x %.2f in); check it is "
            "really the size you want."
            % (points_to_inches(photo_w), points_to_inches(photo_h)))
    return warnings


def create_standard_pdf(image_path, output_path, photo_w, photo_h, paper_w, paper_h, copies, fill_page, margin, gap, rotate, cut_lines, locate="Centre", offset_x=0, offset_y=0, custom_base_locate="Centre"):
    """Create the standard PDF, or reject before writing anything.

    Every parameter and the result shape (copies x positions, pages)
    are validated first; the PDF is written to a temp file, verified
    by page count, then renamed over the output, so a failure leaves
    any previous good output byte-for-byte untouched.
    """
    check_image_path(image_path)
    out = _validate_output_path(output_path, image_path)
    _finite(photo_w, "Print width")
    _finite(photo_h, "Print height")
    _finite(paper_w, "Paper width")
    _finite(paper_h, "Paper height")
    _finite(margin, "Margin", allow_zero=True)
    _finite(gap, "Gap", allow_zero=True)
    copies = parse_copies(copies)
    img = load_oriented_rgb(image_path)
    photo_w, photo_h = maybe_rotate_to_fit(paper_w, paper_h, photo_w, photo_h, margin, rotate)
    positions, per_page, cols, rows = calculate_grid_positions(paper_w, paper_h, photo_w, photo_h, margin, gap, copies, fill_page, locate, offset_x, offset_y, custom_base_locate)
    pages = positions[-1][0] + 1
    warnings = _letterbox_warning(img.size, photo_w, photo_h)
    folder = os.path.dirname(os.path.abspath(out))
    if not os.path.isdir(folder):
        os.makedirs(folder)
    tmp = save_temp_jpeg(img)
    try:
        def _write(tmp_path):
            pdf = pdf_canvas.Canvas(tmp_path, pagesize=(paper_w, paper_h))
            reader = ImageReader(tmp)
            current = 0
            for page, x, y in positions:
                while current < page:
                    pdf.showPage()
                    current += 1
                pdf.drawImage(reader, x, y, width=photo_w, height=photo_h, preserveAspectRatio=True, anchor="c", mask="auto")
                if cut_lines:
                    pdf.setLineWidth(0.25)
                    pdf.rect(x, y, photo_w, photo_h)
            pdf.save()
        write_pdf_atomically(out, _write, expected_pages=pages)
    finally:
        # Temp cleanup must never mask a successful creation.
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
    return {"output_path": out, "copies": len(positions),
            "per_page": per_page, "cols": cols, "rows": rows,
            "pages": pages, "warnings": warnings,
            "photo_points": (photo_w, photo_h)}


def calibration_scales(sel_w_px, sel_h_px, target_w, target_h, mode):
    _finite(sel_w_px, "Selected area width (px)")
    _finite(sel_h_px, "Selected area height (px)")
    _finite(target_w, "Target width")
    _finite(target_h, "Target height")
    if mode not in SCALE_MODES:
        raise NoOutputError(
            "Unknown scale mode %r. Choose one of: %s."
            % (mode, ", ".join(SCALE_MODES)))
    if mode == "Exact width and height":
        sx, sy = target_w / float(sel_w_px), target_h / float(sel_h_px)
    elif mode == "Uniform scale by height":
        sx = sy = target_h / float(sel_h_px)
    else:
        sx = sy = target_w / float(sel_w_px)
    if not (math.isfinite(sx) and math.isfinite(sy)) or sx <= 0 or sy <= 0:
        raise NoOutputError(
            "The calibration scale is not usable (%r, %r); check the "
            "selection and target size." % (sx, sy))
    return sx, sy


def create_calibrated_pdf(image_path, output_path, selection_box, target_w, target_h, paper_w, paper_h, trim, scale_mode, draw_ref, locate="Centre", offset_x=0, offset_y=0, margin=0, custom_base_locate="Centre"):
    """Create calibrated PDF by scaling the selected image area to a target real size.

    Validated before any write; temp-write, page-count verify, then
    rename, so the previous output survives any failure.
    """
    check_image_path(image_path)
    out = _validate_output_path(output_path, image_path)
    _finite(target_w, "Target width")
    _finite(target_h, "Target height")
    _finite(paper_w, "Paper width")
    _finite(paper_h, "Paper height")
    _finite(margin, "Margin", allow_zero=True)
    if selection_box is None:
        raise NoOutputError("Please drag-select the known-size target area first.")
    img = load_oriented_rgb(image_path)
    img_w, img_h = img.size
    x1, y1, x2, y2 = normalize_box(selection_box, img_w, img_h)
    sel_w = x2 - x1
    sel_h = y2 - y1
    sx, sy = calibration_scales(sel_w, sel_h, target_w, target_h, scale_mode)
    warnings = []
    if trim:
        out_img = img.crop((x1, y1, x2, y2))
        draw_w = sel_w * sx
        draw_h = sel_h * sy
        draw_x, draw_y = locate_rect(paper_w, paper_h, draw_w, draw_h, locate, margin, offset_x, offset_y, custom_base_locate)
        ref_rect = (draw_x, draw_y, draw_w, draw_h)
    else:
        out_img = img
        draw_w = img_w * sx
        draw_h = img_h * sy
        selected_left = x1 * sx
        selected_bottom = draw_h - (y2 * sy)
        selected_w = sel_w * sx
        selected_h = sel_h * sy
        ref_x, ref_y = locate_rect(paper_w, paper_h, selected_w, selected_h, locate, margin, offset_x, offset_y, custom_base_locate)
        draw_x = ref_x - selected_left
        draw_y = ref_y - selected_bottom
        ref_rect = (draw_x + selected_left, draw_y + selected_bottom, selected_w, selected_h)
        # Full-image mode: content outside the page is clipped.  Say so
        # with the visible fraction instead of succeeding silently
        # (this warning lived in a dead duplicate definition before).
        vis_w = max(0.0, min(draw_x + draw_w, paper_w) - max(draw_x, 0.0))
        vis_h = max(0.0, min(draw_y + draw_h, paper_h) - max(draw_y, 0.0))
        if draw_w > 0 and draw_h > 0 and (vis_w < draw_w - 1e-6 or vis_h < draw_h - 1e-6):
            warnings.append(
                "Scaled output is larger than the paper: about %.0f%% of "
                "the full image is on the page and the rest is clipped. "
                "The selected reference area is fully on the page; use "
                "Trim to print only the selection."
                % (100.0 * vis_w * vis_h / (draw_w * draw_h)))
    if not (math.isfinite(draw_w) and math.isfinite(draw_h)) or draw_w <= 0 or draw_h <= 0:
        raise NoOutputError("The calibrated output size is zero or not finite; nothing was written.")
    folder = os.path.dirname(os.path.abspath(out))
    if not os.path.isdir(folder):
        os.makedirs(folder)
    tmp = save_temp_jpeg(out_img)
    try:
        def _write(tmp_path):
            pdf = pdf_canvas.Canvas(tmp_path, pagesize=(paper_w, paper_h))
            reader = ImageReader(tmp)
            pdf.drawImage(reader, draw_x, draw_y, width=draw_w, height=draw_h, preserveAspectRatio=False, mask="auto")
            if draw_ref:
                pdf.setLineWidth(0.35)
                pdf.rect(ref_rect[0], ref_rect[1], ref_rect[2], ref_rect[3])
            pdf.save()
        write_pdf_atomically(out, _write, expected_pages=1)
    finally:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
    return {"output_path": out, "draw_points": (draw_w, draw_h),
            "reference_points": (sel_w * sx, sel_h * sy),
            "pages": 1, "warnings": warnings}


class AutoScrollbar(tk.Scrollbar):
    def set(self, first, last):
        first_f = float(first)
        last_f = float(last)
        if first_f <= 0.0 and last_f >= 1.0:
            self.grid_remove()
        else:
            self.grid()
        tk.Scrollbar.set(self, first, last)


class ScrollableFrame(tk.Frame):
    """Scrollable frame with reliable auto-hide vertical and horizontal scrollbars."""
    def __init__(self, parent, app, *args, **kwargs):
        tk.Frame.__init__(self, parent, *args, **kwargs)
        self.app = app
        self.canvas = tk.Canvas(self, highlightthickness=0, bd=0)
        self.vbar = AutoScrollbar(self, orient="vertical", command=self.canvas.yview)
        self.hbar = AutoScrollbar(self, orient="horizontal", command=self.canvas.xview)
        self.canvas.configure(yscrollcommand=self.vbar.set, xscrollcommand=self.hbar.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.vbar.grid(row=0, column=1, sticky="ns")
        self.hbar.grid(row=1, column=0, sticky="ew")
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self.inner = tk.Frame(self.canvas)
        self.window_id = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", self._update_scroll_region)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind("<Enter>", self._bind_wheel)
        self.canvas.bind("<Leave>", self._unbind_wheel)

    def _update_scroll_region(self, event=None):
        self.canvas.update_idletasks()
        # v4 fix: use the inner frame requested size as the source of truth.
        # This fixes the calibrated tab bottom being unreachable on small screens.
        req_w = max(self.inner.winfo_reqwidth(), self.canvas.winfo_width())
        req_h = max(self.inner.winfo_reqheight(), self.canvas.winfo_height())
        self.canvas.configure(scrollregion=(0, 0, req_w, req_h))
        self.vbar.set(*self.canvas.yview())
        self.hbar.set(*self.canvas.xview())

    def _on_canvas_configure(self, event=None):
        req_width = self.inner.winfo_reqwidth()
        canvas_width = self.canvas.winfo_width()
        # Expand horizontally only when content is narrower. Never force height;
        # this is what allows the vertical scrollbar to appear when needed.
        self.canvas.itemconfigure(self.window_id, width=max(req_width, canvas_width))
        self._update_scroll_region()

    def _bind_wheel(self, event=None):
        self.canvas.bind_all("<MouseWheel>", self._on_mousewheel)
        self.canvas.bind_all("<Button-4>", self._on_linux_up)
        self.canvas.bind_all("<Button-5>", self._on_linux_down)

    def _unbind_wheel(self, event=None):
        self.canvas.unbind_all("<MouseWheel>")
        self.canvas.unbind_all("<Button-4>")
        self.canvas.unbind_all("<Button-5>")

    def _on_mousewheel(self, event):
        if event.state & 0x0001:  # Shift = horizontal scroll
            self.canvas.xview_scroll(int(-1 * (event.delta / 120)), "units")
        else:
            self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def _on_linux_up(self, event):
        self.canvas.yview_scroll(-3, "units")

    def _on_linux_down(self, event):
        self.canvas.yview_scroll(3, "units")

    def apply_theme(self):
        t = self.app.theme
        self.configure(bg=t["bg"])
        self.canvas.configure(bg=t["bg"])
        self.inner.configure(bg=t["bg"])
        self.vbar.configure(bg=t["button_bg"], troughcolor=t["panel_alt"], activebackground=t["accent"])
        self.hbar.configure(bg=t["button_bg"], troughcolor=t["panel_alt"], activebackground=t["accent"])
        self._update_scroll_region()


class PrintAtSizeApp(tk.Tk):
    def __init__(self):
        tk.Tk.__init__(self)
        self.title("Print At Exact Size")
        self.geometry("1220x800")
        self.minsize(760, 520)
        self.settings = self.load_settings()
        self.theme = DARK_THEME if self.settings.get("dark_mode", False) else LIGHT_THEME
        self.style = ttk.Style(self)
        self.font_family = self.detect_font()
        self.user_presets = self.settings.get("user_presets", {"Print size": {}, "Paper": {}})
        self.enabled_presets = self.settings.get("enabled_presets", {})
        self.preset_order = self.settings.get("preset_order", {})
        self.tk_widgets = []
        self.panels = []
        self.canvases = []
        self.scroll_pages = []
        self.option_menus = []
        self.preset_menus = {}
        self.action_buttons = []

        self.image_path = tk.StringVar()
        self.output_standard = tk.StringVar(value=os.path.abspath("print_at_size.pdf"))
        self.output_calibrated = tk.StringVar(value=os.path.abspath("calibrated_print.pdf"))
        default_dir = get_app_dir()
        self.output_standard_dir = tk.StringVar(value=default_dir)
        self.output_standard_name = tk.StringVar(value="print_at_size.pdf")
        self.output_calibrated_dir = tk.StringVar(value=default_dir)
        self.output_calibrated_name = tk.StringVar(value="calibrated_print.pdf")
        self.output_standard_same_input = tk.BooleanVar(value=True)
        self.output_calibrated_same_input = tk.BooleanVar(value=True)
        self.original_image = None
        self._loaded_image_path = ""
        self.std_img_tk = None
        self.cal_img_tk = None

        self.size_preset = tk.StringVar(value="4 x 6 in")
        self.size_w = tk.StringVar(value="4")
        self.size_h = tk.StringVar(value="6")
        self.size_unit = tk.StringVar(value="in")
        self.std_paper = tk.StringVar(value="A4")
        self.std_paper_w = tk.StringVar(value="210")
        self.std_paper_h = tk.StringVar(value="297")
        self.std_paper_unit = tk.StringVar(value="mm")
        self.copies = tk.StringVar(value="1")
        self.fill_page = tk.BooleanVar(value=False)
        self.margin = tk.StringVar(value="5")
        self.margin_unit = tk.StringVar(value="mm")
        self.gap = tk.StringVar(value="3")
        self.gap_unit = tk.StringVar(value="mm")
        self.rotate = tk.BooleanVar(value=True)
        self.cut_lines = tk.BooleanVar(value=False)
        self.locate = tk.StringVar(value="Centre")
        self.custom_base_locate = tk.StringVar(value="Centre")
        self.orientation = tk.StringVar(value="Portrait")
        self.print_offset_x = tk.DoubleVar(value=0.0)
        self.print_offset_y = tk.DoubleVar(value=0.0)

        self.target_size_preset = tk.StringVar(value="Custom")
        self.target_w = tk.StringVar(value="90")
        self.target_h = tk.StringVar(value="45")
        self.target_unit = tk.StringVar(value="mm")
        self.cal_paper = tk.StringVar(value="A4")
        self.cal_paper_w = tk.StringVar(value="210")
        self.cal_paper_h = tk.StringVar(value="297")
        self.cal_paper_unit = tk.StringVar(value="mm")
        self.cal_orientation = tk.StringVar(value="Portrait")
        self.trim = tk.BooleanVar(value=False)
        self.scale_mode = tk.StringVar(value="Uniform scale by width")
        self.draw_ref = tk.BooleanVar(value=False)

        self.dark_mode = tk.BooleanVar(value=bool(self.settings.get("dark_mode", False)))
        self.status = tk.StringVar(value="Ready. Select an image to begin.")
        self.std_info = tk.StringVar(value="No image selected.")
        self.cal_info = tk.StringVar(value="Drag-select a known-size area.")

        self.display_scale = 1.0
        self.display_offset_x = 0
        self.display_offset_y = 0
        self.zoom = 1.0
        self.zoom_text = tk.StringVar(value="100%")
        self.selection_start = None
        self.selection_end = None
        self.drag_action = None
        self.drag_handle = None
        self.drag_start = None
        self.drag_original = None
        self.anchor = tk.StringVar(value="Top-left")
        self.sel_x = tk.StringVar(value="")
        self.sel_y = tk.StringVar(value="")
        self.sel_w = tk.StringVar(value="")
        self.sel_h = tk.StringVar(value="")
        self.nudge = tk.StringVar(value="10")

        self.apply_saved_settings_to_vars()
        self.build_ui()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.configure_theme()
        self.bind_live_updates()
        self.apply_size_preset()
        self.apply_std_paper()
        self.apply_cal_paper()
        self.rebuild_preset_menus()
        # Activate image drag-and-drop only after the OS window exists.
        self.after(400, self._activate_drag_drop)
        if getattr(self, "_settings_load_error", None):
            self.status.set(self._settings_load_error)

    # ------------------------------------------------------------------
    # Settings and presets
    # ------------------------------------------------------------------
    def load_settings(self):
        self._settings_load_error = None
        try:
            if os.path.exists(SETTINGS_FILE):
                with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        return data
                    self._settings_load_error = (
                        "Settings file was not a JSON object; defaults "
                        "are in use and the file was left untouched.")
        except Exception as exc:
            self._settings_load_error = (
                "Settings could not be read (%s); defaults are in use "
                "and the file was left untouched." % exc)
        return {}

    def save_settings(self):
        """Atomically persist settings; report failure, never swallow it.

        Returns True on success.  The previous settings file is only
        replaced after the new one is fully written (temp + rename).
        """
        payload = {
            "app_name": APP_NAME,
            "app_version": APP_VERSION,
            "dark_mode": self.dark_mode.get(),
            "last_parameters": self.collect_last_parameters(),
            "user_presets": self.user_presets,
            "enabled_presets": self.enabled_presets,
            "preset_order": self.preset_order,
        }
        folder = os.path.dirname(os.path.abspath(SETTINGS_FILE))
        tmp = None
        try:
            fd, tmp = tempfile.mkstemp(
                prefix=".__print_at_size_settings_", suffix=".json", dir=folder)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2, sort_keys=True)
            os.replace(tmp, SETTINGS_FILE)
            return True
        except Exception as exc:
            try:
                if tmp and os.path.exists(tmp):
                    os.remove(tmp)
            except Exception:
                pass
            try:
                self.status.set("Settings could not be saved: %s" % exc)
            except Exception:
                pass
            return False

    def collect_last_parameters(self):
        return {
            "output_standard_dir": self.output_standard_dir.get(), "output_standard_name": self.output_standard_name.get(),
            "output_calibrated_dir": self.output_calibrated_dir.get(), "output_calibrated_name": self.output_calibrated_name.get(),
            "output_standard_same_input": self.output_standard_same_input.get(),
            "output_calibrated_same_input": self.output_calibrated_same_input.get(),
            "size_preset": self.size_preset.get(),
            "target_size_preset": self.target_size_preset.get(),
            "size_w": self.size_w.get(), "size_h": self.size_h.get(), "size_unit": self.size_unit.get(),
            "std_paper": self.std_paper.get(), "std_paper_w": self.std_paper_w.get(), "std_paper_h": self.std_paper_h.get(), "std_paper_unit": self.std_paper_unit.get(),
            "copies": self.copies.get(), "fill_page": self.fill_page.get(),
            "margin": self.margin.get(), "margin_unit": self.margin_unit.get(),
            "gap": self.gap.get(), "gap_unit": self.gap_unit.get(),
            "rotate": self.rotate.get(), "cut_lines": self.cut_lines.get(),
            "locate": self.locate.get(), "custom_base_locate": self.custom_base_locate.get(), "orientation": self.orientation.get(), "print_offset_x": self.print_offset_x.get(), "print_offset_y": self.print_offset_y.get(),
            "target_w": self.target_w.get(), "target_h": self.target_h.get(), "target_unit": self.target_unit.get(),
            "cal_paper": self.cal_paper.get(), "cal_paper_w": self.cal_paper_w.get(), "cal_paper_h": self.cal_paper_h.get(), "cal_paper_unit": self.cal_paper_unit.get(), "cal_orientation": self.cal_orientation.get(),
            "trim": self.trim.get(), "scale_mode": self.scale_mode.get(), "draw_ref": self.draw_ref.get(),
            "zoom": self.zoom, "anchor": self.anchor.get(), "nudge": self.nudge.get(),
        }

    def apply_saved_settings_to_vars(self):
        params = self.settings.get("last_parameters", {})
        if not isinstance(params, dict):
            return
        string_vars = {
            "output_standard_dir": self.output_standard_dir, "output_standard_name": self.output_standard_name, "output_calibrated_dir": self.output_calibrated_dir, "output_calibrated_name": self.output_calibrated_name,
            "size_preset": self.size_preset, "target_size_preset": self.target_size_preset,
            "size_w": self.size_w, "size_h": self.size_h, "size_unit": self.size_unit,
            "std_paper": self.std_paper, "std_paper_w": self.std_paper_w, "std_paper_h": self.std_paper_h, "std_paper_unit": self.std_paper_unit,
            "copies": self.copies, "margin": self.margin, "margin_unit": self.margin_unit, "gap": self.gap, "gap_unit": self.gap_unit,
            "locate": self.locate, "custom_base_locate": self.custom_base_locate, "orientation": self.orientation,
            "target_w": self.target_w, "target_h": self.target_h, "target_unit": self.target_unit,
            "cal_paper": self.cal_paper, "cal_paper_w": self.cal_paper_w, "cal_paper_h": self.cal_paper_h, "cal_paper_unit": self.cal_paper_unit, "cal_orientation": self.cal_orientation,
            "scale_mode": self.scale_mode, "anchor": self.anchor, "nudge": self.nudge,
        }
        bool_vars = {"output_standard_same_input": self.output_standard_same_input, "output_calibrated_same_input": self.output_calibrated_same_input, "fill_page": self.fill_page, "rotate": self.rotate, "cut_lines": self.cut_lines, "trim": self.trim, "draw_ref": self.draw_ref}
        for key, var in string_vars.items():
            if key in params:
                try: var.set(params[key])
                except Exception: pass
        for key, var in bool_vars.items():
            if key in params:
                try: var.set(bool(params[key]))
                except Exception: pass
        try:
            _zoom = float(params.get("zoom", self.zoom))
            if math.isfinite(_zoom) and _zoom > 0:
                self.zoom = _zoom
        except Exception: pass
        for _key, _var in (("print_offset_x", self.print_offset_x),
                           ("print_offset_y", self.print_offset_y)):
            try:
                _val = float(params.get(_key, 0.0))
                if math.isfinite(_val):
                    _var.set(_val)
            except Exception: pass

        if self.custom_base_locate.get() not in LOCATE_OPTIONS:
            self.custom_base_locate.set("Centre")
        if self.locate.get() != "Custom":
            self.custom_base_locate.set(self.locate.get())

    def builtin_preset_names(self, category):
        if category == "Print size":
            return [n for n in PRESET_SIZES.keys() if n != "Custom"]
        if category == "Paper":
            return [n for n in PAPER_SIZES.keys() if n != "Custom"]
        return []

    def all_preset_names(self, category, include_custom=False):
        base = self.builtin_preset_names(category) + sorted(self.user_presets.get(category, {}).keys())
        ordered = []
        for name in self.preset_order.get(category, []):
            if name in base and name not in ordered:
                ordered.append(name)
        for name in base:
            if name not in ordered:
                ordered.append(name)
        if include_custom:
            ordered.append("Custom")
        return ordered

    def is_preset_enabled(self, category, name):
        if name == "Custom":
            return True
        return bool(self.enabled_presets.get(category, {}).get(name, True))

    def set_preset_enabled(self, category, name, enabled):
        if name != "Custom":
            self.enabled_presets.setdefault(category, {})[name] = bool(enabled)

    def get_enabled_preset_names(self, category):
        enabled = [n for n in self.all_preset_names(category, include_custom=False) if self.is_preset_enabled(category, n)]
        enabled.append("Custom")
        return enabled

    def preset_option(self, parent, key, var, values, command=None, width=16):
        om = self.option(parent, var, values, command, width=width)
        self.preset_menus[key] = (om, var, command)
        return om

    def rebuild_preset_menus(self):
        menu_defs = {
            "print_size": ("Print size", self.size_preset, self.apply_size_preset),
            "target_size": ("Print size", self.target_size_preset, self.apply_target_size_preset),
            "std_paper": ("Paper", self.std_paper, self.apply_std_paper),
            "cal_paper": ("Paper", self.cal_paper, self.apply_cal_paper),
        }
        for key, (category, var, cmd) in menu_defs.items():
            if key not in self.preset_menus:
                continue
            om = self.preset_menus[key][0]
            menu = om["menu"]
            menu.delete(0, "end")
            values = self.get_enabled_preset_names(category)
            for value in values:
                menu.add_command(label=value, command=lambda v=value, vv=var, cc=cmd: (vv.set(v), cc() if cc else None))
            if var.get() not in values:
                var.set("Custom")
        self.configure_theme()

    def update_output_paths_from_input(self):
        image = self.image_path.get().strip()
        if image:
            folder = os.path.dirname(image)
            base = os.path.splitext(os.path.basename(image))[0]
        else:
            folder = get_app_dir()
            base = "output"
        if self.output_standard_same_input.get():
            self.output_standard_dir.set(folder)
            self.output_standard_name.set(base + "_print_at_size.pdf")
        if self.output_calibrated_same_input.get():
            self.output_calibrated_dir.set(folder)
            self.output_calibrated_name.set(base + "_calibrated.pdf")
        self.compose_output_path(self.output_standard)
        self.compose_output_path(self.output_calibrated)


    def _validate_preset_data(self, category, data):
        """Reject a preset whose values would fail at generation time."""
        if not isinstance(data, dict):
            raise NoOutputError("Preset data is not an object.")
        if category == "Print size":
            parse_length(data.get("size_w"), data.get("size_unit"), "Preset size width")
            parse_length(data.get("size_h"), data.get("size_unit"), "Preset size height")
        elif category == "Paper":
            for prefix, label in (("std_paper", "Standard paper"),
                                  ("cal_paper", "Calibrated paper")):
                if prefix + "_w" in data or prefix + "_h" in data:
                    parse_length(data.get(prefix + "_w"), data.get(prefix + "_unit"), label + " width")
                    parse_length(data.get(prefix + "_h"), data.get(prefix + "_unit"), label + " height")
        else:
            raise NoOutputError("Unknown preset category %r." % (category,))
        return data

    def collect_current_preset_data(self, category):
        if category == "Print size":
            return {"size_w": self.size_w.get(), "size_h": self.size_h.get(), "size_unit": self.size_unit.get()}
        if category == "Paper":
            return {"std_paper_w": self.std_paper_w.get(), "std_paper_h": self.std_paper_h.get(), "std_paper_unit": self.std_paper_unit.get(), "cal_paper_w": self.cal_paper_w.get(), "cal_paper_h": self.cal_paper_h.get(), "cal_paper_unit": self.cal_paper_unit.get()}
        return {}

    def edit_user_preset_dialog(self, category, name):
        if name not in self.user_presets.get(category, {}):
            messagebox.showinfo("Built-in preset", "Only user presets can be edited. Built-in presets can be enabled, disabled, or moved.", parent=self)
            return
        data = dict(self.user_presets[category][name])
        dlg = tk.Toplevel(self); dlg.title("Edit preset - {}".format(name)); dlg.geometry("420x300"); dlg.transient(self); dlg.grab_set()
        t = self.theme; dlg.configure(bg=t["panel"])
        fields = []
        if category == "Print size":
            fields = [("size_w","Size width"),("size_h","Size height"),("size_unit","Size unit")]
        elif category == "Paper":
            fields = [("std_paper_w","Standard width"),("std_paper_h","Standard height"),("std_paper_unit","Standard unit"),("cal_paper_w","Calibrated width"),("cal_paper_h","Calibrated height"),("cal_paper_unit","Calibrated unit")]
        vars_ = {}
        body = tk.Frame(dlg, bg=t["panel"], padx=12, pady=12); body.pack(fill="both", expand=True)
        for r,(key,label) in enumerate(fields):
            tk.Label(body, text=label, bg=t["panel"], fg=t["text"]).grid(row=r, column=0, sticky="w", pady=4)
            vars_[key] = tk.StringVar(value=str(data.get(key,"")))
            unit_menu = tk.OptionMenu(body, vars_[key], "mm", "cm", "in") if key.endswith("_unit") else None
            if unit_menu:
                unit_menu.configure(bg=t["button_bg"], fg=t["button_fg"], activebackground=t["accent"], activeforeground=t["accent_text"], highlightthickness=0)
                unit_menu.grid(row=r, column=1, sticky="w", pady=4, padx=(8,0))
            else:
                tk.Entry(body, textvariable=vars_[key], bg=t["entry_bg"], fg=t["entry_fg"], insertbackground=t["entry_fg"]).grid(row=r, column=1, sticky="ew", pady=4, padx=(8,0))
        body.columnconfigure(1, weight=1)
        def save_edit():
            for key,var in vars_.items(): data[key]=var.get()
            try:
                self._validate_preset_data(category, data)
            except Exception as exc:
                messagebox.showerror("Invalid preset", str(exc), parent=dlg); return
            self.user_presets[category][name]=data
            if not self.save_settings():
                messagebox.showerror("Preset not saved", "The preset could not be written to the settings file.", parent=dlg); return
            self.rebuild_preset_menus(); dlg.destroy()
        tk.Button(body, text="Save", command=save_edit, bg=t["button_bg"], fg=t["button_fg"]).grid(row=len(fields), column=0, pady=(12,0))
        tk.Button(body, text="Cancel", command=dlg.destroy, bg=t["button_bg"], fg=t["button_fg"]).grid(row=len(fields), column=1, pady=(12,0), sticky="e")

    def open_presets_dialog(self):
        dlg = tk.Toplevel(self); dlg.title("Presets settings"); dlg.geometry("640x520"); dlg.transient(self); dlg.grab_set()
        t = self.theme; dlg.configure(bg=t["panel"])
        category_var = tk.StringVar(value="Print size"); name_var = tk.StringVar(value="")
        top = tk.Frame(dlg, bg=t["panel"], padx=12, pady=12); top.pack(fill="both", expand=True)
        tk.Label(top, text="Enable/disable, reorder, create, and edit user presets. Custom is not shown here because it means no preset.", bg=t["panel"], fg=t["text"], font=(self.font_family,10,"bold")).pack(anchor="w", pady=(0,8))
        row = tk.Frame(top, bg=t["panel"]); row.pack(fill="x", pady=(0,8))
        tk.Label(row, text="Category", bg=t["panel"], fg=t["text"]).pack(side="left")
        tk.OptionMenu(row, category_var, *PRESET_CATEGORIES).pack(side="left", padx=(8,0))
        tk.Label(row, text="New preset name", bg=t["panel"], fg=t["text"]).pack(side="left", padx=(18,0))
        tk.Entry(row, textvariable=name_var, bg=t["entry_bg"], fg=t["entry_fg"], insertbackground=t["entry_fg"]).pack(side="left", fill="x", expand=True, padx=(8,0))
        list_frame = tk.Frame(top, bg=t["panel"]); list_frame.pack(fill="both", expand=True)
        listbox = tk.Listbox(list_frame, bg=t["entry_bg"], fg=t["entry_fg"], selectbackground=t["accent"], selectforeground=t["accent_text"])
        listbox.pack(side="left", fill="both", expand=True)
        sb = tk.Scrollbar(list_frame, orient="vertical", command=listbox.yview); sb.pack(side="right", fill="y"); listbox.configure(yscrollcommand=sb.set)
        def display_name(category, name):
            state = "on" if self.is_preset_enabled(category, name) else "off"
            typ = "built-in" if name in self.builtin_preset_names(category) else "user"
            return "[{}] {} ({})".format(state, name, typ)
        def refresh(*args):
            listbox.delete(0,"end"); cat=category_var.get()
            for name in self.all_preset_names(cat, include_custom=False): listbox.insert("end", display_name(cat,name))
        def selected_index_name():
            sel=listbox.curselection(); cat=category_var.get(); names=self.all_preset_names(cat, include_custom=False)
            if not sel: return None, ""
            idx=sel[0]; return idx, names[idx] if idx < len(names) else ""
        def toggle_selected():
            cat=category_var.get(); idx,name=selected_index_name()
            if not name: return
            self.set_preset_enabled(cat,name,not self.is_preset_enabled(cat,name)); self.save_settings(); self.rebuild_preset_menus(); refresh(); listbox.selection_set(idx)
        def move(delta):
            cat=category_var.get(); idx,name=selected_index_name(); names=self.all_preset_names(cat, include_custom=False)
            if not name: return
            new_idx=idx+delta
            if new_idx<0 or new_idx>=len(names): return
            names[idx],names[new_idx]=names[new_idx],names[idx]; self.preset_order[cat]=names; self.save_settings(); self.rebuild_preset_menus(); refresh(); listbox.selection_set(new_idx)
        def create_user():
            cat=category_var.get(); name=name_var.get().strip()
            if not name: messagebox.showerror("Missing name","Please enter a preset name.", parent=dlg); return
            if name == "Custom": messagebox.showerror("Invalid name","Custom is reserved.", parent=dlg); return
            if name in self.builtin_preset_names(cat): messagebox.showerror("Invalid name","'%s' is a built-in preset name. Choose a different name."%name, parent=dlg); return
            if name in self.user_presets.get(cat,{}): messagebox.showerror("Duplicate preset","A user preset named '%s' already exists; it was not overwritten. Edit it or choose a different name."%name, parent=dlg); return
            try:
                data=self._validate_preset_data(cat,self.collect_current_preset_data(cat))
            except Exception as exc:
                messagebox.showerror("Invalid preset values",str(exc), parent=dlg); return
            self.user_presets.setdefault(cat,{})[name]=data; self.set_preset_enabled(cat,name,True)
            order=self.all_preset_names(cat, include_custom=False); self.preset_order[cat]=order
            self.save_settings(); self.rebuild_preset_menus(); refresh()
        def edit_selected():
            cat=category_var.get(); idx,name=selected_index_name()
            if name: self.edit_user_preset_dialog(cat,name); refresh()
        def delete_user():
            cat=category_var.get(); idx,name=selected_index_name()
            if not name: return
            if name in self.builtin_preset_names(cat): messagebox.showinfo("Built-in preset","Built-in presets cannot be deleted. Disable it instead.",parent=dlg); return
            if messagebox.askyesno("Delete preset","Delete user preset '{}'?".format(name),parent=dlg):
                del self.user_presets[cat][name]; self.preset_order[cat]=[n for n in self.preset_order.get(cat,[]) if n!=name]; self.save_settings(); self.rebuild_preset_menus(); refresh()
        btns=tk.Frame(top,bg=t["panel"]); btns.pack(fill="x", pady=(10,0))
        for label,cmd in [("On/off",toggle_selected),("Move up",lambda:move(-1)),("Move down",lambda:move(1)),("Create",create_user),("Edit",edit_selected),("Delete user",delete_user),("Close",dlg.destroy)]:
            tk.Button(btns,text=label,command=cmd,bg=t["button_bg"],fg=t["button_fg"],activebackground=t["accent"],activeforeground=t["accent_text"]).pack(side="left",padx=(0,6))
        def move_selected_by_keyboard(event):
            if event.keysym == "Up":
                move(-1); return "break"
            if event.keysym == "Down":
                move(1); return "break"

        drag_state = {"index": None}
        def on_drag_start(event):
            drag_state["index"] = listbox.nearest(event.y)
        def on_drag_motion(event):
            old = drag_state.get("index")
            new = listbox.nearest(event.y)
            cat = category_var.get()
            names = self.all_preset_names(cat, include_custom=False)
            if old is None or old == new or old < 0 or new < 0 or old >= len(names) or new >= len(names):
                return
            item = names.pop(old); names.insert(new, item)
            self.preset_order[cat] = names
            drag_state["index"] = new
            self.save_settings(); self.rebuild_preset_menus(); refresh(); listbox.selection_set(new)

        listbox.bind("<Up>", move_selected_by_keyboard)
        listbox.bind("<Down>", move_selected_by_keyboard)
        listbox.bind("<ButtonPress-1>", on_drag_start)
        listbox.bind("<B1-Motion>", on_drag_motion)
        category_var.trace("w", refresh); refresh()

    def on_close(self):
        self.save_settings(); self.destroy()

    def detect_font(self):
        try:
            available = set(tkfont.families())
        except Exception:
            available = set()
        for f in ("Segoe UI Variable", "Segoe UI", "Arial", "Helvetica"):
            if f in available:
                return f
        return "TkDefaultFont"

    def build_ui(self):
        self.root_frame = tk.Frame(self)
        self.root_frame.pack(fill="both", expand=True)
        header = tk.Frame(self.root_frame)
        header.pack(fill="x", padx=14, pady=(14, 10))
        self.panels.extend([self.root_frame, header])
        self.label(header, "Print At Exact Size", kind="title").pack(side="left")
        self.check(header, "Dark mode", self.dark_mode, self.toggle_dark_mode).pack(side="right")

        img_row = self.panel(self.root_frame)
        img_row.pack(fill="x", padx=14, pady=(0, 10))
        self.label(img_row, "Image", kind="heading").pack(side="left", padx=(0, 8))
        self.entry(img_row, self.image_path).pack(side="left", fill="x", expand=True)
        self.button(img_row, "Browse", self.browse_image).pack(side="left", padx=(8, 0))
        self.button(img_row, "Presets settings", self.open_presets_dialog).pack(side="left", padx=(8, 0))
        self.label(img_row, "or drag & drop a JPG/PNG anywhere", kind="muted").pack(side="left", padx=(10, 0))

        self.notebook = ttk.Notebook(self.root_frame)
        self.notebook.pack(fill="both", expand=True, padx=14)
        self.tab_std = tk.Frame(self.notebook)
        self.tab_cal = tk.Frame(self.notebook)
        self.panels.extend([self.tab_std, self.tab_cal])
        self.notebook.add(self.tab_std, text="Standard print")
        self.notebook.add(self.tab_cal, text="Calibrated target area")
        self.build_standard_tab()
        self.build_calibration_tab()

        status = self.panel(self.root_frame)
        status.pack(fill="x", padx=14, pady=(10, 14))
        self.label(status, var=self.status, kind="muted").pack(side="left")
        self.label(status, "Print PDF at 100% / Actual Size", kind="accent").pack(side="right")

    def panel(self, parent, alt=False):
        f = tk.Frame(parent, bd=1, relief="solid", padx=12, pady=12)
        self.panels.append(f)
        return f

    def label(self, parent, text=None, var=None, kind="normal", wraplength=0):
        kwargs = {"textvariable": var} if var is not None else {"text": text}
        w = tk.Label(parent, anchor="w", justify="left", wraplength=wraplength, **kwargs)
        w._ui_kind = kind
        self.tk_widgets.append(w)
        return w

    def entry(self, parent, var, width=None):
        w = tk.Entry(parent, textvariable=var, width=width or 10, relief="solid", bd=1)
        self.tk_widgets.append(w)
        return w

    def button(self, parent, text, command):
        w = tk.Button(parent, text=text, command=command, relief="raised", bd=1, padx=10, pady=5)
        self.tk_widgets.append(w)
        return w

    def check(self, parent, text, variable, command=None):
        w = tk.Checkbutton(parent, text=text, variable=variable, command=command, anchor="w")
        self.tk_widgets.append(w)
        return w

    def option(self, parent, var, values, command=None, width=16):
        if command is None:
            om = tk.OptionMenu(parent, var, *values)
        else:
            om = tk.OptionMenu(parent, var, *values, command=lambda _v: command())
        om.configure(width=width, relief="solid", bd=1, highlightthickness=0)
        self.tk_widgets.append(om)
        self.option_menus.append(om)
        return om

    def two_column_body(self, parent):
        scroll = ScrollableFrame(parent, self)
        scroll.pack(fill="both", expand=True)
        self.scroll_pages.append(scroll)
        body = tk.Frame(scroll.inner)
        body.pack(anchor="nw", fill="both", expand=True, padx=10, pady=10)
        self.panels.append(body)
        controls = self.panel(body)
        controls.pack(side="left", fill="y", padx=(0, 12), anchor="n")
        controls.configure(width=430)
        # v4 fix: keep height propagation enabled so the calibrated tab
        # reports its full height to the scroll container.
        preview = self.panel(body)
        preview.pack(side="left", fill="both", expand=True, anchor="n")
        # v4 fix: use a useful initial preview size but do not lock
        # geometry propagation, otherwise the scroll region may be too short.
        preview.configure(width=650, height=720)
        return controls, preview


    def standard_layout_bbox(self, locate=None, offset_x=None, offset_y=None, custom_base_locate=None):
        """Return the active standard layout bounding box in PDF coordinates."""
        photo_w, photo_h, paper_w, paper_h, margin, positions, per_page, cols, rows = self.get_std_layout_values()
        # v15.4.1 fix: the helper returns nine values (grid results included).
        # Gap and copies are re-read from the controls because the bbox below
        # recomputes placement with the requested locate/offset arguments.
        gap = parse_length(self.gap.get(), self.gap_unit.get(), "Gap", allow_zero=True)
        copies = parse_copies(self.copies.get())
        del positions, per_page, cols, rows
        photo_w, photo_h = maybe_rotate_to_fit(paper_w, paper_h, photo_w, photo_h, margin, self.rotate.get())
        use_locate = self.locate.get() if locate is None else locate
        use_offset_x = self.print_offset_x.get() if offset_x is None else offset_x
        use_offset_y = self.print_offset_y.get() if offset_y is None else offset_y
        use_base = self.custom_base_locate.get() if custom_base_locate is None else custom_base_locate
        positions, per_page, cols, rows = calculate_grid_positions(paper_w, paper_h, photo_w, photo_h, margin, gap, copies, self.fill_page.get(), use_locate, use_offset_x, use_offset_y, use_base)
        first_page = [p for p in positions if p[0] == 0]
        min_x = min(p[1] for p in first_page)
        min_y = min(p[2] for p in first_page)
        max_x = max(p[1] + photo_w for p in first_page)
        max_y = max(p[2] + photo_h for p in first_page)
        return min_x, min_y, max_x, max_y


    def move_print_location_by_points(self, dx, dy):
        """Move the visible standard layout from the current saved locate base.

        The first mouse drag or arrow-key nudge from a preset stores that preset
        as custom_base_locate. Custom then means "that saved locate + offset",
        not Centre + offset. This preserves the previous visible location.
        """
        try:
            current_locate = self.locate.get()
            if current_locate != "Custom":
                self.custom_base_locate.set(current_locate)
            base_locate = self.custom_base_locate.get()
            current_box = self.standard_layout_bbox(current_locate, self.print_offset_x.get(), self.print_offset_y.get(), base_locate)
            base_box = self.standard_layout_bbox("Custom", 0.0, 0.0, base_locate)
            paper_w, paper_h = get_paper_points(self.std_paper.get(), self.std_paper_w.get(), self.std_paper_h.get(), self.std_paper_unit.get())
            paper_w, paper_h = apply_page_orientation(paper_w, paper_h, self.orientation.get())
            margin = parse_length(self.margin.get(), self.margin_unit.get(), "Margin", allow_zero=True)
            box_w = current_box[2] - current_box[0]
            box_h = current_box[3] - current_box[1]
            desired_x, desired_y = clamp_rect_inside_margin(current_box[0] + dx, current_box[1] + dy, box_w, box_h, paper_w, paper_h, margin)
            self.print_offset_x.set(desired_x - base_box[0])
            self.print_offset_y.set(desired_y - base_box[1])
            if self.locate.get() != "Custom":
                self.locate.set("Custom")
            self.status.set("Standard layout moved from {}: offset {:.1f}, {:.1f} pt".format(base_locate, self.print_offset_x.get(), self.print_offset_y.get()))
        except Exception as exc:
            self.status.set("Move failed: {}".format(exc))
            return
        self.update_all_previews()
        self.save_settings()


    def activate_standard_layout_keyboard(self, event=None):
        """Focus the paper-layout preview so Arrow keys move the layout."""
        self._std_layout_keyboard_active = True
        try:
            self.std_layout_canvas.focus_set()
        except Exception:
            pass
        return None

    def on_print_location_mouse_down(self, event):
        """Start mouse dragging the standard layout preview."""
        self.activate_standard_layout_keyboard(event)
        self._print_location_drag_start = (event.x, event.y)

    def on_print_location_mouse_drag(self, event):
        """Drag the standard layout preview, constrained inside margin."""
        start = getattr(self, "_print_location_drag_start", None)
        if not start:
            return
        dx_canvas = event.x - start[0]
        dy_canvas = event.y - start[1]
        self._print_location_drag_start = (event.x, event.y)
        scale = getattr(self, "std_layout_preview_scale", 1.0)
        try:
            scale = float(scale)
        except Exception:
            scale = 1.0
        if scale == 0:
            scale = 1.0
        self.move_print_location_by_points(dx_canvas / scale, -dy_canvas / scale)

    def on_print_location_keypress(self, event):
        """Move the standard layout by Arrow keys after preview focus."""
        if event.keysym not in ("Left", "Right", "Up", "Down"):
            return
        try:
            step = parse_copies(self.nudge.get())
        except Exception as exc:
            self.status.set("Nudge rejected: %s" % exc)
            return "break"
        dx = -step if event.keysym == "Left" else step if event.keysym == "Right" else 0
        dy = step if event.keysym == "Up" else -step if event.keysym == "Down" else 0
        self.move_print_location_by_points(dx, dy)
        return "break"

    def on_global_standard_layout_keypress(self, event):
        """Fallback Arrow-key handler while standard layout preview has focus."""
        try:
            if self.notebook.select() != str(self.tab_std):
                return None
            focus = self.focus_get()
            if focus is not self.std_layout_canvas:
                return None
            return self.on_print_location_keypress(event)
        except Exception:
            return None

    def build_standard_tab(self):
        controls, preview = self.two_column_body(self.tab_std)
        self.label(controls, "Standard exact-size print", kind="section").pack(anchor="w", pady=(0, 12))
        self.std_size_section(controls)
        self.separator(controls)
        self.std_paper_section(controls)
        self.separator(controls)
        self.std_layout_section(controls)
        self.separator(controls)
        self.output_section(controls, self.output_standard, "4. Output PDF")
        button_row = tk.Frame(controls)
        button_row.pack(fill="x", pady=(16, 0))
        self.panels.append(button_row)
        self.make_action_button(button_row, "Create Standard PDF", lambda: self.create_standard()).pack(side="left", fill="x", expand=True, ipady=4)
        self.make_action_button(button_row, "Save as…", self.create_standard_save_as).pack(side="left", padx=(8, 0), ipady=4)

        self.label(preview, "Preview", kind="section").pack(anchor="w")
        self.label(preview, var=self.std_info, kind="muted").pack(anchor="w", pady=(4, 8))
        row = tk.Frame(preview)
        row.pack(fill="both", expand=True)
        self.panels.append(row)
        left = self.panel(row)
        left.pack(side="left", fill="both", expand=True, padx=(0, 6))
        right = self.panel(row)
        right.pack(side="left", fill="both", expand=True, padx=(6, 0))
        self.label(left, "Image", kind="heading").pack(anchor="w")
        self.std_img_canvas = tk.Canvas(left, highlightthickness=0, bd=0)
        self.std_img_canvas.pack(fill="both", expand=True, pady=(8, 0))
        self.canvases.append(self.std_img_canvas)
        self.std_img_canvas.bind("<Configure>", lambda e: self.update_std_image_preview())
        self.label(right, "Paper layout", kind="heading").pack(anchor="w")
        self.std_layout_canvas = tk.Canvas(right, highlightthickness=0, bd=0)
        self.std_layout_canvas.pack(fill="both", expand=True, pady=(8, 0))
        self.canvases.append(self.std_layout_canvas)
        self.std_layout_canvas.bind("<Configure>", lambda e: self.update_std_layout_preview())
        self.std_layout_canvas.configure(takefocus=True)
        self.std_layout_canvas.bind("<Enter>", self.activate_standard_layout_keyboard)
        self.std_layout_canvas.bind("<ButtonPress-1>", self.on_print_location_mouse_down)
        self.std_layout_canvas.bind("<B1-Motion>", self.on_print_location_mouse_drag)
        self.std_layout_canvas.bind("<KeyPress>", self.on_print_location_keypress)
        self.bind_all("<Left>", self.on_global_standard_layout_keypress)
        self.bind_all("<Right>", self.on_global_standard_layout_keypress)
        self.bind_all("<Up>", self.on_global_standard_layout_keypress)
        self.bind_all("<Down>", self.on_global_standard_layout_keypress)

    def std_size_section(self, parent):
        self.label(parent, "1. Print size", kind="heading").pack(anchor="w")
        g = tk.Frame(parent)
        g.pack(fill="x", pady=(8, 0))
        self.panels.append(g)
        self.label(g, "Preset", kind="muted").grid(row=0, column=0, sticky="w")
        self.preset_option(g, "print_size", self.size_preset, self.get_enabled_preset_names("Print size"), self.apply_size_preset, width=22).grid(row=0, column=1, columnspan=5, sticky="ew", padx=(8, 0))
        self.labeled_entry(g, "Width", self.size_w, 1, 0)
        self.labeled_entry(g, "Height", self.size_h, 1, 2)
        self.label(g, "Unit", kind="muted").grid(row=1, column=4, sticky="w", pady=(8, 0))
        self.option(g, self.size_unit, ["in", "cm", "mm"], None, width=5).grid(row=1, column=5, sticky="w", padx=(8, 0), pady=(8, 0))

    def std_paper_section(self, parent):
        self.label(parent, "2. Paper", kind="heading").pack(anchor="w")
        g = tk.Frame(parent)
        g.pack(fill="x", pady=(8, 0))
        self.panels.append(g)
        self.label(g, "Preset", kind="muted").grid(row=0, column=0, sticky="w")
        self.preset_option(g, "std_paper", self.std_paper, self.get_enabled_preset_names("Paper"), self.apply_std_paper, width=22).grid(row=0, column=1, columnspan=5, sticky="ew", padx=(8, 0))
        self.labeled_entry(g, "Width", self.std_paper_w, 1, 0)
        self.labeled_entry(g, "Height", self.std_paper_h, 1, 2)
        self.label(g, "Unit", kind="muted").grid(row=1, column=4, sticky="w", pady=(8, 0))
        self.option(g, self.std_paper_unit, ["mm", "cm", "in"], None, width=5).grid(row=1, column=5, sticky="w", padx=(8, 0), pady=(8, 0))

    def std_layout_section(self, parent):
        self.label(parent, "3. Layout", kind="heading").pack(anchor="w")
        g = tk.Frame(parent)
        g.pack(fill="x", pady=(8, 0))
        self.panels.append(g)
        self.labeled_entry(g, "Copies", self.copies, 0, 0)
        self.check(g, "Fill one page", self.fill_page, self.update_all_previews).grid(row=0, column=2, columnspan=4, sticky="w")
        self.labeled_entry(g, "Margin", self.margin, 1, 0)
        self.option(g, self.margin_unit, ["mm", "cm", "in"], None, width=5).grid(row=1, column=2, pady=(8, 0), sticky="w")
        self.labeled_entry(g, "Gap", self.gap, 2, 0)
        self.option(g, self.gap_unit, ["mm", "cm", "in"], None, width=5).grid(row=2, column=2, pady=(8, 0), sticky="w")
        self.label(g, "Locate", kind="muted").grid(row=3, column=0, sticky="w", pady=(8, 0))
        self.option(g, self.locate, LOCATE_OPTIONS, self.apply_locate_choice, width=14).grid(row=3, column=1, sticky="w", padx=(8, 10), pady=(8, 0))
        self.label(g, "Orientation", kind="muted").grid(row=3, column=2, sticky="w", pady=(8, 0))
        self.option(g, self.orientation, ORIENTATION_OPTIONS, self.update_all_previews, width=12).grid(row=3, column=3, sticky="w", padx=(8, 10), pady=(8, 0))
        self.check(g, "Auto-rotate to fit", self.rotate, self.update_all_previews).grid(row=4, column=0, columnspan=3, sticky="w", pady=(10, 0))
        self.check(g, "Draw cut lines", self.cut_lines, self.update_all_previews).grid(row=4, column=3, columnspan=3, sticky="w", pady=(10, 0))


    def build_calibration_tab(self):
        controls, preview = self.two_column_body(self.tab_cal)
        self.label(controls, "Calibrated target-area print", kind="section").pack(anchor="w", pady=(0, 8))
        self.label(controls, "Select a known-size area. The app scales that target area to the real size entered below.", kind="muted", wraplength=380).pack(anchor="w", pady=(0, 12))
        self.cal_target_section(controls)
        self.separator(controls)
        self.cal_mode_section(controls)
        self.separator(controls)
        self.cal_selection_tools(controls)
        self.separator(controls)
        self.cal_paper_section(controls)
        self.separator(controls)
        self.output_section(controls, self.output_calibrated, "5. Output PDF")
        button_row = tk.Frame(controls)
        button_row.pack(fill="x", pady=(16, 0))
        self.panels.append(button_row)
        self.make_action_button(button_row, "Create Calibrated PDF", lambda: self.create_calibrated()).pack(side="left", fill="x", expand=True, ipady=4)
        self.make_action_button(button_row, "Save as…", self.create_calibrated_save_as).pack(side="left", padx=(8, 0), ipady=4)

        self.label(preview, "Target area selector", kind="section").pack(anchor="w")
        self.label(preview, var=self.cal_info, kind="muted").pack(anchor="w", pady=(4, 8))
        self.label(preview, "Drag a new box, drag inside to move, drag handles to resize, or enter px values on the left.", kind="muted").pack(anchor="w", pady=(0, 8))
        self.cal_canvas = tk.Canvas(preview, highlightthickness=0, bd=0)
        self.cal_canvas.pack(fill="both", expand=True)
        self.cal_canvas.configure(takefocus=True)
        self.canvases.append(self.cal_canvas)
        self.cal_canvas.bind("<Configure>", lambda e: self.redraw_cal_canvas())
        self.cal_canvas.bind("<ButtonPress-1>", self.on_mouse_down)
        self.cal_canvas.bind("<B1-Motion>", self.on_mouse_drag)
        self.cal_canvas.bind("<ButtonRelease-1>", self.on_mouse_up)
        self.cal_canvas.bind("<MouseWheel>", self.on_wheel_zoom)
        self.cal_canvas.bind("<Button-4>", lambda e: self.zoom_cal(1.1))
        self.cal_canvas.bind("<Button-5>", lambda e: self.zoom_cal(1 / 1.1))
        self.cal_canvas.bind("<KeyPress>", self.on_keypress)
        self.cal_canvas.bind("<ButtonPress-3>", self._cal_on_location_mouse_down)
        self.cal_canvas.bind("<B3-Motion>", self._cal_on_location_mouse_drag)

    def cal_target_section(self, parent):
        self.label(parent, "1. Target area real size", kind="heading").pack(anchor="w")
        g = tk.Frame(parent)
        g.pack(fill="x", pady=(8, 0))
        self.panels.append(g)
        self.label(g, "Preset", kind="muted").grid(row=0, column=0, sticky="w")
        self.preset_option(g, "target_size", self.target_size_preset, self.get_enabled_preset_names("Print size"), self.apply_target_size_preset, width=22).grid(row=0, column=1, columnspan=5, sticky="ew", padx=(8, 0))
        self.labeled_entry(g, "Width", self.target_w, 1, 0)
        self.labeled_entry(g, "Height", self.target_h, 1, 2)
        self.label(g, "Unit", kind="muted").grid(row=2, column=0, sticky="w", pady=(8, 0))
        self.option(g, self.target_unit, ["mm", "cm", "in"], None, width=5).grid(row=2, column=1, sticky="w", padx=(8, 0), pady=(8, 0))

    def cal_mode_section(self, parent):
        self.label(parent, "2. Output mode", kind="heading").pack(anchor="w")
        g = tk.Frame(parent)
        g.pack(fill="x", pady=(8, 0))
        self.panels.append(g)
        self.check(g, "Trim selected area only", self.trim, self.update_all_previews).grid(row=0, column=0, columnspan=2, sticky="w")
        self.check(g, "Draw reference box in PDF", self.draw_ref, None).grid(row=1, column=0, columnspan=2, sticky="w", pady=(8, 0))
        self.label(g, "Scaling", kind="muted").grid(row=2, column=0, sticky="w", pady=(10, 0))
        self.option(g, self.scale_mode, ["Uniform scale by width", "Uniform scale by height", "Exact width and height"], None, width=25).grid(row=2, column=1, sticky="w", padx=(8, 0), pady=(10, 0))
        self.label(g, "Unchecked trim keeps the full image and applies the same enlargement.", kind="muted", wraplength=360).grid(row=3, column=0, columnspan=2, sticky="w", pady=(10, 0))

    def cal_selection_tools(self, parent):
        self.label(parent, "3. Selection tools", kind="heading").pack(anchor="w")
        g = tk.Frame(parent)
        g.pack(fill="x", pady=(8, 0))
        self.panels.append(g)
        z = tk.Frame(g)
        z.grid(row=0, column=0, columnspan=6, sticky="ew")
        self.panels.append(z)
        self.button(z, "Zoom -", lambda: self.zoom_cal(0.8)).pack(side="left")
        self.button(z, "Zoom +", lambda: self.zoom_cal(1.25)).pack(side="left", padx=(6, 0))
        self.button(z, "Fit", self.fit_zoom).pack(side="left", padx=(6, 0))
        self.label(z, var=self.zoom_text, kind="muted").pack(side="left", padx=(10, 0))
        self.label(g, "Anchor", kind="muted").grid(row=1, column=0, sticky="w", pady=(10, 0))
        self.option(g, self.anchor, ["Top-left", "Center"], None, width=9).grid(row=1, column=1, sticky="w", padx=(8, 0), pady=(10, 0))
        self.labeled_entry(g, "X", self.sel_x, 2, 0)
        self.labeled_entry(g, "Y", self.sel_y, 2, 2)
        self.labeled_entry(g, "W", self.sel_w, 3, 0)
        self.labeled_entry(g, "H", self.sel_h, 3, 2)
        self.button(g, "Apply px selection", self.apply_selection_entries).grid(row=4, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        self.button(g, "Clear", self.clear_selection).grid(row=4, column=2, columnspan=2, sticky="ew", padx=(8, 0), pady=(10, 0))
        self.labeled_entry(g, "Nudge", self.nudge, 5, 0)
        self.label(g, "Keyboard: Arrow move 1px; Ctrl+Arrow move by nudge; Shift+Arrow resize; Ctrl+Shift+Arrow resize by nudge.", kind="muted", wraplength=360).grid(row=6, column=0, columnspan=6, sticky="w", pady=(10, 0))

    def cal_paper_section(self, parent):
        """Build calibrated-output paper controls, including orientation."""
        self.label(parent, "4. Paper", kind="heading").pack(anchor="w")
        g = tk.Frame(parent)
        g.pack(fill="x", pady=(8, 0))
        self.panels.append(g)
        self.label(g, "Preset", kind="muted").grid(row=0, column=0, sticky="w")
        self.preset_option(g, "cal_paper", self.cal_paper, self.get_enabled_preset_names("Paper"), self.apply_cal_paper, width=22).grid(row=0, column=1, columnspan=5, sticky="ew", padx=(8, 0))
        self.labeled_entry(g, "Width", self.cal_paper_w, 1, 0)
        self.labeled_entry(g, "Height", self.cal_paper_h, 1, 2)
        self.label(g, "Unit", kind="muted").grid(row=1, column=4, sticky="w", pady=(8, 0))
        self.option(g, self.cal_paper_unit, ["mm", "cm", "in"], self.update_all_previews, width=5).grid(row=1, column=5, sticky="w", padx=(8, 0), pady=(8, 0))
        self.label(g, "Orientation", kind="muted").grid(row=2, column=0, sticky="w", pady=(8, 0))
        self.option(g, self.cal_orientation, ORIENTATION_OPTIONS, self.update_all_previews, width=12).grid(row=2, column=1, sticky="w", padx=(8, 0), pady=(8, 0))
        for col in range(6):
            g.columnconfigure(col, weight=1 if col in (1, 3) else 0)


    def labeled_entry(self, parent, label, var, row, col):
        self.label(parent, label, kind="muted").grid(row=row, column=col, sticky="w", pady=(8 if row else 0, 0))
        self.entry(parent, var, width=9).grid(row=row, column=col + 1, sticky="w", padx=(8, 10), pady=(8 if row else 0, 0))

    def output_vars_for(self, base_var):
        if base_var is self.output_standard:
            return self.output_standard_dir, self.output_standard_name, self.output_standard_same_input
        return self.output_calibrated_dir, self.output_calibrated_name, self.output_calibrated_same_input

    def compose_output_path(self, base_var):
        """Compose folder+name, rejecting blank/escaping components.

        No silent defaults: a blank folder or file name, a name that
        is only ".pdf", or a name containing path separators is an
        error naming the cause, raised before any file is written.
        """
        dir_var, name_var, _same_var = self.output_vars_for(base_var)
        folder = dir_var.get().strip()
        name = name_var.get().strip()
        if not folder:
            raise NoOutputError("The output folder is blank. Choose an output folder.")
        if not name:
            raise NoOutputError("The output file name is blank. Enter a file name.")
        if "/" in name or "\\" in name or name in (".", ".."):
            raise NoOutputError(
                "The output file name %r must be a plain file name "
                "without path separators." % name)
        if not name.lower().endswith(".pdf"):
            name += ".pdf"
            name_var.set(name)
        if name.lower() == ".pdf" or not os.path.splitext(name)[0].strip(" ."):
            raise NoOutputError(
                "The output file name %r has no name before .pdf." % name)
        if os.path.exists(folder) and not os.path.isdir(folder):
            raise NoOutputError("The output folder is not a folder: %s" % folder)
        path = os.path.abspath(os.path.join(folder, name))
        base_var.set(path)
        return path

    def split_output_path_to_vars(self, base_var, path):
        dir_var, name_var, _same_var = self.output_vars_for(base_var)
        if not path or not str(path).strip():
            raise NoOutputError("Please choose an output PDF path.")
        path = os.path.abspath(str(path).strip())
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        name = os.path.basename(path)
        if name.lower() == ".pdf" or not os.path.splitext(name)[0].strip(" ."):
            raise NoOutputError(
                "The output file name %r has no name before .pdf." % name)
        dir_var.set(os.path.dirname(path))
        name_var.set(name)
        base_var.set(path)
        return path

    def browse_output_folder(self, base_var):
        try:
            dir_var, _name_var, same_var = self.output_vars_for(base_var)
            initial = dir_var.get().strip() or get_app_dir()
            if not os.path.isdir(initial):
                initial = get_app_dir()
            self.lift(); self.update_idletasks()
            folder = filedialog.askdirectory(parent=self, title="Choose output folder", initialdir=initial, mustexist=True)
            if folder:
                old_dir, old_same = dir_var.get(), same_var.get()
                dir_var.set(folder)
                same_var.set(False)
                try:
                    self.compose_output_path(base_var)
                except Exception:
                    dir_var.set(old_dir); same_var.set(old_same)
                    raise
                self.save_settings()
        except Exception as exc:
            messagebox.showerror("Output folder error", str(exc), parent=self)

    def has_valid_input_image(self):
        """Return True only when the image path points to a supported image file."""
        try:
            check_image_path(self.image_path.get().strip())
            return True
        except Exception:
            return False

    def update_action_buttons(self):
        """Enable Create/Save-as buttons only after a valid image is selected."""
        state = "normal" if self.has_valid_input_image() else "disabled"
        for button in getattr(self, "action_buttons", []):
            try:
                button.configure(state=state)
            except Exception:
                pass

    def make_action_button(self, parent, text, command):
        """Create a tracked action button that locks until an image is selected."""
        button = self.button(parent, text, command)
        self.action_buttons.append(button)
        try:
            button.configure(state="normal" if self.has_valid_input_image() else "disabled")
        except Exception:
            pass
        return button

    def output_section(self, parent, var, title):
        """Build output folder and file-name fields; action buttons generate PDFs."""
        self.label(parent, title, kind="heading").pack(anchor="w")
        box = tk.Frame(parent)
        box.pack(fill="x", pady=(8, 0))
        self.panels.append(box)
        dir_var, name_var, same_var = self.output_vars_for(var)

        row1 = tk.Frame(box)
        row1.pack(fill="x", pady=(0, 6))
        self.panels.append(row1)
        self.label(row1, "Folder", kind="muted").pack(side="left")
        self.entry(row1, dir_var).pack(side="left", fill="x", expand=True, padx=(8, 0))
        self.button(row1, "Browse…", lambda: self.browse_output_folder(var)).pack(side="left", padx=(8, 0))

        row2 = tk.Frame(box)
        row2.pack(fill="x")
        self.panels.append(row2)
        self.label(row2, "File name", kind="muted").pack(side="left")
        self.entry(row2, name_var).pack(side="left", fill="x", expand=True, padx=(8, 0))
        self.check(row2, "Same folder as image", same_var, self.update_output_paths_from_input).pack(side="left", padx=(8, 0))


    def separator(self, parent):
        s = tk.Frame(parent, height=1)
        s.pack(fill="x", pady=12)
        self.panels.append(s)

    def configure_theme(self):
        t = self.theme
        ff = self.font_family
        self.configure(bg=t["bg"])
        try:
            self.style.theme_use("clam")
        except Exception:
            pass
        self.style.configure("TNotebook", background=t["bg"], borderwidth=0)
        self.style.configure("TNotebook.Tab", background=t["button_bg"], foreground=t["button_fg"], padding=(12, 6), font=(ff, 10, "bold"))
        self.style.map("TNotebook.Tab", background=[("selected", t["panel"])], foreground=[("selected", t["text"])])
        self.root_frame.configure(bg=t["bg"])
        for p in self.panels:
            try:
                bg = t["border"] if int(str(p.cget("height") or 0)) == 1 else t["panel"]
            except Exception:
                bg = t["panel"]
            if p in (self.root_frame, self.tab_std, self.tab_cal):
                bg = t["bg"]
            p.configure(bg=bg, highlightbackground=t["border"], highlightcolor=t["border"])
        for page in self.scroll_pages:
            page.apply_theme()
        for c in self.canvases:
            c.configure(bg=t["canvas"])
        self.recolor_children_recursive(self.root_frame)
        for w in self.tk_widgets:
            self.apply_widget_theme(w)
        self.option_add("*Menu.background", t["panel_alt"])
        self.option_add("*Menu.foreground", t["text"])
        self.option_add("*Menu.activeBackground", t["accent"])
        self.option_add("*Menu.activeForeground", t["accent_text"])
        for om in self.option_menus:
            try:
                menu = om["menu"]
                menu.configure(bg=t["panel_alt"], fg=t["text"],
                               activebackground=t["accent"],
                               activeforeground=t["accent_text"])
            except Exception:
                pass
        self.update_all_previews()
        self.update_idletasks()
        for page in self.scroll_pages:
            page._update_scroll_region()

    def recolor_children_recursive(self, widget):
        t = self.theme
        try:
            if isinstance(widget, tk.Frame):
                current_height = 0
                try:
                    current_height = int(str(widget.cget("height") or 0))
                except Exception:
                    current_height = 0
                if current_height == 1:
                    widget.configure(bg=t["border"])
                elif widget in (self.root_frame, self.tab_std, self.tab_cal):
                    widget.configure(bg=t["bg"])
                else:
                    widget.configure(bg=t["panel"])
            elif isinstance(widget, tk.Canvas):
                widget.configure(bg=t["canvas"])
        except Exception:
            pass
        for child in widget.winfo_children():
            self.recolor_children_recursive(child)

    def apply_widget_theme(self, w):
        t = self.theme
        ff = self.font_family
        kind = getattr(w, "_ui_kind", "normal")
        try:
            if isinstance(w, tk.Label):
                size = 11
                weight = "normal"
                fg = t["text"]
                if kind == "title":
                    size = 24; weight = "bold"; fg = t["text"]
                elif kind == "section":
                    size = 16; weight = "bold"; fg = t["text"]
                elif kind == "heading":
                    size = 12; weight = "bold"; fg = t["text"]
                elif kind == "muted":
                    size = 10; fg = t["muted"]
                elif kind == "accent":
                    size = 10; weight = "bold"; fg = t["accent"]
                w.configure(bg=w.master.cget("bg"), fg=fg, font=(ff, size, weight))
            elif isinstance(w, tk.Entry):
                w.configure(bg=t["entry_bg"], fg=t["entry_fg"], insertbackground=t["entry_fg"], highlightbackground=t["border"], highlightcolor=t["accent"], font=(ff, 11))
            elif isinstance(w, tk.Checkbutton):
                w.configure(bg=w.master.cget("bg"), fg=t["text"], activebackground=w.master.cget("bg"), activeforeground=t["accent"], selectcolor=t["panel_alt"], font=(ff, 10))
            elif isinstance(w, tk.Button) or isinstance(w, tk.Menubutton):
                w.configure(bg=t["button_bg"], fg=t["button_fg"], activebackground=t["accent"], activeforeground=t["accent_text"], highlightbackground=t["border"], font=(ff, 10))
                if isinstance(w, tk.Menubutton):
                    menu = w["menu"]
                    menu.configure(bg=t["panel_alt"], fg=t["text"], activebackground=t["accent"], activeforeground=t["accent_text"])
        except Exception:
            pass

    def apply_locate_choice(self):
        """Remember the latest user-selected locate and preserve it as Custom base.

        User-visible locate choices are only Centre, Left top, Right top,
        Left bottom, and Right bottom. Custom is not shown in the dropdown.
        The app switches locate to Custom internally only after mouse drag or
        arrow-key movement. The saved user-selected locate remains the Custom
        base, so the layout does not jump back to Centre.
        """
        current = self.locate.get()
        if current != "Custom":
            self.custom_base_locate.set(current)
            self.print_offset_x.set(0.0)
            self.print_offset_y.set(0.0)
        elif self.custom_base_locate.get() not in LOCATE_OPTIONS:
            self.custom_base_locate.set("Centre")
        self.update_all_previews()
        self.save_settings()


    def toggle_dark_mode(self):
        self.theme = DARK_THEME if self.dark_mode.get() else LIGHT_THEME
        self.configure_theme()
        self.save_settings()

    def bind_live_updates(self):
        for v in [self.size_w, self.size_h, self.size_unit, self.std_paper_w, self.std_paper_h, self.std_paper_unit, self.copies, self.margin, self.margin_unit, self.gap, self.gap_unit, self.target_w, self.target_h, self.target_unit, self.cal_paper_w, self.cal_paper_h, self.cal_paper_unit, self.cal_orientation, self.scale_mode]:
            v.trace("w", lambda a, b, c: self.update_all_previews())
        self.image_path.trace("w", lambda a, b, c: self._on_image_path_typed())

    def _on_image_path_typed(self):
        """A typed/pasted image path must load or visibly fail.

        Previously it had no trace: buttons stayed disabled, or export
        mixed the new path with the old image's selection.  Now a
        valid path loads immediately (clearing the old selection) and
        an invalid one clears the loaded image and says why.
        """
        path = self.image_path.get().strip()
        if path == getattr(self, "_loaded_image_path", ""):
            return
        if not path:
            self._loaded_image_path = ""
            self.original_image = None
            self.clear_selection(redraw=False)
            self.update_action_buttons()
            self.status.set("No image selected. Select a JPG or PNG image.")
            self.update_all_previews()
            return
        try:
            check_image_path(path)
        except Exception as exc:
            self._loaded_image_path = ""
            self.original_image = None
            self.clear_selection(redraw=False)
            self.update_action_buttons()
            self.status.set("Image not loaded: %s" % exc)
            self.update_all_previews()
            return
        try:
            self.set_image_file(path)
            self.status.set("Loaded image: {} - {} x {} px".format(
                os.path.basename(path),
                self.original_image.size[0], self.original_image.size[1]))
        except Exception as exc:
            self._loaded_image_path = ""
            self.original_image = None
            self.clear_selection(redraw=False)
            self.update_action_buttons()
            self.status.set("Image not loaded: %s" % exc)
            self.update_all_previews()

    def apply_preset_data(self, category, name, target="standard"):
        if name == "Custom":
            return False
        if category == "Print size":
            if name in PRESET_SIZES and PRESET_SIZES[name] is not None:
                w, h, u = PRESET_SIZES[name]
                if target == "target":
                    self.target_w.set(str(w)); self.target_h.set(str(h)); self.target_unit.set(u)
                else:
                    self.size_w.set(str(w)); self.size_h.set(str(h)); self.size_unit.set(u)
                return True
            data = self.user_presets.get("Print size", {}).get(name)
            if data:
                # Validate before touching any control, so a corrupt
                # preset cannot half-apply and then fail at generation.
                self._validate_preset_data("Print size", data)
                if target == "target":
                    self.target_w.set(str(data["size_w"])); self.target_h.set(str(data["size_h"])); self.target_unit.set(data["size_unit"])
                else:
                    self.size_w.set(str(data["size_w"])); self.size_h.set(str(data["size_h"])); self.size_unit.set(data["size_unit"])
                return True
            raise NoOutputError("Unknown print-size preset %r." % (name,))
        if category == "Paper":
            if name in PAPER_SIZES and PAPER_SIZES[name] is not None:
                w, h, u = PAPER_SIZES[name]
                if target == "cal":
                    self.cal_paper_w.set(str(w)); self.cal_paper_h.set(str(h)); self.cal_paper_unit.set(u)
                else:
                    self.std_paper_w.set(str(w)); self.std_paper_h.set(str(h)); self.std_paper_unit.set(u)
                return True
            data = self.user_presets.get("Paper", {}).get(name)
            if data:
                self._validate_preset_data("Paper", data)
                if target == "cal":
                    self.cal_paper_w.set(str(data.get("cal_paper_w", data.get("std_paper_w")))); self.cal_paper_h.set(str(data.get("cal_paper_h", data.get("std_paper_h")))); self.cal_paper_unit.set(data.get("cal_paper_unit", data.get("std_paper_unit")))
                else:
                    self.std_paper_w.set(str(data.get("std_paper_w", data.get("cal_paper_w")))); self.std_paper_h.set(str(data.get("std_paper_h", data.get("cal_paper_h")))); self.std_paper_unit.set(data.get("std_paper_unit", data.get("cal_paper_unit")))
                return True
            raise NoOutputError("Unknown paper preset %r." % (name,))
        raise NoOutputError("Unknown preset category %r." % (category,))

    def _apply_preset_safely(self, category, name, target):
        try:
            applied = self.apply_preset_data(category, name, target)
        except Exception as exc:
            self.status.set("Preset not applied: %s" % exc)
            messagebox.showerror("Preset error", str(exc), parent=self)
            return False
        self.update_all_previews()
        self.save_settings()
        return applied

    def apply_target_size_preset(self):
        return self._apply_preset_safely("Print size", self.target_size_preset.get(), "target")

    def apply_size_preset(self):
        return self._apply_preset_safely("Print size", self.size_preset.get(), "standard")

    def apply_std_paper(self):
        return self._apply_preset_safely("Paper", self.std_paper.get(), "std")

    def apply_cal_paper(self):
        return self._apply_preset_safely("Paper", self.cal_paper.get(), "cal")

    # ------------------------------------------------------------------
    # Drag-and-drop image loading
    # ------------------------------------------------------------------
    def _activate_drag_drop(self, _event=None):
        if getattr(self, "_drop_active", False):
            return
        self._drop_active = hook_native_drag_drop(self, self.on_dropped_files)
        if self._drop_active:
            self.status.set("Ready. Select an image, or drag && drop a JPG/PNG anywhere in this window.")
        else:
            self.status.set("Ready. Select an image to begin.")

    def on_dropped_files(self, paths):
        """Load the first supported image; report extras and unsupported items."""
        images = []
        skipped = 0
        for raw in paths or []:
            p = str(raw).strip().strip('"')
            q = os.path.expanduser(p)
            if os.path.isdir(q):
                try:
                    entries = sorted(os.listdir(q))
                except Exception:
                    skipped += 1
                    continue
                for n in entries:
                    full = os.path.join(q, n)
                    if os.path.isfile(full) and os.path.splitext(n)[1].lower() in SUPPORTED_IMAGE_EXTENSIONS:
                        images.append(full)
                continue
            if os.path.splitext(q)[1].lower() in SUPPORTED_IMAGE_EXTENSIONS:
                images.append(q)
            else:
                skipped += 1
        if not images:
            if skipped:
                msg = "No JPG/JPEG/PNG image found ({} non-image item(s) skipped). Nothing was loaded.".format(skipped)
            else:
                msg = "No files found in the drop. Nothing was loaded."
            self.status.set("Drop ignored: " + msg)
            messagebox.showwarning("No image dropped", msg, parent=self)
            return
        try:
            self.set_image_file(images[0])
            extra = ""
            if len(images) > 1:
                extra = " ({} additional image(s) dropped - the first one was used)".format(len(images) - 1)
            if skipped:
                extra += " ({} non-image item(s) skipped)".format(skipped)
            self.status.set("Loaded dropped image: {}{}{}".format(
                os.path.basename(images[0]),
                " - {} x {} px".format(self.original_image.size[0], self.original_image.size[1]) if self.original_image else "",
                extra))
        except Exception as exc:
            self.update_action_buttons()
            self.status.set("Dropped image failed: {}".format(exc))
            messagebox.showerror("Image error", str(exc), parent=self)

    def set_image_file(self, path):
        """Shared loader used by Browse and drag-and-drop."""
        check_image_path(path)
        self.original_image = load_oriented_rgb(path)
        self._loaded_image_path = path
        self.image_path.set(path)
        self.update_output_paths_from_input()
        self.clear_selection(redraw=False)
        self.update_all_previews()
        self.update_action_buttons()
        self.save_settings()

    def browse_image(self):
        path = filedialog.askopenfilename(title="Select image", filetypes=[("Image files", "*.jpg *.jpeg *.png"), ("All files", "*.*")])
        if not path:
            return
        try:
            self.set_image_file(path)
            self.status.set("Loaded image: {} - {} x {} px".format(os.path.basename(path), self.original_image.size[0], self.original_image.size[1]))
        except Exception as exc:
            self.update_action_buttons(); messagebox.showerror("Image error", str(exc), parent=self)

    def browse_output(self, var, same_var=None):
        """Choose an output path; validate before persisting anything."""
        try:
            current = self.compose_output_path(var)
        except Exception:
            current = os.path.join(get_app_dir(),
                                   "print_at_size.pdf" if var is self.output_standard else "calibrated_print.pdf")
        initial_dir = os.path.dirname(current) or get_app_dir()
        if not os.path.isdir(initial_dir):
            initial_dir = get_app_dir()
        initial_file = os.path.basename(current)
        path = filedialog.asksaveasfilename(title="Save PDF as", initialdir=initial_dir, initialfile=initial_file, defaultextension=".pdf", filetypes=[("PDF files", "*.pdf"), ("All files", "*.*")])
        if not path:
            return None
        try:
            out = _validate_output_path(path, self.image_path.get().strip() or path + ".image")
            self.split_output_path_to_vars(var, out)
        except Exception as exc:
            messagebox.showerror("Output file error", str(exc), parent=self)
            return None
        if same_var is not None:
            same_var.set(False)
        self.save_settings()
        return out

    def update_all_previews(self):
        try:
            self.after_idle(self.update_std_image_preview)
            self.after_idle(self.update_std_layout_preview)
            self.after_idle(self.redraw_cal_canvas)
            for page in self.scroll_pages:
                self.after_idle(page._update_scroll_region)
        except Exception:
            pass

    def update_std_image_preview(self):
        if not hasattr(self, "std_img_canvas"):
            return
        c = self.std_img_canvas
        t = self.theme
        c.delete("all")
        c.configure(bg=t["canvas"])
        w = max(c.winfo_width(), 300)
        h = max(c.winfo_height(), 300)
        if self.original_image is None:
            c.create_text(w/2, h/2, text="Select a JPG or PNG image", fill=t["muted"], font=(self.font_family, 14, "bold"), width=w-40)
            return
        img = self.original_image.copy()
        img.thumbnail((w - 40, h - 60), Image.LANCZOS)
        self.std_img_tk = ImageTk.PhotoImage(img)
        c.create_image(w/2, h/2 - 8, image=self.std_img_tk)
        c.create_text(w/2, h - 24, text="{} x {} px".format(self.original_image.size[0], self.original_image.size[1]), fill=t["muted"], font=(self.font_family, 10))

    def get_std_layout_values(self):
        photo_w = parse_length(self.size_w.get(), self.size_unit.get(), "Print width")
        photo_h = parse_length(self.size_h.get(), self.size_unit.get(), "Print height")
        paper_w, paper_h = get_paper_points(self.std_paper.get(), self.std_paper_w.get(), self.std_paper_h.get(), self.std_paper_unit.get())
        paper_w, paper_h = apply_page_orientation(paper_w, paper_h, self.orientation.get())
        margin = parse_length(self.margin.get(), self.margin_unit.get(), "Margin", allow_zero=True)
        gap = parse_length(self.gap.get(), self.gap_unit.get(), "Gap", allow_zero=True)
        copies = parse_copies(self.copies.get())
        photo_w, photo_h = maybe_rotate_to_fit(paper_w, paper_h, photo_w, photo_h, margin, self.rotate.get())
        positions, per_page, cols, rows = calculate_grid_positions(paper_w, paper_h, photo_w, photo_h, margin, gap, copies, self.fill_page.get(), self.locate.get(), self.print_offset_x.get(), self.print_offset_y.get(), self.custom_base_locate.get())
        return photo_w, photo_h, paper_w, paper_h, margin, positions, per_page, cols, rows

    def update_std_layout_preview(self):
        if not hasattr(self, "std_layout_canvas"):
            return
        c = self.std_layout_canvas
        t = self.theme
        c.delete("all")
        c.configure(bg=t["canvas"])
        w = max(c.winfo_width(), 300)
        h = max(c.winfo_height(), 300)
        try:
            photo_w, photo_h, paper_w, paper_h, margin, positions, per_page, cols, rows = self.get_std_layout_values()
            scale = min(float(w - 60) / paper_w, float(h - 100) / paper_h)
            self.std_layout_preview_scale = scale
            pw = paper_w * scale
            ph = paper_h * scale
            ox = (w - pw) / 2.0
            oy = 34
            c.create_rectangle(ox, oy, ox+pw, oy+ph, fill=t["paper"], outline=t["paper_outline"], width=2)
            mp = margin * scale
            c.create_rectangle(ox+mp, oy+mp, ox+pw-mp, oy+ph-mp, outline=t["border"], dash=(4, 3))
            c.create_text(w/2, 16, text="Click/hover paper layout, then use Arrow keys or drag. Layout stays inside margin.", fill=t["muted"], font=(self.font_family, 9), width=w-30)
            for page, x, y in positions:
                if page != 0:
                    continue
                x1 = ox + x * scale
                y1 = oy + (paper_h - y - photo_h) * scale
                x2 = x1 + photo_w * scale
                y2 = y1 + photo_h * scale
                c.create_rectangle(x1, y1, x2, y2, fill=t["photo"], outline=t["photo_outline"], width=2)
                if self.cut_lines.get():
                    c.create_rectangle(x1, y1, x2, y2, outline=t["border"], dash=(3, 3))
            pages = int(math.ceil(float(len(positions)) / float(per_page)))
            info = "Paper: {:.2f} x {:.2f} in | Photo: {:.2f} x {:.2f} in | {} x {} per page | Pages: {}".format(points_to_inches(paper_w), points_to_inches(paper_h), points_to_inches(photo_w), points_to_inches(photo_h), cols, rows, pages)
            self.std_info.set(info)
            c.create_text(w/2, h-38, text=info, fill=t["muted"], font=(self.font_family, 10), width=w-40)
        except Exception as exc:
            self.std_info.set("Preview needs valid values.")
            c.create_text(w/2, h/2, text="Preview unavailable\n\n{}".format(exc), fill=t["danger"], font=(self.font_family, 11, "bold"), justify="center", width=w-50)

    def image_to_canvas(self, x, y):
        return self.display_offset_x + x * self.display_scale, self.display_offset_y + y * self.display_scale

    def canvas_to_image(self, x, y):
        if self.original_image is None or self.display_scale == 0:
            return 0, 0
        iw, ih = self.original_image.size
        ix = (x - self.display_offset_x) / self.display_scale
        iy = (y - self.display_offset_y) / self.display_scale
        return max(0, min(iw, ix)), max(0, min(ih, iy))

    def get_selection(self):
        if self.selection_start is None or self.selection_end is None or self.original_image is None:
            return None
        try:
            return normalize_box((self.selection_start[0], self.selection_start[1], self.selection_end[0], self.selection_end[1]), self.original_image.size[0], self.original_image.size[1])
        except Exception:
            return None

    def set_selection(self, x1, y1, x2, y2):
        x1, y1, x2, y2 = normalize_box((x1, y1, x2, y2), self.original_image.size[0], self.original_image.size[1])
        self.selection_start = (x1, y1)
        self.selection_end = (x2, y2)
        self.selection_to_entries()
        self.redraw_cal_canvas()

    def selection_to_entries(self):
        box = self.get_selection()
        if not box:
            return
        x1, y1, x2, y2 = box
        sw = x2 - x1
        sh = y2 - y1
        if self.anchor.get() == "Center":
            self.sel_x.set(str(int(round(x1 + sw / 2.0))))
            self.sel_y.set(str(int(round(y1 + sh / 2.0))))
        else:
            self.sel_x.set(str(int(round(x1))))
            self.sel_y.set(str(int(round(y1))))
        self.sel_w.set(str(int(round(sw))))
        self.sel_h.set(str(int(round(sh))))

    def apply_selection_entries(self):
        try:
            if self.original_image is None:
                raise ValueError("Please select an image first.")
            x = require_positive(self.sel_x.get(), "Selection X", allow_zero=True)
            y = require_positive(self.sel_y.get(), "Selection Y", allow_zero=True)
            sw = require_positive(self.sel_w.get(), "Selection width")
            sh = require_positive(self.sel_h.get(), "Selection height")
            if sw <= 2 or sh <= 2:
                raise ValueError("Selection width and height must be larger than 2 px.")
            if self.anchor.get() == "Center":
                x1 = x - sw / 2.0
                y1 = y - sh / 2.0
            else:
                x1 = x
                y1 = y
            self.set_selection(x1, y1, x1 + sw, y1 + sh)
            self.status.set("Applied selection: {} x {} px".format(int(sw), int(sh)))
        except Exception as exc:
            messagebox.showerror("Selection error", str(exc))

    def clear_selection(self, redraw=True):
        self.selection_start = None
        self.selection_end = None
        self.sel_x.set("")
        self.sel_y.set("")
        self.sel_w.set("")
        self.sel_h.set("")
        self.cal_info.set("Drag-select a known-size area.")
        if redraw and hasattr(self, "cal_canvas"):
            self.redraw_cal_canvas()

    def fit_zoom(self):
        self.zoom = 1.0
        self.redraw_cal_canvas()

    def zoom_cal(self, factor):
        self.zoom = max(0.1, min(8.0, self.zoom * factor))
        self.redraw_cal_canvas()
        return "break"

    def on_wheel_zoom(self, event):
        if event.delta > 0:
            return self.zoom_cal(1.1)
        return self.zoom_cal(1 / 1.1)

    def redraw_cal_canvas(self):
        if not hasattr(self, "cal_canvas"):
            return
        c = self.cal_canvas
        t = self.theme
        c.delete("all")
        c.configure(bg=t["canvas"])
        cw = max(c.winfo_width(), 400)
        ch = max(c.winfo_height(), 400)
        if self.original_image is None:
            c.create_text(cw/2, ch/2, text="Open an image, then drag-select the known-size target area", fill=t["muted"], font=(self.font_family, 15, "bold"), width=cw-60)
            return
        img = self.original_image.copy()
        iw, ih = img.size
        fit = min(float(cw - 40) / iw, float(ch - 40) / ih)
        self.display_scale = max(0.0001, fit * self.zoom)
        dw = max(1, int(iw * self.display_scale))
        dh = max(1, int(ih * self.display_scale))
        img = img.resize((dw, dh), Image.LANCZOS)
        self.cal_img_tk = ImageTk.PhotoImage(img)
        self.display_offset_x = (cw - dw) / 2.0
        self.display_offset_y = (ch - dh) / 2.0
        c.create_image(self.display_offset_x, self.display_offset_y, image=self.cal_img_tk, anchor="nw")
        self.zoom_text.set("{}%".format(int(round(self.zoom * 100))))
        box = self.get_selection()
        if not box:
            self.cal_info.set("Drag-select a known-size area.")
            return
        x1, y1, x2, y2 = box
        cx1, cy1 = self.image_to_canvas(x1, y1)
        cx2, cy2 = self.image_to_canvas(x2, y2)
        c.create_rectangle(self.display_offset_x, self.display_offset_y, self.display_offset_x+dw, cy1, fill=t["overlay"], stipple="gray50", outline="")
        c.create_rectangle(self.display_offset_x, cy2, self.display_offset_x+dw, self.display_offset_y+dh, fill=t["overlay"], stipple="gray50", outline="")
        c.create_rectangle(self.display_offset_x, cy1, cx1, cy2, fill=t["overlay"], stipple="gray50", outline="")
        c.create_rectangle(cx2, cy1, self.display_offset_x+dw, cy2, fill=t["overlay"], stipple="gray50", outline="")
        c.create_rectangle(cx1, cy1, cx2, cy2, outline=t["select"], width=3)
        for i in (1, 2):
            gx = cx1 + (cx2 - cx1) * i / 3.0
            gy = cy1 + (cy2 - cy1) * i / 3.0
            c.create_line(gx, cy1, gx, cy2, fill=t["select"], dash=(3, 3))
            c.create_line(cx1, gy, cx2, gy, fill=t["select"], dash=(3, 3))
        self.draw_handles(c, cx1, cy1, cx2, cy2)
        sw = x2 - x1
        sh = y2 - y1
        c.create_text((cx1+cx2)/2.0, min(cy1, cy2)-14, text="Selected: {} x {} px".format(sw, sh), fill=t["select"], font=(self.font_family, 11, "bold"))
        self.update_cal_info(sw, sh)

    def handle_points(self, x1, y1, x2, y2):
        mx = (x1 + x2) / 2.0
        my = (y1 + y2) / 2.0
        return [("nw",x1,y1),("n",mx,y1),("ne",x2,y1),("e",x2,my),("se",x2,y2),("s",mx,y2),("sw",x1,y2),("w",x1,my)]

    def draw_handles(self, canvas, x1, y1, x2, y2):
        t = self.theme
        size = 8
        for name, hx, hy in self.handle_points(x1, y1, x2, y2):
            canvas.create_rectangle(hx-size/2.0, hy-size/2.0, hx+size/2.0, hy+size/2.0, fill=t["handle_fill"], outline=t["handle_outline"], width=2)

    def hit_test(self, ex, ey):
        box = self.get_selection()
        if not box:
            return "new", None
        x1, y1, x2, y2 = box
        cx1, cy1 = self.image_to_canvas(x1, y1)
        cx2, cy2 = self.image_to_canvas(x2, y2)
        for name, hx, hy in self.handle_points(cx1, cy1, cx2, cy2):
            if abs(ex-hx) <= 10 and abs(ey-hy) <= 10:
                return "resize", name
        if min(cx1,cx2) <= ex <= max(cx1,cx2) and min(cy1,cy2) <= ey <= max(cy1,cy2):
            return "move", None
        return "new", None

    def on_mouse_down(self, event):
        if self.original_image is None:
            return
        self.cal_canvas.focus_set()
        self.drag_action, self.drag_handle = self.hit_test(event.x, event.y)
        self.drag_start = self.canvas_to_image(event.x, event.y)
        self.drag_original = self.get_selection()
        if self.drag_action == "new":
            self.selection_start = self.drag_start
            self.selection_end = self.drag_start
        self.redraw_cal_canvas()

    def on_mouse_drag(self, event):
        if self.original_image is None or self.drag_start is None:
            return
        cur = self.canvas_to_image(event.x, event.y)
        if self.drag_action == "new":
            self.selection_end = cur
        elif self.drag_action == "move" and self.drag_original:
            x1, y1, x2, y2 = self.drag_original
            dx = cur[0] - self.drag_start[0]
            dy = cur[1] - self.drag_start[1]
            self.move_box(x1+dx, y1+dy, x2+dx, y2+dy)
        elif self.drag_action == "resize" and self.drag_original:
            self.resize_with_handle(self.drag_original, self.drag_handle, cur[0], cur[1])
        self.redraw_cal_canvas()

    def on_mouse_up(self, event):
        self.on_mouse_drag(event)
        self.drag_action = None
        self.drag_handle = None
        self.drag_start = None
        self.drag_original = None
        self.selection_to_entries()
        box = self.get_selection()
        if box:
            self.status.set("Selected target area: {} x {} px.".format(box[2]-box[0], box[3]-box[1]))

    def move_box(self, x1, y1, x2, y2):
        iw, ih = self.original_image.size
        if x1 < 0:
            x2 -= x1
            x1 = 0
        if y1 < 0:
            y2 -= y1
            y1 = 0
        if x2 > iw:
            x1 -= (x2 - iw)
            x2 = iw
        if y2 > ih:
            y1 -= (y2 - ih)
            y2 = ih
        self.selection_start = (max(0,x1), max(0,y1))
        self.selection_end = (min(iw,x2), min(ih,y2))

    def resize_with_handle(self, box, handle, ix, iy):
        x1, y1, x2, y2 = box
        if "w" in handle:
            x1 = ix
        if "e" in handle:
            x2 = ix
        if "n" in handle:
            y1 = iy
        if "s" in handle:
            y2 = iy
        try:
            self.set_selection(x1, y1, x2, y2)
        except Exception:
            pass

    def _cal_move_print_location(self, dx, dy):
        self.locate.set("Custom")
        self.print_offset_x.set(self.print_offset_x.get() + dx)
        self.print_offset_y.set(self.print_offset_y.get() + dy)
        self.status.set("Print location moved: Custom")
        self.update_all_previews()
        self.save_settings()

    def _cal_on_location_mouse_down(self, event):
        self._print_location_drag_start = (event.x, event.y)

    def _cal_on_location_mouse_drag(self, event):
        start = getattr(self, "_print_location_drag_start", None)
        if not start:
            return
        dx, dy = event.x - start[0], event.y - start[1]
        self._print_location_drag_start = (event.x, event.y)
        self._cal_move_print_location(dx, -dy)

    def on_keypress(self, event):
        if event.keysym not in ("Left", "Right", "Up", "Down"):
            return
        box = self.get_selection()
        if not box:
            return
        x1, y1, x2, y2 = box
        try:
            n = parse_copies(self.nudge.get())
        except Exception as exc:
            self.status.set("Nudge rejected: %s" % exc)
            return
        step = n if (event.state & 0x0004) else 1
        dx = dy = 0
        if event.keysym == "Left":
            dx = -step
        elif event.keysym == "Right":
            dx = step
        elif event.keysym == "Up":
            dy = -step
        elif event.keysym == "Down":
            dy = step
        if event.state & 0x0001:
            if event.keysym == "Left":
                x2 -= step
            elif event.keysym == "Right":
                x2 += step
            elif event.keysym == "Up":
                y2 -= step
            elif event.keysym == "Down":
                y2 += step
            try:
                self.set_selection(x1, y1, x2, y2)
            except Exception:
                pass
        else:
            self.move_box(x1+dx, y1+dy, x2+dx, y2+dy)
            self.selection_to_entries()
            self.redraw_cal_canvas()
        return "break"

    def update_cal_info(self, sw, sh):
        try:
            tw = parse_length(self.target_w.get(), self.target_unit.get(), "Target width")
            th = parse_length(self.target_h.get(), self.target_unit.get(), "Target height")
            sx, sy = calibration_scales(sw, sh, tw, th, self.scale_mode.get())
            self.cal_info.set("Selected: {} x {} px | Reference output: {:.2f} x {:.2f} mm".format(int(sw), int(sh), points_to_mm(sw*sx), points_to_mm(sh*sy)))
        except Exception:
            self.cal_info.set("Selection ready. Enter valid target size.")

    def _planned_output(self, base_var, image, output_path=None,
                          update_from_image=True):
        """Compute the output path without mutating vars or settings."""
        if output_path:
            return _validate_output_path(output_path, image)
        dir_var, name_var, same_var = self.output_vars_for(base_var)
        if update_from_image and same_var.get():
            folder = os.path.dirname(os.path.abspath(image))
            base = os.path.splitext(os.path.basename(image))[0]
            suffix = ("_print_at_size.pdf" if base_var is self.output_standard
                      else "_calibrated.pdf")
            return _validate_output_path(os.path.join(folder, base + suffix), image)
        folder = dir_var.get().strip()
        name = name_var.get().strip()
        if not folder:
            raise NoOutputError("The output folder is blank. Choose an output folder.")
        if not name:
            raise NoOutputError("The output file name is blank. Enter a file name.")
        if "/" in name or "\\" in name or name in (".", ".."):
            raise NoOutputError(
                "The output file name %r must be a plain file name "
                "without path separators." % name)
        return _validate_output_path(os.path.join(folder, name), image)

    def _validate_standard(self, output_path=None, update_from_image=True):
        """Pre-flight for Create Standard: no side-effects at all.

        Image (exists, readable, non-zero), every numeric entry on
        this UI thread, grid result shape and output collision are
        all checked before makedirs, settings writes, temp files or
        any dialog.  Returns the validated parameter dict.
        """
        image = self.image_path.get().strip()
        check_image_path(image)
        if getattr(self, "_loaded_image_path", "") != image:
            # Typed path not yet loaded, or file changed since load:
            # prove it loads now, before anything is written.
            load_oriented_rgb(image)
        photo_w, photo_h, paper_w, paper_h, margin, positions, per_page, cols, rows = \
            self.get_std_layout_values()
        gap = parse_length(self.gap.get(), self.gap_unit.get(), "Gap", allow_zero=True)
        copies = parse_copies(self.copies.get())
        out = self._planned_output(self.output_standard, image,
                                   output_path, update_from_image)
        return {"image": image, "output_path": out, "photo_w": photo_w,
                "photo_h": photo_h, "paper_w": paper_w, "paper_h": paper_h,
                "margin": margin, "gap": gap, "copies": copies,
                "positions": positions, "per_page": per_page,
                "pages": positions[-1][0] + 1}

    def _validate_calibrated(self, output_path=None, update_from_image=True):
        """Pre-flight for Create Calibrated: no side-effects at all."""
        image = self.image_path.get().strip()
        check_image_path(image)
        img = load_oriented_rgb(image)
        box = self.get_selection()
        if not box:
            raise NoOutputError(
                "Please drag-select the known-size target area first "
                "(more than 2 px each way, inside the image).")
        if getattr(self, "_loaded_image_path", "") not in ("", image):
            raise NoOutputError(
                "The selection belongs to a different image than the "
                "typed path. Re-select the target area on this image.")
        target_w = parse_length(self.target_w.get(), self.target_unit.get(), "Target width")
        target_h = parse_length(self.target_h.get(), self.target_unit.get(), "Target height")
        paper_w, paper_h = get_paper_points(self.cal_paper.get(), self.cal_paper_w.get(), self.cal_paper_h.get(), self.cal_paper_unit.get())
        paper_w, paper_h = apply_page_orientation(paper_w, paper_h, self.cal_orientation.get())
        margin = parse_length(self.margin.get(), self.margin_unit.get(), "Margin", allow_zero=True)
        x1, y1, x2, y2 = normalize_box(box, img.size[0], img.size[1])
        sx, sy = calibration_scales(x2 - x1, y2 - y1, target_w, target_h,
                                    self.scale_mode.get())
        # Prove the reference area fits the printable area now, not
        # after a Save-as dialog (target > printable area guard).
        locate_rect(paper_w, paper_h, (x2 - x1) * sx, (y2 - y1) * sy,
                    self.locate.get(), margin, self.print_offset_x.get(),
                    self.print_offset_y.get(), self.custom_base_locate.get())
        out = self._planned_output(self.output_calibrated, image,
                                   output_path, update_from_image)
        return {"image": image, "output_path": out, "box": (x1, y1, x2, y2),
                "target_w": target_w, "target_h": target_h,
                "paper_w": paper_w, "paper_h": paper_h, "margin": margin}

    def ask_save_as_path(self, base_var):
        """Ask for a full PDF path.  Persists nothing by itself.

        The caller validates first (so an invalid layout never opens
        this dialog) and validates the chosen path again before any
        settings write or file creation.
        """
        try:
            current = self.compose_output_path(base_var)
        except Exception:
            current = os.path.join(
                get_app_dir(),
                "print_at_size.pdf" if base_var is self.output_standard
                else "calibrated_print.pdf")
        initial_dir = os.path.dirname(current) or get_app_dir()
        if not os.path.isdir(initial_dir):
            initial_dir = get_app_dir()
        initial_file = os.path.basename(current)
        self.lift(); self.update_idletasks()
        path = filedialog.asksaveasfilename(parent=self, title="Save PDF as", initialdir=initial_dir, initialfile=initial_file, defaultextension=".pdf", filetypes=[("PDF files", "*.pdf"), ("All files", "*.*")])
        if not path:
            return None
        # No .pdf append here: the caller's validation must see the
        # exact chosen path so choosing the input image itself is
        # refused as a collision instead of silently renamed.
        return path

    def create_standard_save_as(self):
        """Validate, ask for path, then create the standard PDF there."""
        try:
            self._validate_standard()
        except Exception as exc:
            self.status.set("Standard PDF not created: %s" % exc)
            messagebox.showerror(
                "Nothing was written",
                "%s\n\nNothing was written; any previous output is untouched." % exc,
                parent=self)
            return None
        path = self.ask_save_as_path(self.output_standard)
        if path:
            return self.create_standard(output_path=path, update_from_image=False)
        return None

    def create_calibrated_save_as(self):
        """Validate, ask for path, then create the calibrated PDF there."""
        try:
            self._validate_calibrated()
        except Exception as exc:
            self.status.set("Calibrated PDF not created: %s" % exc)
            messagebox.showerror(
                "Nothing was written",
                "%s\n\nNothing was written; any previous output is untouched." % exc,
                parent=self)
            return None
        path = self.ask_save_as_path(self.output_calibrated)
        if path:
            return self.create_calibrated(output_path=path, update_from_image=False)
        return None

    def create_standard(self, output_path=None, update_from_image=True):
        """Create a standard exact-size PDF using current controls or a Save-as path."""
        try:
            plan = self._validate_standard(output_path, update_from_image)
            out = plan["output_path"]
            # Guards passed: only now mutate output vars / folders.
            if output_path:
                self.split_output_path_to_vars(self.output_standard, out)
                self.output_standard_same_input.set(False)
            elif update_from_image and self.output_standard_same_input.get():
                self.update_output_paths_from_input()
            result = create_standard_pdf(
                plan["image"], out, plan["photo_w"], plan["photo_h"],
                plan["paper_w"], plan["paper_h"], plan["copies"],
                self.fill_page.get(), plan["margin"], plan["gap"],
                self.rotate.get(), self.cut_lines.get(), self.locate.get(),
                self.print_offset_x.get(), self.print_offset_y.get(),
                self.custom_base_locate.get())
            verify_pdf_output(out, expected_pages=result["pages"])
            self.status.set("Created standard PDF: {}".format(out))
            saved = self.save_settings()
            self.update_action_buttons()
            msg = ("PDF created successfully:\n\n{}\n\n"
                   "Copies printed: {} ({} per page, {} page(s)).\n"
                   "Print at 100% / Actual Size.".format(
                       out, result["copies"], result["per_page"],
                       result["pages"]))
            for warning in result.get("warnings", []):
                msg += "\n\nWarning: " + warning
            if not saved:
                msg += "\n\nWarning: settings could not be saved."
            messagebox.showinfo("PDF created", msg, parent=self)
            return result
        except Exception as exc:
            self.status.set("Standard PDF failed: {}".format(exc))
            self.update_action_buttons()
            messagebox.showerror(
                "Nothing was written",
                "%s\n\nNothing was written; any previous output is untouched." % exc,
                parent=self)
            return None

    def create_calibrated(self, output_path=None, update_from_image=True):
        """Create a calibrated PDF using current selector/settings or a Save-as path."""
        try:
            plan = self._validate_calibrated(output_path, update_from_image)
            out = plan["output_path"]
            if output_path:
                self.split_output_path_to_vars(self.output_calibrated, out)
                self.output_calibrated_same_input.set(False)
            elif update_from_image and self.output_calibrated_same_input.get():
                self.update_output_paths_from_input()
            result = create_calibrated_pdf(
                plan["image"], out, plan["box"], plan["target_w"],
                plan["target_h"], plan["paper_w"], plan["paper_h"],
                self.trim.get(), self.scale_mode.get(), self.draw_ref.get(),
                self.locate.get(), self.print_offset_x.get(),
                self.print_offset_y.get(), plan["margin"],
                self.custom_base_locate.get())
            verify_pdf_output(out, expected_pages=1)
            self.status.set("Created calibrated PDF: {}".format(out))
            saved = self.save_settings()
            self.update_action_buttons()
            msg = ("PDF created successfully:\n\n{}\n\n"
                   "Output image: {:.2f} x {:.2f} in\n"
                   "Reference: {:.2f} x {:.2f} in\n\n"
                   "Print at 100% / Actual Size.".format(
                       out, points_to_inches(result["draw_points"][0]),
                       points_to_inches(result["draw_points"][1]),
                       points_to_inches(result["reference_points"][0]),
                       points_to_inches(result["reference_points"][1])))
            for warning in result.get("warnings", []):
                msg += "\n\nWarning: " + warning
            if not saved:
                msg += "\n\nWarning: settings could not be saved."
            messagebox.showinfo("PDF created", msg, parent=self)
            return result
        except Exception as exc:
            self.status.set("Calibrated PDF failed: {}".format(exc))
            self.update_action_buttons()
            messagebox.showerror(
                "Nothing was written",
                "%s\n\nNothing was written; any previous output is untouched." % exc,
                parent=self)
            return None


def main():
    app = PrintAtSizeApp()
    app.mainloop()


if __name__ == "__main__":
    main()
