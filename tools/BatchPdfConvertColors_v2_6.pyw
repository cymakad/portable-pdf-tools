# Pure raster engine: PDFium render at the
# PDF's raw DPI -> Pillow ImageCms ICC transform -> pypdf compact
# clean image-only PDF.  Ghostscript is gone entirely (discovery,
# command builder, settings/UI); permissive deps only (pypdf,
# pypdfium2, Pillow).
# Acrobat-style profile rules per WHOLE DOCUMENT (strictest page
# wins): colour -> any profile; grayscale -> Gray/B/W only;
# black-and-white -> B/W only (CCITT G4).  CMYK requires a
# user-supplied ICC profile (none bundled).  The PDF/A preset is
# renamed "PDF/A-2b-style" and honestly labelled unvalidated - the
# original preset never produced valid PDF/A (no OutputIntent), and
# its CMYK preset crashed under literal GUI defaults; both defects
# DOCUMENTED BEHAVIOUR CHANGE (Victor signed off): output is
# image-based; live text / vectors / form fields are not preserved.
# Every original function is accounted for in the classification
# table in that report; tests/test_phase3_convertcolors.py
# re-proves it on every harness run (stage 20).

# BatchPdfConvertColors_Dark.pyw
# Python 3.6+ / Windows, macOS, Linux
# GUI batch PDF color conversion - raster engine (PDFium render at
# the PDF's raw DPI + ICC profile transform + clean image PDF).
# Dependencies (permissive only): pypdf, pypdfium2, Pillow.
# NOTE: output is image-based; live text is not preserved.

from __future__ import print_function


# --- Release layout: make the sibling workbench/ package importable ---
import os as _os, sys as _sys
_RELEASE_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _RELEASE_ROOT not in _sys.path:
    _sys.path.insert(0, _RELEASE_ROOT)

import os
import sys
import json
import time
import queue
import threading
import subprocess
import traceback
import tempfile

# -----------------------------
# Optional Python dependency check
# -----------------------------
# Permissive dependencies only, for a clean pip install:
#     ("import_name", "pip_package_name")
REQUIRED_PIP_PACKAGES = [
    ("pypdf", "pypdf"),
    ("pypdfium2", "pypdfium2"),
    ("PIL", "Pillow"),
]


# Restored in-file for the Phase 3 swap (verbatim from the
# frozen original) so this module needs no core import.
def ensure_python_packages():
    """Check-only dependency check (no runtime pip-install).

    Install dependencies first:  pip install -r requirements.txt
    """
    missing = []
    for import_name, pip_name in REQUIRED_PIP_PACKAGES:
        try:
            __import__(import_name)
        except ImportError:
            missing.append(pip_name)
    if missing:
        raise RuntimeError(
            "Missing Python package(s): %s. Install with: "
            "pip install -r requirements.txt" % ", ".join(missing))


try:
    ensure_python_packages()
except Exception:
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("Dependency error", traceback.format_exc())
        root.destroy()
    except Exception:
        pass
    raise

try:
    import tkinter as tk
    import tkinter.font as tkfont
    from tkinter import ttk, filedialog, messagebox
except Exception as exc:
    raise RuntimeError("tkinter is required. It is normally included with Python installers. %s" % exc)

# --- Phase B output-verification guards (2026-12-18) ---
from workbench.core.output_guards import (
    NoOutputError, reject_output_collisions, verify_pdf_output,
    write_pdf_atomically)

APP_NAME = "Batch PDF Convert Colors"
APP_VERSION = "ver 2.6 unified theme"


def get_app_dir():
    try:
        if getattr(sys, "frozen", False):
            return os.path.dirname(os.path.abspath(sys.executable))
        return os.path.dirname(os.path.abspath(__file__))
    except Exception:
        return os.getcwd()


SETTINGS_FILE = os.path.join(get_app_dir(), "batch_pdf_convert_colors_settings.json")

# =====================================================================
# Shared BatchPdfTool theme v1 - identical block in every tool script.
# Light and dark palettes are contrast-checked against WCAG 2.2 AA:
# body text >= 4.5:1, large text / UI components / borders >= 3:1.
# Dark mode uses off-black surfaces and off-white text to avoid halation,
# with slightly desaturated accents (no pure #000000 / #ffffff pairs).
# When updating colors, change them here in ALL five scripts together.
# =====================================================================
SHARED_LIGHT={
"bg":"#eef1f6","panel":"#ffffff","panel_alt":"#f7f9fc","panel2":"#f7f9fc",
"text":"#101828","muted":"#475467",
"accent":"#175cd3","accent_text":"#ffffff","accent_hover":"#2970ff","accent_pressed":"#1043a3",
"action_bg":"#175cd3","action_hover":"#2970ff","action_pressed":"#1043a3","action_text":"#ffffff",
"border":"#6f7b8d","canvas":"#dfe5ee",
"entry":"#ffffff","entry_bg":"#ffffff","entry_fg":"#101828","entry_focus_bg":"#eaf1ff",
"button":"#e6eaf0","button_bg":"#e6eaf0","button_hover":"#d7dee8","button_pressed":"#c5cedb","button_fg":"#101828",
"check_hover":"#e3e9f2","disabled_bg":"#edf0f5","disabled_fg":"#5d6b7e",
"selection_bg":"#175cd3","selection_fg":"#ffffff","inactive_selection_bg":"#47679a","inactive_selection_fg":"#ffffff",
"field":"#d92d20","selected":"#1570ef","changed":"#b54708",
"tab":"#e6eaf0","tab_sel":"#ffffff","combo":"#ffffff",
"scroll_trough":"#e3e8ef","scroll_thumb":"#69737f","scroll_arrow":"#344054",
"menu_bg":"#ffffff","menu_fg":"#101828","menu_active_bg":"#175cd3","menu_active_fg":"#ffffff","menu_disabled_fg":"#98a2b3",
"danger":"#b42318","error":"#fee4e2","warning":"#fef0c7","mapped":"#d1fadf"}
SHARED_DARK={
"bg":"#0c111d","panel":"#161b26","panel_alt":"#1d2433","panel2":"#1d2433",
"text":"#f2f4f7","muted":"#cdd3dc",
"accent":"#84caff","accent_text":"#0c111d","accent_hover":"#a5d8ff","accent_pressed":"#539bf5",
"action_bg":"#84caff","action_hover":"#a5d8ff","action_pressed":"#539bf5","action_text":"#0c111d",
"border":"#6b7488","canvas":"#0c111d",
"entry":"#0c111d","entry_bg":"#0c111d","entry_fg":"#f2f4f7","entry_focus_bg":"#14243d",
"button":"#2a3342","button_bg":"#2a3342","button_hover":"#364153","button_pressed":"#1d2433","button_fg":"#f2f4f7",
"check_hover":"#232b3a","disabled_bg":"#12161f","disabled_fg":"#7d8598",
"selection_bg":"#1f6feb","selection_fg":"#ffffff","inactive_selection_bg":"#14345c","inactive_selection_fg":"#ffffff",
"field":"#f97066","selected":"#84caff","changed":"#fdb022",
"tab":"#1d2433","tab_sel":"#2a3342","combo":"#0c111d",
"scroll_trough":"#10151f","scroll_thumb":"#5b6880","scroll_arrow":"#d0d5dd",
"menu_bg":"#161b26","menu_fg":"#f2f4f7","menu_active_bg":"#1f6feb","menu_active_fg":"#ffffff","menu_disabled_fg":"#707889",
"danger":"#f97066","error":"#3f1d20","warning":"#3f2c10","mapped":"#10362a"}

LIGHT_THEME = {
    "bg": "#f3f4f6",
    "panel": "#ffffff",
    "panel_alt": "#f8fafc",
    "text": "#000000",
    "muted": "#111827",
    "accent": "#003ea8",
    "accent_text": "#ffffff",
    "selection_bg": "#0057d9",
    "selection_fg": "#ffffff",
    "inactive_selection_bg": "#0047b3",
    "inactive_selection_fg": "#ffffff",
    "entry_focus_bg": "#dbeafe",
    "action_bg": "#003ea8",
    "action_hover": "#0057d9",
    "action_pressed": "#002f7a",
    "action_text": "#ffffff",
    "border": "#374151",
    "entry_bg": "#ffffff",
    "entry_fg": "#000000",
    "button_bg": "#e5e7eb",
    "button_fg": "#000000",
    "canvas": "#e5e7eb",
    "danger": "#b00020",
    "disabled_bg": "#e5e7eb",
    "disabled_fg": "#6b7280",
}

DARK_THEME = {
    "bg": "#000000",
    "panel": "#111827",
    "panel_alt": "#1f2937",
    "text": "#ffffff",
    "muted": "#f9fafb",
    "accent": "#93c5fd",
    "accent_text": "#000000",
    "selection_bg": "#1d4ed8",
    "selection_fg": "#ffffff",
    "inactive_selection_bg": "#1e3a8a",
    "inactive_selection_fg": "#ffffff",
    "entry_focus_bg": "#172554",
    "action_bg": "#1d4ed8",
    "action_hover": "#2563eb",
    "action_pressed": "#1e40af",
    "action_text": "#ffffff",
    "border": "#d1d5db",
    "entry_bg": "#111827",
    "entry_fg": "#ffffff",
    "button_bg": "#374151",
    "button_fg": "#ffffff",
    "canvas": "#030712",
    "danger": "#ffb4ab",
    "disabled_bg": "#1f2937",
    "disabled_fg": "#9ca3af",
}
LIGHT_THEME.update(SHARED_LIGHT)
DARK_THEME.update(SHARED_DARK)

# -----------------------------
# Native drag-and-drop for PDF files (Windows)
# -----------------------------

# Module-level keep-alive: Windows holds a raw pointer to this callback;
# if Python garbage-collects the thunk, invoking it crashes the process.
_DND_CALLBACK_REFS = []
def hook_native_drag_drop(tkwin, on_files):
    """Hook Explorer file drops (WM_DROPFILES) onto tkwin's OS window.

    on_files(pdf_paths, skipped_count, screen_point_or_None) runs on the Tk
    thread shortly after each drop. The Windows callback never touches Tk;
    a lightweight poller delivers batches on the interpreter thread.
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
        user.ClientToScreen.argtypes = [HWND, ctypes.c_void_p]; user.ClientToScreen.restype = BOOL
        shell.DragAcceptFiles.argtypes = [HWND, BOOL]
        shell.DragQueryFileW.argtypes = [HANDLE, UINT, wintypes.LPWSTR, UINT]; shell.DragQueryFileW.restype = UINT
        shell.DragQueryPoint.argtypes = [HANDLE, ctypes.c_void_p]; shell.DragQueryPoint.restype = BOOL
        shell.DragFinish.argtypes = [HANDLE]
        proto = ctypes.WINFUNCTYPE(LONG_PTR, HWND, UINT, WPARAM, LPARAM)
        WM_DROPFILES = 0x0233; GWL_WNDPROC = -4
        pending = []

        def wnd_proc(hwnd, msg, wp, lp):
            # Runs while Tcl dispatches messages: never touch Tk here.
            try:
                if msg == WM_DROPFILES and wp:
                    try:
                        pt = wintypes.POINT()
                        shell.DragQueryPoint(wp, ctypes.byref(pt))
                        user.ClientToScreen(hwnd, ctypes.byref(pt))
                        count = int(shell.DragQueryFileW(wp, 0xFFFFFFFF, None, 0))
                        buf = ctypes.create_unicode_buffer(1024); names = []
                        for i in range(count):
                            n = int(shell.DragQueryFileW(wp, i, buf, ctypes.sizeof(buf)))
                            if n:
                                names.append(buf.value)
                        shell.DragFinish(wp)
                        pending.append((names, (int(pt.x), int(pt.y))))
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
        _DND_CALLBACK_REFS.append((proc_ref, old_proc))          # keep alive for app lifetime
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

        def split_batch(names):
            pdfs = []; skipped = 0
            for item in names:
                p = str(item).strip().strip('"')
                q = os.path.expanduser(p)
                if os.path.isdir(q):
                    pdfs.extend(os.path.join(q, x) for x in sorted(os.listdir(q)) if x.lower().endswith(".pdf"))
                elif q.lower().endswith(".pdf"):
                    pdfs.append(q)
                else:
                    skipped += 1
            return pdfs, skipped

        def drain():
            if not bool(tkwin.winfo_exists()):
                return
            try:
                while pending:
                    names, point = pending.pop(0)
                    pdfs, skipped = split_batch(names)
                    if pdfs or skipped:
                        try:
                            on_files(pdfs, skipped, point)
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


# -----------------------------
# Scrollable layout copied/adapted from image_on_paper_scale.py style
# -----------------------------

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
    """Scrollable frame with auto-hide vertical and horizontal scrollbars."""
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
        req_w = max(self.inner.winfo_reqwidth(), self.canvas.winfo_width())
        req_h = max(self.inner.winfo_reqheight(), self.canvas.winfo_height())
        self.canvas.configure(scrollregion=(0, 0, req_w, req_h))
        self.vbar.set(*self.canvas.xview() if False else self.canvas.yview())
        self.hbar.set(*self.canvas.xview())

    def _on_canvas_configure(self, event=None):
        req_width = self.inner.winfo_reqwidth()
        canvas_width = self.canvas.winfo_width()
        # Expand only if content is narrower. If content is wider, allow horizontal scrollbar.
        self.canvas.itemconfigure(self.window_id, width=max(req_width, canvas_width))
        self._update_scroll_region()

    def _bind_wheel(self, event=None):
        self.canvas.bind_all("<MouseWheel>", self._on_mousewheel)
        self.canvas.bind_all("<Button-4>", self._on_mousewheel)
        self.canvas.bind_all("<Button-5>", self._on_mousewheel)
        self.canvas.bind_all("<Shift-MouseWheel>", self._on_shift_mousewheel)

    def _unbind_wheel(self, event=None):
        self.canvas.unbind_all("<MouseWheel>")
        self.canvas.unbind_all("<Button-4>")
        self.canvas.unbind_all("<Button-5>")
        self.canvas.unbind_all("<Shift-MouseWheel>")

    def _on_mousewheel(self, event):
        if getattr(event, "num", None) == 4:
            self.canvas.yview_scroll(-3, "units")
        elif getattr(event, "num", None) == 5:
            self.canvas.yview_scroll(3, "units")
        else:
            delta = int(-1 * (event.delta / 120)) if event.delta else 0
            self.canvas.yview_scroll(delta * 3, "units")

    def _on_shift_mousewheel(self, event):
        delta = int(-1 * (event.delta / 120)) if event.delta else 0
        self.canvas.xview_scroll(delta * 3, "units")

# -----------------------------
# Raster colour-conversion engine (Phase 3 swap)
# -----------------------------
# Victor-approved design (2026-12-15): render each page with PDFium
# at the PDF's raw DPI, apply the user-selected ICC profile with
# Pillow ImageCms (littleCMS), and write a compact, clean image-only
# PDF with pypdf.  Permissive dependencies only (pypdf, pypdfium2,
# Pillow) - a clean pip install, publishable on GitHub.
#
# DOCUMENTED BEHAVIOUR CHANGE (Victor signed off): the output is
# image-based.  Live text, vector graphics and form fields are NOT
# preserved - every page becomes one image.  This is stated in the
# GUI and must stay stated in the README.
#
# Acrobat-style profile rules, decided per WHOLE DOCUMENT (strictest
# page wins, one output profile): a colour document may convert to
# any target; a grayscale document only to Gray / B/W targets; a
# black-and-white document only to B/W.  The engine enforces this
# (convert_pdf_colors raises ValueError), not just the GUI.
#
# Measured basis: bench_convert/RESULTS.md (prototype vs the
# original engine on 8 cases x 4 presets).

import datetime
import io
import math
import struct

FALLBACK_DPI = 300      # pages with no embedded raster (vector/text)
TEXT_DPI_FLOOR = 300    # pages containing live text render at >= this
RAW_DPI_FLOOR = 150     # Phase B: image pages render at >= this even
                        # when the embedded image's raw DPI is tiny
                        # (huge display size); below this the page
                        # rendered a few pixels wide and still "OK".
DETECT_DPI = 100        # colour-type detection render resolution
JPEG_QUALITY = 90

# Document colour types, strictest last-wins ordering for the
# whole-document decision: colour > gray > bw.
DOC_TYPE_COLOUR = "colour"
DOC_TYPE_GRAY = "gray"
DOC_TYPE_BW = "bw"

PRESETS = {
    "Grey Gamma 2.2": {
        "target": "gray",
        "suffix": "_GreyGamma22",
        "description": "Convert to grayscale (Grey Gamma 2.2 profile embedded). "
                       "Output is image-based: live text is not preserved.",
    },
    "sRGB IEC61966-2.1": {
        "target": "srgb",
        "suffix": "_sRGB",
        "description": "Convert to sRGB IEC61966-2.1 (profile embedded). "
                       "Colour documents only. Output is image-based.",
    },
    "Generic CMYK (user ICC profile)": {
        "target": "cmyk",
        "suffix": "_CMYK",
        "description": "Convert to CMYK using YOUR ICC profile (required - "
                       "no CMYK profile is bundled). Colour documents only. "
                       "Output is image-based.",
    },
    "Black & White (CCITT G4)": {
        "target": "bw",
        "suffix": "_BW",
        "description": "Convert to 1-bit black & white, CCITT G4 compressed. "
                       "Lossless for true B/W documents. Output is image-based.",
    },
    "PDF/A-2b-style + Grey Gamma 2.2": {
        "target": "pdfa",
        "suffix": "_PDFA2b_GreyGamma22",
        "description": "Grayscale with PDF/A-2b-style structure (XMP pdfaid, "
                       "OutputIntent, file ID). NOT validated against "
                       "veraPDF - do not claim PDF/A-2b conformance.",
    },
}

# Preset names from the legacy settings file -> current names.
LEGACY_PRESET_NAMES = {
    "sRGB IEC61966-2.1 / DeviceRGB": "sRGB IEC61966-2.1",
    "Generic CMYK / DeviceCMYK": "Generic CMYK (user ICC profile)",
    "PDF/A-2b + Grey Gamma 2.2": "PDF/A-2b-style + Grey Gamma 2.2",
}

# Which targets each document colour type may convert to (Acrobat rule).
VALID_TARGETS = {
    DOC_TYPE_COLOUR: ("gray", "srgb", "cmyk", "bw", "pdfa"),
    DOC_TYPE_GRAY: ("gray", "bw", "pdfa"),
    DOC_TYPE_BW: ("bw",),
}

# Rendering intents: label -> littleCMS intent number.
RENDERING_INTENTS = [
    ("Default", 0),
    ("Perceptual", 0),
    ("Relative Colorimetric", 1),
    ("Saturation", 2),
    ("Absolute Colorimetric", 3),
]


def normalize_preset_name(name):
    """Map a (possibly legacy) preset name to a current PRESETS key."""
    if name in PRESETS:
        return name
    return LEGACY_PRESET_NAMES.get(name, "Grey Gamma 2.2")


def valid_presets_for(doc_type):
    """Preset names a document of this colour type may convert to."""
    targets = VALID_TARGETS.get(doc_type, VALID_TARGETS[DOC_TYPE_COLOUR])
    return [name for name, p in PRESETS.items() if p["target"] in targets]


def valid_presets_for_types(doc_types):
    """Intersection over several documents (batch GUI): only presets
    valid for EVERY queued document are offered."""
    if not doc_types:
        return list(PRESETS.keys())
    allowed = None
    for t in doc_types:
        names = set(valid_presets_for(t))
        allowed = names if allowed is None else (allowed & names)
    return [name for name in PRESETS if name in allowed]


# ---- synthesized ICC profiles (from published constants; ours to ship) ----

def _icc_s15(x):
    return struct.pack(">i", int(round(x * 65536)))


def _icc_u8f8(x):
    return struct.pack(">H", int(round(x * 256)))


def _icc_xyz(x, y, z):
    return b"XYZ " + b"\0\0\0\0" + _icc_s15(x) + _icc_s15(y) + _icc_s15(z)


def _icc_desc(text):
    a = text.encode("ascii") + b"\0"
    return (b"desc" + b"\0\0\0\0" + struct.pack(">I", len(a)) + a
            + struct.pack(">I", 0) + struct.pack(">I", 0)
            + struct.pack(">H", 0) + b"\0" + b"\0" * 67)


def _icc_text(text):
    return b"text" + b"\0\0\0\0" + text.encode("ascii") + b"\0"


def _icc_para_srgb():
    params = [2.4, 1 / 1.055, 0.055 / 1.055, 1 / 12.92, 0.04045]
    return (b"para" + b"\0\0\0\0" + struct.pack(">HH", 3, 0)
            + b"".join(_icc_s15(p) for p in params))


def _icc_curv_gamma(g):
    return b"curv" + b"\0\0\0\0" + struct.pack(">I", 1) + _icc_u8f8(g)


_ICC_D50 = (0.9642, 1.0, 0.8249)


def _icc_build(space, tags):
    header = bytearray(128)
    n = len(tags)
    offset = 128 + 4 + 12 * n
    entries = b""
    data = b""
    for sig, blob in tags:
        data += b"\0" * ((-len(data)) % 4)
        entries += sig + struct.pack(">II", offset + len(data), len(blob))
        data += blob
    struct.pack_into(">I", header, 0, offset + len(data))
    header[4:8] = b"lcms"
    struct.pack_into(">I", header, 8, 0x02100000)      # ICC v2.1
    header[12:16] = b"mntr"
    header[16:20] = space
    header[20:24] = b"XYZ "
    struct.pack_into(">HHHHHH", header, 24, 2026, 12, 15, 0, 0, 0)
    header[36:40] = b"acsp"
    header[40:44] = b"MSFT"
    header[48:52] = b"none"
    struct.pack_into(">I", header, 64, 0)
    header[68:80] = (_icc_s15(_ICC_D50[0]) + _icc_s15(_ICC_D50[1])
                     + _icc_s15(_ICC_D50[2]))
    header[80:84] = b"none"
    return bytes(header) + struct.pack(">I", n) + entries + data


def srgb_profile_bytes():
    """sRGB IEC61966-2.1 profile synthesized from published constants."""
    return _icc_build(b"RGB ", [
        (b"desc", _icc_desc("sRGB IEC61966-2.1 (synthesized)")),
        (b"cprt", _icc_text(
            "No copyright - built from published IEC 61966-2.1 constants")),
        (b"wtpt", _icc_xyz(*_ICC_D50)),
        (b"rXYZ", _icc_xyz(0.4360657, 0.2224885, 0.0139160)),
        (b"gXYZ", _icc_xyz(0.3851471, 0.7168732, 0.0970764)),
        (b"bXYZ", _icc_xyz(0.1430664, 0.0606079, 0.7140961)),
        (b"rTRC", _icc_para_srgb()),
        (b"gTRC", _icc_para_srgb()),
        (b"bTRC", _icc_para_srgb()),
    ])


def gray_gamma22_profile_bytes():
    """Grey Gamma 2.2 profile synthesized from the plain gamma curve."""
    return _icc_build(b"GRAY", [
        (b"desc", _icc_desc("Grey Gamma 2.2 (synthesized)")),
        (b"cprt", _icc_text("No copyright - plain gamma 2.2 curve")),
        (b"wtpt", _icc_xyz(*_ICC_D50)),
        (b"kTRC", _icc_curv_gamma(2.2)),
    ])


# ---- raw-DPI detection (geometry-derived; metadata is not trusted) ----

def _compose_matrix(m1, m2):
    """Apply m1 then m2 (PDF row-vector convention)."""
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return [a1 * a2 + b1 * c2, a1 * b2 + b1 * d2,
            c1 * a2 + d1 * c2, c1 * b2 + d1 * d2,
            e1 * a2 + f1 * c2 + e2, e1 * b2 + f1 * d2 + f2]


def _scan_page_images(reader, resources, content_obj, ctm, page_area,
                      found, depth=0):
    from pypdf.generic import ContentStream
    if depth > 6 or content_obj is None:
        return
    try:
        cs = ContentStream(content_obj, reader)
    except Exception:
        return
    stack = []
    xobjects = {}
    try:
        xo = resources.get("/XObject") if resources else None
        if xo:
            xobjects = xo.get_object()
    except Exception:
        pass
    for operands, operator in cs.operations:
        op = (operator.decode("latin-1") if isinstance(operator, bytes)
              else str(operator))
        if op == "q":
            stack.append(list(ctm))
        elif op == "Q":
            if stack:
                ctm = stack.pop()
        elif op == "cm":
            ctm = _compose_matrix([float(x) for x in operands], ctm)
        elif op == "Do" and operands:
            ref = xobjects.get(str(operands[0]))
            if ref is None:
                continue
            obj = ref.get_object()
            subtype = str(obj.get("/Subtype", ""))
            if subtype == "/Image":
                w_px, h_px = int(obj["/Width"]), int(obj["/Height"])
                disp_w = math.hypot(ctm[0], ctm[1])
                disp_h = math.hypot(ctm[2], ctm[3])
                if disp_w and disp_h:
                    found.append({
                        "px": [w_px, h_px],
                        "dpi_x": w_px / (disp_w / 72.0),
                        "dpi_y": h_px / (disp_h / 72.0),
                        "coverage": disp_w * disp_h / page_area
                        if page_area else 0.0,
                    })
            elif subtype == "/Form":
                m = [float(x) for x in obj.get("/Matrix", [1, 0, 0, 1, 0, 0])]
                _scan_page_images(reader, obj.get("/Resources", resources),
                                  obj, _compose_matrix(m, ctm),
                                  page_area, found, depth + 1)


def detect_page_raw_dpi(reader, page):
    """Raw (native) DPI of one page: effective DPI of its dominant
    embedded image (largest coverage, >=1% of page area), or None
    when the page carries no raster (pure vector/text)."""
    mb = page.mediabox
    w_pt, h_pt = float(mb.width), float(mb.height)
    found = []
    _scan_page_images(reader, page.get("/Resources"), page.get_contents(),
                      [1, 0, 0, 1, 0, 0], w_pt * h_pt, found)
    real = [f for f in found if f["coverage"] >= 0.01]
    if not real:
        return None
    dominant = max(real, key=lambda f: f["coverage"])
    return int(round(min(dominant["dpi_x"], dominant["dpi_y"])))


# ---- document colour-type detection (rendered pixels) ----

def classify_page_colour(img):
    """colour / gray / bw from a rendered RGB page image.

    Colour: >0.05% of pixels with channel spread > 24 (JPEG chroma
    noise on gray scans stays well under this).  B/W: <0.5% midtone
    pixels (anti-aliased edges of a true 1-bit page).  Else gray.
    Histogram-based so detection stays fast on many-page documents.
    """
    from PIL import ImageChops
    small = img
    if max(img.size) > 800:
        small = img.copy()
        small.thumbnail((800, 800))
    n = small.size[0] * small.size[1]
    if not n:
        raise NoOutputError("Rendered page has no pixels to classify.")
    r, g, b = small.split()
    chroma = ImageChops.subtract(
        ImageChops.lighter(ImageChops.lighter(r, g), b),
        ImageChops.darker(ImageChops.darker(r, g), b))
    colour_frac = sum(chroma.histogram()[25:]) / float(n)
    if colour_frac > 0.0005:
        return DOC_TYPE_COLOUR
    hist = small.convert("L").histogram()
    midtone_frac = sum(hist[17:239]) / float(n)
    if midtone_frac < 0.005:
        return DOC_TYPE_BW
    return DOC_TYPE_GRAY


def _open_pdfium(path):
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(path)
    try:
        doc.init_forms()
    except Exception:
        pass
    return doc


def _render_page_rgb(doc, index, dpi):
    page = doc[index]
    bmp = page.render(scale=dpi / 72.0)
    return bmp.to_pil().convert("RGB")


def detect_document_colour_type(path):
    """Whole-document colour type: strictest page wins
    (colour > gray > bw).  Returns (doc_type, [per-page types])."""
    try:
        if _input_page_count(path) == 0:
            raise _EmptyDocumentError(
                "%s has 0 pages - there is nothing to convert."
                % os.path.basename(str(path)))
    except _EmptyDocumentError:
        raise
    except Exception:
        pass  # PDFium below reports the real read error
    doc = _open_pdfium(path)
    try:
        if len(doc) == 0:
            raise _EmptyDocumentError(
                "%s has 0 pages - there is nothing to convert."
                % os.path.basename(str(path)))
        types = [classify_page_colour(_render_page_rgb(doc, i, DETECT_DPI))
                 for i in range(len(doc))]
    finally:
        doc.close()
    if DOC_TYPE_COLOUR in types:
        return DOC_TYPE_COLOUR, types
    if DOC_TYPE_GRAY in types:
        return DOC_TYPE_GRAY, types
    return DOC_TYPE_BW, types


# ---- output writing ----

def _jpeg_bytes(img):
    buf = io.BytesIO()
    kw = {"quality": JPEG_QUALITY}
    if img.mode == "RGB":
        kw["subsampling"] = 0
    img.save(buf, "JPEG", **kw)
    return buf.getvalue()


def _ccitt_bytes(gray_img):
    """Bilevel threshold + CCITT G4 stream via single-strip TIFF."""
    bw = gray_img.point(lambda v: 255 if v >= 128 else 0).convert("1")
    buf = io.BytesIO()
    # single strip: concatenated G4 strips are not one valid stream
    bw.save(buf, "TIFF", compression="group4", tiffinfo={278: bw.height})
    data = buf.getvalue()
    endian = "<" if data[:2] == b"II" else ">"
    ifd = struct.unpack(endian + "I", data[4:8])[0]
    n = struct.unpack(endian + "H", data[ifd:ifd + 2])[0]
    tags = {}
    for i in range(n):
        e = data[ifd + 2 + 12 * i: ifd + 14 + 12 * i]
        tag, typ, cnt = struct.unpack(endian + "HHI", e[:8])
        tags[tag] = (typ, cnt, e[8:12])

    def longs(tag):
        typ, cnt, val = tags[tag]
        if cnt == 1:
            return [struct.unpack(endian + "I", val)[0]]
        off = struct.unpack(endian + "I", val)[0]
        return list(struct.unpack(endian + "I" * cnt,
                                  data[off:off + 4 * cnt]))

    strips = b"".join(data[o:o + c] for o, c in zip(longs(273), longs(279)))
    return strips, bw


def _pdf_stream(writer, data, entries):
    from pypdf.generic import StreamObject
    s = StreamObject()
    s._data = data
    s.update(entries)
    return writer._add_object(s)


def _icc_stream_ref(writer, icc_bytes, ncomp, alternate):
    from pypdf.generic import NameObject, NumberObject
    return _pdf_stream(writer, icc_bytes, {
        NameObject("/N"): NumberObject(ncomp),
        NameObject("/Alternate"): NameObject(alternate)})


def _profile_colour_space(icc_bytes):
    """ICC header colour-space signature, e.g. b'RGB ', b'GRAY', b'CMYK'."""
    if len(icc_bytes) < 20:
        return b""
    return icc_bytes[16:20]


def _add_pdfa_style(writer, title):
    """PDF/A-2b-style structure: pdfaid XMP (with title/dates, stream
    NOT compressed), OutputIntent with embedded gray profile,
    MarkInfo, trailer file ID, Info/XMP title consistency.
    Honestly labelled 'style': not veraPDF-validated."""
    from pypdf.generic import (ArrayObject, BooleanObject, NameObject,
                               TextStringObject, DictionaryObject)
    now = datetime.datetime.now(datetime.timezone.utc)
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    esc = (title.replace("&", "&amp;").replace("<", "&lt;")
           .replace(">", "&gt;"))
    xmp = ('<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>'
           '<x:xmpmeta xmlns:x="adobe:ns:meta/">'
           '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
           '<rdf:Description rdf:about="" '
           'xmlns:pdfaid="http://www.aiim.org/pdfa/ns/id/">'
           '<pdfaid:part>2</pdfaid:part>'
           '<pdfaid:conformance>B</pdfaid:conformance>'
           '</rdf:Description>'
           '<rdf:Description rdf:about="" '
           'xmlns:dc="http://purl.org/dc/elements/1.1/">'
           '<dc:title><rdf:Alt><rdf:li xml:lang="x-default">%s</rdf:li>'
           '</rdf:Alt></dc:title></rdf:Description>'
           '<rdf:Description rdf:about="" '
           'xmlns:xmp="http://ns.adobe.com/xap/1.0/">'
           '<xmp:CreateDate>%s</xmp:CreateDate>'
           '<xmp:ModifyDate>%s</xmp:ModifyDate>'
           '<xmp:CreatorTool>Batch PDF Convert Colors</xmp:CreatorTool>'
           '</rdf:Description></rdf:RDF></x:xmpmeta>'
           '<?xpacket end="w"?>' % (esc, stamp, stamp)).encode("utf-8")
    # raw _data with no /Filter: the Metadata stream stays uncompressed
    meta = _pdf_stream(writer, xmp, {
        NameObject("/Type"): NameObject("/Metadata"),
        NameObject("/Subtype"): NameObject("/XML")})
    root = writer._root_object
    root[NameObject("/Metadata")] = meta
    mark = DictionaryObject()
    mark[NameObject("/Marked")] = BooleanObject(True)
    root[NameObject("/MarkInfo")] = mark
    dest = _icc_stream_ref(writer, gray_gamma22_profile_bytes(), 1,
                           "/DeviceGray")
    intent = DictionaryObject()
    intent[NameObject("/Type")] = NameObject("/OutputIntent")
    intent[NameObject("/S")] = NameObject("/GTS_PDFA1")
    intent[NameObject("/OutputConditionIdentifier")] = \
        TextStringObject("Grey Gamma 2.2")
    intent[NameObject("/DestOutputProfile")] = dest
    root[NameObject("/OutputIntents")] = ArrayObject([intent])
    writer.add_metadata({
        "/Title": title,
        "/Creator": "Batch PDF Convert Colors",
        "/Producer": "Batch PDF Convert Colors (raster engine)",
        "/CreationDate": now.strftime("D:%Y%m%d%H%M%SZ"),
        "/ModDate": now.strftime("D:%Y%m%d%H%M%SZ"),
    })
    writer.generate_file_identifiers()


class _EmptyDocumentError(NoOutputError):
    """Input/result is empty: batch runners count it skipped-empty."""


def _validate_preset_and_icc(preset_name, output_icc="",
                             rendering_intent=0):
    """Instruction-level validation, before any page is rendered.

    Unknown preset/intent, CMYK without ICC, ICC supplied for the
    B/W preset (previously silently ignored), missing/corrupt ICC
    and ICC colour-space mismatch are all rejected here by name.
    Returns (preset_name, target, user_icc_bytes).  The Acrobat
    document-type rule itself inherently needs the detection render
    (or the GUI's add-time cached type); everything else is checked
    first, which is what 'where feasible' means for this engine.
    """
    if preset_name in LEGACY_PRESET_NAMES:
        preset_name = LEGACY_PRESET_NAMES[preset_name]
    if preset_name not in PRESETS:
        raise NoOutputError(
            "Unknown conversion profile %r - choose one of: %s."
            % (preset_name, ", ".join(PRESETS)))
    target = PRESETS[preset_name]["target"]
    if isinstance(rendering_intent, bool) or rendering_intent not in (0, 1, 2, 3):
        raise NoOutputError(
            "Rendering intent must be 0, 1, 2 or 3 (got %r)."
            % (rendering_intent,))
    icc_path = str(output_icc or "").strip()
    user_icc_bytes = b""
    if target == "bw" and icc_path:
        raise NoOutputError(
            "An ICC profile (%s) was supplied with the Black & White "
            "preset, which cannot use one - clear the ICC field or "
            "choose a colour/gray profile. Nothing was written."
            % icc_path)
    if target == "cmyk" and not icc_path:
        raise NoOutputError(
            "CMYK conversion requires your own ICC profile - none is "
            "bundled (no permissively-licensed CMYK profile exists). "
            "Choose a press profile with 'Browse ICC...' first.")
    if icc_path:
        if not os.path.isfile(icc_path):
            raise NoOutputError(
                "The selected ICC profile was not found: %s" % icc_path)
        with open(icc_path, "rb") as f:
            user_icc_bytes = f.read()
        if len(user_icc_bytes) < 128 or user_icc_bytes[36:40] != b"acsp":
            raise NoOutputError(
                "The selected ICC profile %s is corrupt (no valid ICC "
                "header)." % icc_path)
        want_space = {"gray": b"GRAY", "pdfa": b"GRAY", "srgb": b"RGB ",
                      "cmyk": b"CMYK"}.get(target)
        space = _profile_colour_space(user_icc_bytes)
        if want_space and space != want_space:
            raise NoOutputError(
                "The selected ICC profile is a %s profile, but the %s "
                "preset needs a %s profile."
                % (space.decode("latin-1").strip() or "unknown",
                   preset_name, want_space.decode("latin-1").strip()))
        try:
            from PIL import ImageCms
            ImageCms.getOpenProfile(io.BytesIO(user_icc_bytes))
        except Exception as exc:
            raise NoOutputError(
                "The selected ICC profile %s cannot be parsed (%s)."
                % (icc_path, exc))
    return preset_name, target, user_icc_bytes


def _document_is_blank(path):
    """True when every page renders (near-)white at detection DPI.

    Only consulted on the Acrobat-rejection path, to name the real
    cause: a blank document classifies as B/W, so 'cannot convert
    bw to Gray' alone is confusing.
    """
    doc = _open_pdfium(path)
    try:
        if len(doc) == 0:
            return True
        for i in range(len(doc)):
            img = _render_page_rgb(doc, i, DETECT_DPI)
            if min(band[0] for band in img.getextrema()) < 250:
                return False
        return True
    finally:
        doc.close()


def _check_suffix(suffix):
    suffix = "" if suffix is None else str(suffix)
    if ("/" in suffix or "\\" in suffix or "\x00" in suffix
            or suffix.strip() in (".", "..")):
        raise NoOutputError(
            "Filename suffix %r must not contain path separators or "
            "'..' - the output would be written outside the output "
            "folder." % suffix)
    return suffix


def _nominal_output(input_pdf, output_dir, suffix):
    base = os.path.splitext(os.path.basename(str(input_pdf)))[0]
    return os.path.join(output_dir, base + (suffix or "_converted") + ".pdf")


def _planned_outputs(files, output_dir, suffix, overwrite, inplace):
    if inplace:
        seen, problems = {}, []
        for f in files:
            key = os.path.normcase(os.path.realpath(os.path.abspath(str(f))))
            if key in seen:
                problems.append("duplicate input %r listed twice" % str(f))
            seen[key] = f
        if problems:
            raise NoOutputError(
                "Output collision - nothing was written:\n- "
                + "\n- ".join(problems))
        return list(files)
    nominal = [_nominal_output(f, output_dir, suffix) for f in files]
    reject_output_collisions(nominal, files)
    planned = [safe_output_name(f, output_dir, suffix, overwrite)
               for f in files]
    reject_output_collisions(planned, files)
    return planned


def _input_page_count(path):
    from pypdf import PdfReader
    reader = PdfReader(path)
    try:
        return len(reader.pages)
    finally:
        try:
            reader.close()
        except Exception:
            pass


def convert_pdf_colors(input_pdf, output_pdf, preset_name, output_icc="",
                       rendering_intent=0):
    """Convert one PDF with the raster engine.  Returns an info dict
    {preset, target, doc_type, page_types, pages, warnings}.

    Raises ValueError when the Acrobat profile rule forbids the
    conversion (e.g. grayscale document -> sRGB), when CMYK is asked
    for without a user ICC profile, or when a supplied profile's
    colour space does not match the target.
    """
    from PIL import ImageCms
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import (ArrayObject, BooleanObject,
                               DictionaryObject, NameObject, NumberObject,
                               StreamObject)

    # Phase B: every instruction-level rejection (unknown preset /
    # intent, CMYK-no-ICC, B/W-with-ICC, missing/corrupt/wrong-space
    # ICC) happens BEFORE any page is rendered for detection.  Only
    # the Acrobat document-type rule needs the detection render.
    preset_name, target, user_icc_bytes = _validate_preset_and_icc(
        preset_name, output_icc, rendering_intent)
    if not os.path.isfile(input_pdf):
        raise NoOutputError("Input PDF not found: %s" % input_pdf)
    _probe = PdfReader(input_pdf)
    try:
        if len(_probe.pages) == 0:
            raise _EmptyDocumentError(
                "%s has 0 pages - there is nothing to convert."
                % os.path.basename(str(input_pdf)))
        for _i, _page in enumerate(_probe.pages):
            _mb = _page.mediabox
            if not (float(_mb.width) > 0 and float(_mb.height) > 0):
                raise NoOutputError(
                    "Page %d of %s has no size (%s x %s pt) - it "
                    "would convert to a blank page."
                    % (_i + 1, os.path.basename(str(input_pdf)),
                       float(_mb.width), float(_mb.height)))
    finally:
        try:
            _probe.close()
        except Exception:
            pass

    doc_type, page_types = detect_document_colour_type(input_pdf)
    if target not in VALID_TARGETS[doc_type]:
        if doc_type == DOC_TYPE_BW and _document_is_blank(input_pdf):
            raise _EmptyDocumentError(
                "%s appears blank (every page renders white), so it "
                "classifies as black-and-white and may only convert "
                "to %s (Acrobat profile rule) - converting it to %s "
                "would produce blank pages."
                % (os.path.basename(str(input_pdf)),
                   ", ".join(valid_presets_for(doc_type)), preset_name))
        raise NoOutputError(
            "Cannot convert a %s document to %s: %s documents may only "
            "convert to %s (Acrobat profile rule)."
            % (doc_type, preset_name, doc_type,
               ", ".join(valid_presets_for(doc_type))))

    srgb_prof = ImageCms.createProfile("sRGB")
    gray_bytes = user_icc_bytes if (target in ("gray", "pdfa")
                                    and user_icc_bytes) \
        else gray_gamma22_profile_bytes()
    gray_prof = ImageCms.getOpenProfile(io.BytesIO(gray_bytes))
    srgb_bytes = user_icc_bytes if (target == "srgb" and user_icc_bytes) \
        else srgb_profile_bytes()

    reader = PdfReader(input_pdf)
    writer = PdfWriter()
    doc = _open_pdfium(input_pdf)
    warnings = []
    page_infos = []
    icc_refs = {}
    try:
        for i, page in enumerate(reader.pages):
            raw_dpi = detect_page_raw_dpi(reader, page)
            has_text = bool((page.extract_text() or "").strip())
            fallback = raw_dpi is None
            dpi = FALLBACK_DPI if fallback else raw_dpi
            floored = False
            if has_text and dpi < TEXT_DPI_FLOOR:
                dpi = TEXT_DPI_FLOOR
                floored = True
            elif not fallback and dpi < RAW_DPI_FLOOR:
                # Phase B raw-DPI floor (documented): a tiny raw DPI
                # (image displayed huge) rendered a few pixels wide.
                warnings.append(
                    "page %d raw DPI is only %d: rendered at the %d "
                    "dpi floor instead" % (i + 1, dpi, RAW_DPI_FLOOR))
                dpi = RAW_DPI_FLOOR
                floored = True
            if fallback:
                warnings.append(
                    "page %d has no embedded raster (vector/text): "
                    "rendered at the %d dpi fallback" % (i + 1, FALLBACK_DPI))
            page_infos.append({"raw_dpi": raw_dpi, "render_dpi": dpi,
                               "fallback": fallback, "floored": floored,
                               "has_text": has_text})
            img = _render_page_rgb(doc, i, dpi)
            if min(band[0] for band in img.getextrema()) >= 250:
                warnings.append(
                    "page %d appears blank (renders white)" % (i + 1))
            mb = page.mediabox
            w_pt, h_pt = float(mb.width), float(mb.height)
            rot = int(page.get("/Rotate", 0) or 0) % 360
            if rot in (90, 270):
                w_pt, h_pt = h_pt, w_pt

            if target in ("gray", "pdfa"):
                g = ImageCms.profileToProfile(
                    img, srgb_prof, gray_prof, outputMode="L",
                    renderingIntent=rendering_intent)
                data, px = _jpeg_bytes(g), g.size
                if "gray" not in icc_refs:
                    icc_refs["gray"] = _icc_stream_ref(
                        writer, gray_bytes, 1, "/DeviceGray")
                entries = {
                    NameObject("/ColorSpace"): ArrayObject(
                        [NameObject("/ICCBased"), icc_refs["gray"]]),
                    NameObject("/BitsPerComponent"): NumberObject(8),
                    NameObject("/Filter"): NameObject("/DCTDecode")}
            elif target == "bw":
                g = ImageCms.profileToProfile(
                    img, srgb_prof, gray_prof, outputMode="L",
                    renderingIntent=rendering_intent)
                _hist = g.histogram()
                _light = sum(_hist[128:250]) / float(max(1, sum(_hist)))
                if _light > 0.001:
                    warnings.append(
                        "page %d: %.1f%% of pixels are light gray "
                        "(>= 128) and will become white at the fixed "
                        "B/W threshold of 128" % (i + 1, _light * 100.0))
                data, bw = _ccitt_bytes(g)
                px = bw.size
                entries = {
                    NameObject("/ColorSpace"): NameObject("/DeviceGray"),
                    NameObject("/BitsPerComponent"): NumberObject(1),
                    NameObject("/Filter"): NameObject("/CCITTFaxDecode"),
                    NameObject("/DecodeParms"): DictionaryObject({
                        NameObject("/K"): NumberObject(-1),
                        NameObject("/Columns"): NumberObject(bw.width),
                        NameObject("/Rows"): NumberObject(bw.height),
                        NameObject("/BlackIs1"): BooleanObject(True)})}
            elif target == "srgb":
                if user_icc_bytes:
                    out = ImageCms.profileToProfile(
                        img, srgb_prof,
                        ImageCms.getOpenProfile(io.BytesIO(user_icc_bytes)),
                        outputMode="RGB", renderingIntent=rendering_intent)
                else:
                    out = img
                data, px = _jpeg_bytes(out), out.size
                if "srgb" not in icc_refs:
                    icc_refs["srgb"] = _icc_stream_ref(
                        writer, srgb_bytes, 3, "/DeviceRGB")
                entries = {
                    NameObject("/ColorSpace"): ArrayObject(
                        [NameObject("/ICCBased"), icc_refs["srgb"]]),
                    NameObject("/BitsPerComponent"): NumberObject(8),
                    NameObject("/Filter"): NameObject("/DCTDecode")}
            else:  # cmyk, user profile guaranteed above
                out = ImageCms.profileToProfile(
                    img, srgb_prof,
                    ImageCms.getOpenProfile(io.BytesIO(user_icc_bytes)),
                    outputMode="CMYK", renderingIntent=rendering_intent)
                data, px = _jpeg_bytes(out), out.size
                if "cmyk" not in icc_refs:
                    icc_refs["cmyk"] = _icc_stream_ref(
                        writer, user_icc_bytes, 4, "/DeviceCMYK")
                entries = {
                    NameObject("/ColorSpace"): ArrayObject(
                        [NameObject("/ICCBased"), icc_refs["cmyk"]]),
                    NameObject("/BitsPerComponent"): NumberObject(8),
                    NameObject("/Filter"): NameObject("/DCTDecode"),
                    # Adobe CMYK JPEG stores inverted samples
                    NameObject("/Decode"): ArrayObject(
                        [NumberObject(v)
                         for v in (1, 0, 1, 0, 1, 0, 1, 0)])}
            entries.update({
                NameObject("/Type"): NameObject("/XObject"),
                NameObject("/Subtype"): NameObject("/Image"),
                NameObject("/Width"): NumberObject(px[0]),
                NameObject("/Height"): NumberObject(px[1])})
            img_ref = _pdf_stream(writer, data, entries)
            new_page = writer.add_blank_page(w_pt, h_pt)
            xo = DictionaryObject()
            xo[NameObject("/Im0")] = img_ref
            res = DictionaryObject()
            res[NameObject("/XObject")] = xo
            new_page[NameObject("/Resources")] = res
            content = ("q %.4f 0 0 %.4f 0 0 cm /Im0 Do Q"
                       % (w_pt, h_pt)).encode("ascii")
            cstream = StreamObject()
            cstream.set_data(content)
            new_page[NameObject("/Contents")] = writer._add_object(cstream)
    finally:
        doc.close()
    if target == "pdfa":
        title = os.path.splitext(os.path.basename(input_pdf))[0]
        _add_pdfa_style(writer, title)
    expected_pages = len(page_infos)
    if expected_pages == 0 or len(writer.pages) != expected_pages:
        raise _EmptyDocumentError(
            "Conversion of %s produced %d page(s) from %d input "
            "page(s) - nothing was written."
            % (os.path.basename(str(input_pdf)), len(writer.pages),
               expected_pages))
    try:
        reader.close()
    except Exception:
        pass
    # Temp-verify-rename in all modes: a failed/partial write leaves
    # the previous output untouched; page count is verified, never
    # file size (an empty writer is 311 bytes).
    def _write(tmp_path):
        with open(tmp_path, "wb") as f:
            writer.write(f)
    write_pdf_atomically(output_pdf, _write,
                         expected_pages=expected_pages)
    return {"preset": preset_name, "target": target,
            "doc_type": doc_type, "page_types": page_types,
            "pages": page_infos, "warnings": warnings}


def safe_output_name(input_pdf, output_dir, suffix, overwrite):
    base = os.path.splitext(os.path.basename(input_pdf))[0]
    if not suffix:
        suffix = "_converted"
    out = os.path.join(output_dir, base + suffix + ".pdf")
    if overwrite or not os.path.exists(out):
        return out
    n = 2
    while True:
        candidate = os.path.join(output_dir, "%s%s_%d.pdf" % (base, suffix, n))
        if not os.path.exists(candidate):
            return candidate
        n += 1


def temp_output_for_inplace(input_pdf):
    folder = os.path.dirname(os.path.abspath(input_pdf)) or os.getcwd()
    fd, path = tempfile.mkstemp(prefix=".__pdf_color_tmp_", suffix=".pdf", dir=folder)
    os.close(fd)
    try:
        os.remove(path)
    except Exception:
        pass
    return path

# -----------------------------
# GUI
# -----------------------------

class App(tk.Tk):
    def __init__(self):
        tk.Tk.__init__(self)
        self.title("%s %s" % (APP_NAME, APP_VERSION))
        self.geometry("1060x760")
        self.minsize(640, 420)

        self.files = []
        self.doc_types = {}   # path -> detected colour type (Acrobat rule)
        self.worker = None
        self.stop_requested = False
        self.log_queue = queue.Queue()
        self.settings = self.load_settings()
        self.theme = DARK_THEME if self.settings.get("dark_mode", True) else LIGHT_THEME
        self.tk_widgets = []
        self.comboboxes = []
        self.panels = []
        self.entries = []
        self.buttons = []
        self.comboboxes = []
        self.checkbuttons = []

        # Old settings keys (external-engine path, compatibility, quality,
        # override_icc, preserve_black, downsample) are ignored
        # gracefully - the raster engine has no use for them.
        self.var_dark = tk.BooleanVar(value=self.settings.get("dark_mode", True))
        self.var_outdir = tk.StringVar(value=self.settings.get("output_dir", os.path.expanduser("~")))
        self.var_suffix = tk.StringVar(value=self.settings.get("suffix", "_GreyGamma22"))
        # Phase B: a legacy preset name maps to its current name, but
        # an unknown hand-edited preset is kept verbatim so validate()
        # can reject it by name instead of silently using Grey.
        _saved_preset = self.settings.get("preset", "Grey Gamma 2.2")
        self.var_preset = tk.StringVar(value=LEGACY_PRESET_NAMES.get(
            _saved_preset, _saved_preset))
        self.var_recursive = tk.BooleanVar(value=self.settings.get("recursive", True))
        self.var_overwrite = tk.BooleanVar(value=self.settings.get("overwrite", False))
        self.var_inplace = tk.BooleanVar(value=self.settings.get("inplace", False))
        self.var_output_icc = tk.StringVar(value=self.settings.get("output_icc", ""))
        self.var_intent_label = tk.StringVar(value=self.settings.get("intent_label", "Default"))

        self.style = ttk.Style(self)
        self.create_widgets()
        self.apply_theme()
        self.update_output_controls_state()
        self.after(100, self.poll_log_queue)
        self.after(400, self.activate_drag_drop)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    def load_settings(self):
        try:
            with open(SETTINGS_FILE, "r") as f:
                return json.load(f)
        except Exception:
            return {}

    def save_settings(self):
        try:
            return self._save_settings_inner()
        except Exception:
            return False

    def _save_settings_inner(self):
        data = {
            "dark_mode": self.var_dark.get(),
            "output_dir": self.var_outdir.get(),
            "suffix": self.var_suffix.get(),
            "preset": self.var_preset.get(),
            "recursive": self.var_recursive.get(),
            "overwrite": self.var_overwrite.get(),
            "inplace": self.var_inplace.get(),
            "output_icc": self.var_output_icc.get(),
            "intent_label": self.var_intent_label.get(),
        }
        try:
            with open(SETTINGS_FILE, "w") as f:
                json.dump(data, f, indent=2)
            return True
        except Exception:
            return False

    def detect_font(self):
        try:
            families = set(tkfont.families(self))
            for f in ["Segoe UI", "Arial", "Helvetica", "TkDefaultFont"]:
                if f in families or f == "TkDefaultFont":
                    return f
        except Exception:
            pass
        return "TkDefaultFont"

    def apply_theme(self):
        self.theme = DARK_THEME if self.var_dark.get() else LIGHT_THEME
        t = self.theme
        self.configure(bg=t["bg"])
        try:
            self.style.theme_use("clam")
        except Exception:
            pass
        default_font = (self.detect_font(), 10)
        # Remove colors cached by the previously active theme. Without this,
        # combobox popup / setting-box options can retain dark-mode colors
        # after switching to light mode.
        try:
            self.option_clear()
        except Exception:
            pass
        self.option_add("*Font", default_font, 80)
        self.option_add("*TCombobox*Listbox.background", t["entry_bg"], 80)
        self.option_add("*TCombobox*Listbox.foreground", t["entry_fg"], 80)
        self.option_add("*TCombobox*Listbox.selectBackground", t["selection_bg"], 80)
        self.option_add("*TCombobox*Listbox.selectForeground", t["selection_fg"], 80)
        self.option_add("*_TCombobox_Listbox.background", t["entry_bg"], 80)
        self.option_add("*_TCombobox_Listbox.foreground", t["entry_fg"], 80)
        self.option_add("*_TCombobox_Listbox.selectBackground", t["selection_bg"], 80)
        self.option_add("*_TCombobox_Listbox.selectForeground", t["selection_fg"], 80)

        self.style.configure(".", background=t["bg"], foreground=t["text"], fieldbackground=t["entry_bg"])
        self.style.configure("TFrame", background=t["bg"])
        self.style.configure("Panel.TFrame", background=t["panel"])
        self.style.configure("TLabelframe", background=t["panel"], foreground=t["text"], bordercolor=t["border"], relief="solid")
        self.style.configure("TLabelframe.Label", background=t["panel"], foreground=t["accent"], font=(self.detect_font(), 10, "bold"))
        self.style.configure("TLabel", background=t["panel"], foreground=t["text"])
        self.style.configure("Muted.TLabel", background=t["panel"], foreground=t["muted"])
        self.style.configure("TButton", background=t["button_bg"], foreground=t["button_fg"], bordercolor=t["border"], focusthickness=1, padding=(8, 4))
        self.style.map("TButton", background=[("active", t["accent"]), ("disabled", t["disabled_bg"])], foreground=[("active", t["accent_text"]), ("disabled", t["disabled_fg"])])
        self.style.configure("Accent.TButton", background=t["action_bg"], foreground=t["action_text"], padding=(10, 5))
        self.style.map("Accent.TButton", background=[("pressed", t["action_pressed"]), ("active", t["action_hover"]), ("disabled", t["disabled_bg"])], foreground=[("pressed", t["action_text"]), ("active", t["action_text"]), ("disabled", t["disabled_fg"])])
        self.style.configure("TCheckbutton", background=t["panel"], foreground=t["text"])
        self.style.map("TCheckbutton", background=[("active", t["panel"]), ("disabled", t["panel"])], foreground=[("disabled", t["disabled_fg"])])
        self.style.configure("TEntry", fieldbackground=t["entry_bg"], foreground=t["entry_fg"], insertcolor=t["entry_fg"], bordercolor=t["border"], selectbackground=t["selection_bg"], selectforeground=t["selection_fg"], inactiveselectbackground=t["inactive_selection_bg"])
        self.style.map("TEntry", fieldbackground=[("disabled", t["disabled_bg"]), ("focus", t["entry_focus_bg"]), ("!focus", t["entry_bg"])], foreground=[("disabled", t["disabled_fg"]), ("focus", t["entry_fg"]), ("!focus", t["entry_fg"])])
        self.style.map("TEntry", selectbackground=[("focus", t["selection_bg"]), ("!focus", t["inactive_selection_bg"])], selectforeground=[("focus", t["selection_fg"]), ("!focus", t["inactive_selection_fg"])])
        # Dedicated style for every drop-down. Readonly is intentionally placed
        # before focus so a closed drop-down always uses the active theme's
        # normal field color instead of retaining the other theme's focus color.
        self.style.configure("App.TCombobox", fieldbackground=t["entry_bg"], foreground=t["entry_fg"], background=t["button_bg"], arrowcolor=t["text"], bordercolor=t["border"], selectbackground=t["selection_bg"], selectforeground=t["selection_fg"])
        self.style.map("App.TCombobox", fieldbackground=[("disabled", t["disabled_bg"]), ("readonly", t["entry_bg"]), ("focus", t["entry_bg"]), ("!focus", t["entry_bg"])], foreground=[("disabled", t["disabled_fg"]), ("readonly", t["entry_fg"]), ("focus", t["entry_fg"]), ("!focus", t["entry_fg"])], background=[("disabled", t["disabled_bg"]), ("readonly", t["button_bg"]), ("active", t["button_bg"]), ("!disabled", t["button_bg"])], arrowcolor=[("disabled", t["disabled_fg"]), ("!disabled", t["text"])])
        self.style.map("App.TCombobox", selectbackground=[("focus", t["selection_bg"]), ("!focus", t["inactive_selection_bg"])], selectforeground=[("focus", t["selection_fg"]), ("!focus", t["inactive_selection_fg"])])
        self.style.configure("Horizontal.TProgressbar", background=t["accent"], troughcolor=t["panel_alt"], bordercolor=t["border"], lightcolor=t["accent"], darkcolor=t["accent"])

        for w in self.tk_widgets:
            try:
                w.configure(bg=t["bg"], fg=t["text"], insertbackground=t["entry_fg"], selectbackground=t["selection_bg"], selectforeground=t["selection_fg"], inactiveselectbackground=t["inactive_selection_bg"])
            except Exception:
                try:
                    w.configure(bg=t["bg"])
                except Exception:
                    pass
        for p in self.panels:
            try:
                p.configure(style="Panel.TFrame")
            except Exception:
                try:
                    p.configure(bg=t["panel"])
                except Exception:
                    pass
        try:
            self.scroll_page.configure(bg=t["bg"])
            self.scroll_page.canvas.configure(bg=t["bg"])
            self.scroll_page.inner.configure(bg=t["bg"])
        except Exception:
            pass
        try:
            self.listbox.configure(bg=t["entry_bg"], fg=t["entry_fg"], selectbackground=t["selection_bg"], selectforeground=t["selection_fg"], highlightbackground=t["border"], highlightcolor=t["accent"])
            self.log.configure(bg=t["entry_bg"], fg=t["entry_fg"], insertbackground=t["entry_fg"], selectbackground=t["selection_bg"], selectforeground=t["selection_fg"], inactiveselectbackground=t["inactive_selection_bg"], highlightbackground=t["border"])
        except Exception:
            pass
        for combo in getattr(self, "comboboxes", []):
            try:
                combo.configure(style="App.TCombobox")
                self._theme_combobox_popup(combo)
            except Exception:
                pass
        self.after_idle(self._theme_all_combobox_popups)
        self.save_settings()

    def _theme_combobox_popup(self, combo):
        """Apply the active theme directly to ttk's native pop-down Listbox."""
        t = self.theme
        try:
            popdown = self.tk.call("ttk::combobox::PopdownWindow", str(combo))
            listbox = popdown + ".f.l"
            self.tk.call(listbox, "configure",
                         "-background", t["entry_bg"],
                         "-foreground", t["entry_fg"],
                         "-selectbackground", t["selection_bg"],
                         "-selectforeground", t["selection_fg"])
        except Exception:
            pass

    def _theme_all_combobox_popups(self):
        for combo in getattr(self, "comboboxes", []):
            self._theme_combobox_popup(combo)

    def _register_combobox(self, combo):
        combo.configure(style="App.TCombobox",
                        postcommand=lambda c=combo: self.after_idle(lambda: self._theme_combobox_popup(c)))
        combo.bind("<Button-1>", lambda _event, c=combo: self.after_idle(lambda: self._theme_combobox_popup(c)), add="+")
        self.comboboxes.append(combo)
        return combo

    def themed_labelframe(self, parent, text):
        frame = ttk.LabelFrame(parent, text=text, padding=8)
        self.panels.append(frame)
        return frame

    def create_widgets(self):
        self.scroll_page = ScrollableFrame(self, self)
        self.scroll_page.pack(fill=tk.BOTH, expand=True)
        outer = self.scroll_page.inner
        outer.columnconfigure(0, weight=1)

        header = ttk.Frame(outer, padding=(12, 10, 12, 4), style="Panel.TFrame")
        header.grid(row=0, column=0, sticky="ew", padx=10, pady=(10, 6))
        header.columnconfigure(0, weight=1)
        self.panels.append(header)
        title = ttk.Label(header, text="Batch PDF Convert Colors", font=(self.detect_font(), 16, "bold"))
        title.grid(row=0, column=0, sticky="w")
        self.chk_dark = ttk.Checkbutton(header, text="Dark mode", variable=self.var_dark, command=self.apply_theme)
        self.chk_dark.grid(row=0, column=1, sticky="e", padx=8)
        subtitle = ttk.Label(header, text="Acrobat-like batch colour conversion - raster engine (PDFium + ICC profiles)", style="Muted.TLabel")
        subtitle.grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))
        note = ttk.Label(header, text="Note: output is image-based (rendered at the PDF's raw DPI) - live text and form fields are not preserved.", style="Muted.TLabel")
        note.grid(row=2, column=0, columnspan=2, sticky="w", pady=(2, 0))

        files_frame = self.themed_labelframe(outer, "1) Input PDFs  —  drag & drop PDF files here")
        files_frame.grid(row=1, column=0, sticky="nsew", padx=10, pady=6)
        files_frame.columnconfigure(0, weight=1)
        files_frame.rowconfigure(0, weight=1)
        list_wrap = ttk.Frame(files_frame, style="Panel.TFrame")
        list_wrap.grid(row=0, column=0, sticky="nsew", padx=6, pady=6)
        list_wrap.columnconfigure(0, weight=1)
        list_wrap.rowconfigure(0, weight=1)
        self.listbox = tk.Listbox(list_wrap, selectmode=tk.EXTENDED, height=8, width=110)
        self.listbox.grid(row=0, column=0, sticky="nsew")
        list_v = ttk.Scrollbar(list_wrap, orient=tk.VERTICAL, command=self.listbox.yview)
        list_h = ttk.Scrollbar(list_wrap, orient=tk.HORIZONTAL, command=self.listbox.xview)
        list_v.grid(row=0, column=1, sticky="ns")
        list_h.grid(row=1, column=0, sticky="ew")
        self.listbox.configure(yscrollcommand=list_v.set, xscrollcommand=list_h.set)
        self.tk_widgets.append(self.listbox)
        btns = ttk.Frame(files_frame, style="Panel.TFrame")
        btns.grid(row=0, column=1, sticky="ns", padx=6, pady=6)
        ttk.Button(btns, text="Add PDFs...", command=self.add_files).pack(fill=tk.X, pady=2)
        ttk.Button(btns, text="Add Folder...", command=self.add_folder).pack(fill=tk.X, pady=2)
        ttk.Checkbutton(btns, text="Recursive", variable=self.var_recursive).pack(anchor=tk.W, pady=4)
        ttk.Button(btns, text="Remove Selected", command=self.remove_selected).pack(fill=tk.X, pady=2)
        ttk.Button(btns, text="Clear", command=self.clear_files).pack(fill=tk.X, pady=2)

        options = self.themed_labelframe(outer, "2) Conversion options")
        options.grid(row=2, column=0, sticky="ew", padx=10, pady=6)
        for i in range(6):
            options.columnconfigure(i, weight=1)
        ttk.Label(options, text="Conversion profile:").grid(row=0, column=0, sticky="w", padx=6, pady=4)
        self.combo_preset = ttk.Combobox(options, textvariable=self.var_preset, state="readonly", values=list(PRESETS.keys()), width=34)
        self._register_combobox(self.combo_preset)
        self.combo_preset.grid(row=0, column=1, columnspan=2, sticky="ew", padx=6, pady=4)
        self.combo_preset.bind("<<ComboboxSelected>>", self.on_preset_changed)
        ttk.Label(options, text="Rendering intent:").grid(row=0, column=3, sticky="w", padx=6, pady=4)
        self.combo_intent = ttk.Combobox(options, textvariable=self.var_intent_label, state="readonly", values=[x[0] for x in RENDERING_INTENTS], width=20)
        self._register_combobox(self.combo_intent)
        self.combo_intent.grid(row=0, column=4, sticky="ew", padx=6, pady=4)
        ttk.Label(options, text="Output ICC profile:").grid(row=1, column=0, sticky="w", padx=6, pady=4)
        self.entry_icc = ttk.Entry(options, textvariable=self.var_output_icc)
        self.entry_icc.grid(row=1, column=1, columnspan=4, sticky="ew", padx=6, pady=4)
        ttk.Button(options, text="Browse ICC...", command=self.browse_icc).grid(row=1, column=5, sticky="ew", padx=6, pady=4)
        icc_hint = ttk.Label(options, text="Required for CMYK (your press profile - none is bundled). Optional for Gray/sRGB; blank uses the built-in synthesized profile.", style="Muted.TLabel")
        icc_hint.grid(row=2, column=0, columnspan=6, sticky="w", padx=6, pady=2)
        rule_hint = ttk.Label(options, text="Profile rule (Acrobat-style, whole document): colour PDFs may convert to any profile; grayscale only to Gray/B/W; black-and-white only to B/W. The profile list updates to match the queued files.", style="Muted.TLabel")
        rule_hint.grid(row=3, column=0, columnspan=6, sticky="w", padx=6, pady=2)
        self.desc_label = ttk.Label(options, text="", style="Muted.TLabel")
        self.desc_label.grid(row=4, column=0, columnspan=6, sticky="w", padx=6, pady=4)
        self.update_description()

        output = self.themed_labelframe(outer, "3) Output options")
        output.grid(row=3, column=0, sticky="ew", padx=10, pady=6)
        for i in range(6):
            output.columnconfigure(i, weight=1)
        self.chk_inplace = ttk.Checkbutton(output, text="Inplace — replace original PDF files", variable=self.var_inplace, command=self.update_output_controls_state)
        self.chk_inplace.grid(row=0, column=0, columnspan=3, sticky="w", padx=6, pady=4)
        self.lbl_inplace = ttk.Label(output, text="When ticked, each PDF is converted to a temporary file and then replaces the original only after success.", style="Muted.TLabel")
        self.lbl_inplace.grid(row=0, column=3, columnspan=3, sticky="w", padx=6, pady=4)
        self.lbl_outdir = ttk.Label(output, text="Output folder:")
        self.lbl_outdir.grid(row=1, column=0, sticky="w", padx=6, pady=4)
        self.entry_outdir = ttk.Entry(output, textvariable=self.var_outdir)
        self.entry_outdir.grid(row=1, column=1, columnspan=3, sticky="ew", padx=6, pady=4)
        self.btn_outdir = ttk.Button(output, text="Browse...", command=self.browse_outdir)
        self.btn_outdir.grid(row=1, column=4, sticky="ew", padx=6, pady=4)
        self.lbl_suffix = ttk.Label(output, text="Filename suffix:")
        self.lbl_suffix.grid(row=2, column=0, sticky="w", padx=6, pady=4)
        self.entry_suffix = ttk.Entry(output, textvariable=self.var_suffix)
        self.entry_suffix.grid(row=2, column=1, sticky="ew", padx=6, pady=4)
        self.chk_overwrite = ttk.Checkbutton(output, text="Overwrite if output exists", variable=self.var_overwrite)
        self.chk_overwrite.grid(row=2, column=2, sticky="w", padx=6, pady=4)

        run_frame = ttk.Frame(outer, padding=(10, 6), style="Panel.TFrame")
        run_frame.grid(row=4, column=0, sticky="ew", padx=10, pady=6)
        self.panels.append(run_frame)
        run_frame.columnconfigure(0, weight=1)
        self.progress = ttk.Progressbar(run_frame, mode="determinate")
        self.progress.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.btn_start = ttk.Button(run_frame, text="Start batch conversion", style="Accent.TButton", command=self.start_conversion)
        self.btn_start.grid(row=0, column=1, padx=4)
        self.btn_stop = ttk.Button(run_frame, text="Stop", command=self.request_stop, state=tk.DISABLED)
        self.btn_stop.grid(row=0, column=2, padx=4)

        log_frame = self.themed_labelframe(outer, "Log")
        log_frame.grid(row=5, column=0, sticky="nsew", padx=10, pady=(6, 10))
        log_frame.columnconfigure(0, weight=1)
        log_frame.rowconfigure(0, weight=1)
        self.log = tk.Text(log_frame, height=11, wrap=tk.WORD, width=120)
        self.log.grid(row=0, column=0, sticky="nsew", padx=6, pady=6)
        log_sb = ttk.Scrollbar(log_frame, orient=tk.VERTICAL, command=self.log.yview)
        log_sb.grid(row=0, column=1, sticky="ns")
        self.log.configure(yscrollcommand=log_sb.set)
        self.tk_widgets.append(self.log)

        self.log_msg("Ready. Default profile: Grey Gamma 2.2. Output is image-based - live text is not preserved. Use Inplace only if you are comfortable replacing originals.")

    def _refresh_preset_choices(self):
        """Offer only presets valid for every queued document
        (Acrobat profile rule); switch + log if the current preset
        became invalid."""
        # Phase B: unknown (undetected) types never default to
        # colour; they simply do not restrict the list yet, and
        # validate() re-detects/rejects them before any write.
        types = [self.doc_types[p] for p in self.files
                 if self.doc_types.get(p) is not None]
        allowed = valid_presets_for_types(types)
        try:
            self.combo_preset.configure(values=allowed)
        except Exception:
            pass
        if allowed and self.var_preset.get() not in allowed:
            self.log_msg("Profile '%s' is not valid for the queued "
                         "document(s); switched to '%s'."
                         % (self.var_preset.get(), allowed[0]))
            self.var_preset.set(allowed[0])
            self.on_preset_changed()

    def set_widget_state(self, widget, enabled):
        try:
            widget.configure(state=(tk.NORMAL if enabled else tk.DISABLED))
        except Exception:
            pass

    def update_output_controls_state(self):
        enabled = not self.var_inplace.get()
        for widget in [self.entry_outdir, self.btn_outdir, self.entry_suffix, self.chk_overwrite]:
            self.set_widget_state(widget, enabled)
        if self.var_inplace.get():
            self.var_overwrite.set(False)
        self.save_settings()

    def log_msg(self, msg):
        stamp = time.strftime("%H:%M:%S")
        self.log.insert(tk.END, "[%s] %s\n" % (stamp, msg))
        self.log.see(tk.END)

    def queue_log(self, msg):
        self.log_queue.put(msg)

    def poll_log_queue(self):
        try:
            while True:
                self.log_msg(self.log_queue.get_nowait())
        except queue.Empty:
            pass
        self.after(100, self.poll_log_queue)


    def activate_drag_drop(self, _event=None):
        if getattr(self, "_drop_active", False):
            return
        self._drop_active = hook_native_drag_drop(self, self.on_dropped_files)
        if self._drop_active:
            self.log_msg("Drag-and-drop active: drop PDF files anywhere in this window.")
        else:
            self.log_msg("Drag-and-drop unavailable; use 'Add PDFs...' or 'Add Folder...'.")

    def on_dropped_files(self, pdfs, skipped, point):
        self.add_paths(pdfs)
        if skipped:
            self.log_msg("%d non-PDF dropped item(s) ignored." % skipped)

    def add_files(self):
        files = filedialog.askopenfilenames(title="Select PDF files", filetypes=[("PDF files", "*.pdf"), ("All files", "*")])
        self.add_paths(files)

    def add_folder(self):
        folder = filedialog.askdirectory(title="Select folder containing PDFs")
        if not folder:
            return
        paths = []
        if self.var_recursive.get():
            for root, dirs, names in os.walk(folder):
                for name in names:
                    if name.lower().endswith(".pdf"):
                        paths.append(os.path.join(root, name))
        else:
            for name in os.listdir(folder):
                p = os.path.join(folder, name)
                if os.path.isfile(p) and name.lower().endswith(".pdf"):
                    paths.append(p)
        self.add_paths(paths)

    def add_paths(self, paths):
        added = 0
        current = set(self.files)
        for p in paths:
            p = os.path.abspath(p)
            if p.lower().endswith(".pdf") and os.path.isfile(p) and p not in current:
                self.files.append(p)
                self.listbox.insert(tk.END, p)
                current.add(p)
                added += 1
                try:
                    doc_type, _ = detect_document_colour_type(p)
                except Exception as exc:
                    # Phase B: detection failure is reported, never
                    # silently defaulted to "colour".
                    self.doc_types[p] = None
                    self.log_msg(
                        "ERROR detecting document type of %s: %s. It "
                        "is NOT assumed to be colour; it will be "
                        "re-checked at Start and skipped/failed if "
                        "still unreadable or empty."
                        % (os.path.basename(p), exc))
                else:
                    self.doc_types[p] = doc_type
                    self.log_msg("Detected %s document: %s"
                                 % (doc_type, os.path.basename(p)))
        self.log_msg("Added %d PDF(s). Total: %d." % (added, len(self.files)))
        self._refresh_preset_choices()

    def remove_selected(self):
        selected = list(self.listbox.curselection())
        selected.reverse()
        for idx in selected:
            self.doc_types.pop(self.files[idx], None)
            del self.files[idx]
            self.listbox.delete(idx)
        self.log_msg("Removed %d PDF(s)." % len(selected))
        self._refresh_preset_choices()

    def clear_files(self):
        self.files = []
        self.doc_types = {}
        self.listbox.delete(0, tk.END)
        self.log_msg("Cleared input list.")
        self._refresh_preset_choices()

    def browse_outdir(self):
        d = filedialog.askdirectory(title="Select output folder")
        if d:
            self.var_outdir.set(d)

    def browse_icc(self):
        p = filedialog.askopenfilename(title="Select output ICC profile", filetypes=[("ICC/ICM profiles", "*.icc *.icm"), ("All files", "*")])
        if p:
            self.var_output_icc.set(p)

    def on_preset_changed(self, event=None):
        name = normalize_preset_name(self.var_preset.get())
        if not self.var_inplace.get():
            suffix = PRESETS.get(name, {}).get("suffix")
            if suffix:
                self.var_suffix.set(suffix)
        self.update_description()

    def update_description(self):
        p = PRESETS.get(self.var_preset.get(), {})
        self.desc_label.configure(text=p.get("description", ""))

    def get_rendering_intent_value(self):
        label = self.var_intent_label.get()
        for k, v in RENDERING_INTENTS:
            if k == label:
                return v
        raise NoOutputError(
            "Unknown rendering intent %r - choose one of: %s."
            % (label, ", ".join(k for k, _v in RENDERING_INTENTS)))

    def _preflight(self):
        """Whole-run rejection before makedirs/settings/temp/confirm.

        Uses the add-time detected document types (already rendered
        once at add) for the Acrobat rule, so Start does not render
        pages just to reject; only unknown types are re-detected.
        """
        if not self.files:
            raise NoOutputError("Please add at least one PDF file.")
        preset, target, _icc_bytes = _validate_preset_and_icc(
            self.var_preset.get(), self.var_output_icc.get().strip(),
            self.get_rendering_intent_value())
        inplace = bool(self.var_inplace.get())
        outdir = self.var_outdir.get().strip()
        suffix = self.var_suffix.get()
        overwrite = bool(self.var_overwrite.get())
        if not inplace:
            if not outdir:
                raise NoOutputError(
                    "Please select an output folder, or tick Inplace.")
            if os.path.exists(outdir) and not os.path.isdir(outdir):
                raise NoOutputError(
                    "Output folder %r exists but is not a folder."
                    % outdir)
            suffix = _check_suffix(suffix)
        planned = _planned_outputs(self.files, outdir, suffix,
                                   overwrite, inplace)
        warnings = []
        if target == "bw":
            warnings.append(
                "Black & White uses a fixed threshold of 128: light-"
                "gray content lighter than that will become white "
                "(per-page percentages are logged during conversion).")
        invalid, empty, unreadable = [], [], []
        for f in self.files:
            if not os.path.isfile(f):
                unreadable.append("%s (not found)" % os.path.basename(f))
                continue
            try:
                if _input_page_count(f) == 0:
                    empty.append(os.path.basename(f))
                    continue
            except Exception as exc:
                unreadable.append("%s (%s)" % (os.path.basename(f), exc))
                continue
            doc_type = self.doc_types.get(f)
            if doc_type is None:
                try:
                    doc_type, _ = detect_document_colour_type(f)
                    self.doc_types[f] = doc_type
                except _EmptyDocumentError:
                    empty.append(os.path.basename(f))
                    continue
                except Exception as exc:
                    unreadable.append(
                        "%s (%s)" % (os.path.basename(f), exc))
                    continue
            if target not in VALID_TARGETS[doc_type]:
                invalid.append(
                    "%s is a %s document (may only convert to %s)"
                    % (os.path.basename(f), doc_type,
                       ", ".join(valid_presets_for(doc_type))))
        if invalid:
            raise NoOutputError(
                "Profile %r cannot convert every queued document "
                "(Acrobat profile rule) - nothing was written:\n- %s"
                % (preset, "\n- ".join(invalid)))
        if len(empty) + len(unreadable) == len(self.files):
            raise NoOutputError(
                "Nothing would be written: every input is empty or "
                "unreadable - %s." % "; ".join(empty + unreadable))
        if empty:
            warnings.append("0-page/blank input(s) will be skipped: %s"
                            % ", ".join(empty))
        if unreadable:
            warnings.append("Unreadable input(s) will fail: %s"
                            % "; ".join(unreadable))
        return {"preset": preset, "target": target,
                "output_icc": self.var_output_icc.get().strip(),
                "intent": self.get_rendering_intent_value(),
                "inplace": inplace, "outdir": outdir, "suffix": suffix,
                "overwrite": overwrite, "planned": planned,
                "files": list(self.files), "warnings": warnings}

    def validate(self):
        try:
            plan = self._preflight()
        except NoOutputError as exc:
            messagebox.showerror("Nothing would be written", str(exc))
            return False
        except Exception as exc:
            messagebox.showerror("Cannot start", str(exc))
            return False
        self._run_plan = plan
        for warning in plan["warnings"]:
            self.log_msg("Warning: %s" % warning)
        if not plan["inplace"] and not os.path.isdir(plan["outdir"]):
            try:
                os.makedirs(plan["outdir"])
            except Exception as exc:
                messagebox.showerror(
                    "Output folder error",
                    "Could not create output folder:\n%s" % exc)
                return False
        if plan["inplace"]:
            return messagebox.askyesno(
                "Confirm inplace replacement",
                "Inplace mode replaces the original PDF files after each successful conversion.\n\n"
                "It is recommended that you keep a backup. Continue?"
            )
        return True

    def start_conversion(self):
        if self.worker and self.worker.is_alive():
            return
        if not self.validate():
            self.btn_start.configure(state=tk.NORMAL)
            self.btn_stop.configure(state=tk.DISABLED)
            return
        self.save_settings()
        self.stop_requested = False
        self.progress.configure(value=0, maximum=max(1, len(self.files)))
        self.btn_start.configure(state=tk.DISABLED)
        self.btn_stop.configure(state=tk.NORMAL)
        try:
            self.worker = threading.Thread(target=self.worker_run)
            self.worker.daemon = True
            self.worker.start()
        except Exception as exc:
            self.log_msg("FAILED to start worker: %s" % exc)
            self.btn_start.configure(state=tk.NORMAL)
            self.btn_stop.configure(state=tk.DISABLED)

    def request_stop(self):
        self.stop_requested = True
        self.log_msg("Stop requested. Current file will finish first.")

    def worker_run(self):
        plan = getattr(self, "_run_plan", None)
        total = len(self.files)
        ok = failed = skipped_empty = not_run = 0
        try:
            if plan is None:
                plan = self._preflight()
            self.queue_log(
                "Starting conversion of %d file(s). Mode: %s. "
                "Profile: %s. Output is image-based (live text not "
                "preserved)."
                % (total, "INPLACE" if plan["inplace"]
                   else "OUTPUT FOLDER", plan["preset"]))
            for idx, input_pdf in enumerate(plan["files"], start=1):
                if self.stop_requested:
                    not_run = total - (idx - 1)
                    self.queue_log("Stopped by user.")
                    break
                final_label = plan["planned"][idx - 1]
                self.queue_log("%d/%d: %s"
                               % (idx, total, os.path.basename(input_pdf)))
                try:
                    if not os.path.isfile(input_pdf):
                        failed += 1
                        self.queue_log("FAILED: input not found: %s"
                                       % input_pdf)
                        continue
                    input_pages = _input_page_count(input_pdf)
                    if input_pages == 0:
                        skipped_empty += 1
                        self.queue_log(
                            "SKIPPED (empty result): %s has 0 pages - "
                            "nothing written."
                            % os.path.basename(input_pdf))
                        continue
                    # Engine writes temp-verify-rename to final_label
                    # in all modes (inplace: final_label is the input,
                    # replaced only after the verified temp exists).
                    info = convert_pdf_colors(
                        input_pdf, final_label, plan["preset"],
                        output_icc=plan["output_icc"],
                        rendering_intent=plan["intent"])
                    for warning in info["warnings"]:
                        self.queue_log("Warning: %s" % warning)
                    verify_pdf_output(final_label,
                                      expected_pages=input_pages)
                    ok += 1
                    self.queue_log("OK (%s document) -> %s"
                                   % (info["doc_type"], final_label))
                except _EmptyDocumentError as exc:
                    skipped_empty += 1
                    self.queue_log("SKIPPED (empty result): %s" % exc)
                except Exception as exc:
                    failed += 1
                    self.queue_log("FAILED: %s" % exc)
                self.progress_after(idx)
        except Exception as exc:
            failed += 1
            not_run = max(0, total - ok - failed - skipped_empty)
            self.queue_log("FAILED: %s" % exc)
        self._last_counts = {"success": ok, "failed": failed,
                             "skipped_empty": skipped_empty,
                             "not_run": not_run, "total": total}
        self.queue_log(
            "Finished. Success: %d, Failed: %d, Skipped (empty "
            "result): %d, Not run: %d."
            % (ok, failed, skipped_empty, not_run))
        self.done_after()

    def progress_after(self, value):
        self.after(0, lambda: self.progress.configure(value=value))

    def done_after(self):
        counts = getattr(self, "_last_counts", None) or {}
        def _done():
            self.btn_start.configure(state=tk.NORMAL)
            self.btn_stop.configure(state=tk.DISABLED)
            self.save_settings()
            if counts.get("success", 0) == 0 and (
                    counts.get("failed", 0)
                    + counts.get("skipped_empty", 0)) > 0:
                messagebox.showerror(
                    "Nothing was written",
                    "Conversion produced no output.\n\n"
                    "Success: %d, Failed: %d, Skipped (empty result): "
                    "%d, Not run: %d.\nSee the log for the cause of "
                    "each failure."
                    % (counts.get("success", 0), counts.get("failed", 0),
                       counts.get("skipped_empty", 0),
                       counts.get("not_run", 0)))
        self.after(0, _done)

    def on_close(self):
        if self.worker and self.worker.is_alive():
            if not messagebox.askyesno("Conversion running", "A conversion is running. Quit anyway?"):
                return
            self.stop_requested = True
        self.save_settings()
        self.destroy()


def main():
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()

