# BatchPdfEnhanceScans.pyw
# Python 3.6+ / Windows, macOS, Linux
# GUI batch PDF scan enhancement: darken, contrast, denoise, sharpen, threshold.
# Uses PDFium for page rendering/rebuild, Pillow for image processing.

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
import glob
import shutil
import queue
import threading
import subprocess
import traceback
import tempfile

# -----------------------------
# Optional Python dependency check
# -----------------------------
REQUIRED_PIP_PACKAGES = [("PIL", "Pillow"), ("pypdf", "pypdf"), ("pypdfium2", "pypdfium2")]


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


def quote_for_log(args):
    out = []
    for a in args:
        if " " in a or "	" in a:
            out.append('"' + a.replace('"', '\"') + '"')
        else:
            out.append(a)
    return " ".join(out)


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
    from PIL import Image, ImageEnhance, ImageOps, ImageFilter
except Exception:
    raise RuntimeError("Pillow is required. Install with: pip install Pillow")


try:
    import tkinter as tk
    import tkinter.font as tkfont
    from tkinter import ttk, filedialog, messagebox
except Exception as exc:
    raise RuntimeError("tkinter is required. It is normally included with Python installers. %s" % exc)

APP_NAME = "Batch PDF Enhance Scans"
APP_VERSION = "ver 1.1"


def get_app_dir():
    try:
        if getattr(sys, "frozen", False):
            return os.path.dirname(os.path.abspath(sys.executable))
        return os.path.dirname(os.path.abspath(__file__))
    except Exception:
        return os.getcwd()


SETTINGS_FILE = os.path.join(get_app_dir(), "batch_pdf_enhance_scans_settings.json")

# =====================================================================
# Shared BatchPdfTool theme v1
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
    "bg": "#f3f4f6", "panel": "#ffffff", "panel_alt": "#f8fafc", "panel2": "#f8fafc",
    "text": "#000000", "muted": "#111827",
    "accent": "#003ea8", "accent_text": "#ffffff",
    "selection_bg": "#0057d9", "selection_fg": "#ffffff",
    "inactive_selection_bg": "#0047b3", "inactive_selection_fg": "#ffffff",
    "entry_focus_bg": "#dbeafe",
    "action_bg": "#003ea8", "action_hover": "#0057d9", "action_pressed": "#002f7a", "action_text": "#ffffff",
    "border": "#374151",
    "entry_bg": "#ffffff", "entry_fg": "#000000",
    "button_bg": "#e5e7eb", "button_fg": "#000000",
    "canvas": "#e5e7eb",
    "danger": "#b00020", "disabled_bg": "#e5e7eb", "disabled_fg": "#6b7280",
}
DARK_THEME = {
    "bg": "#000000", "panel": "#111827", "panel_alt": "#1f2937", "panel2": "#1f2937",
    "text": "#ffffff", "muted": "#f9fafb",
    "accent": "#93c5fd", "accent_text": "#000000",
    "selection_bg": "#1d4ed8", "selection_fg": "#ffffff",
    "inactive_selection_bg": "#1e3a8a", "inactive_selection_fg": "#ffffff",
    "entry_focus_bg": "#172554",
    "action_bg": "#1d4ed8", "action_hover": "#2563eb", "action_pressed": "#1e40af", "action_text": "#ffffff",
    "border": "#d1d5db",
    "entry_bg": "#111827", "entry_fg": "#ffffff",
    "button_bg": "#374151", "button_fg": "#ffffff",
    "canvas": "#030712",
    "danger": "#ffb4ab", "disabled_bg": "#1f2937", "disabled_fg": "#9ca3af",
}
LIGHT_THEME.update(SHARED_LIGHT)
DARK_THEME.update(SHARED_DARK)

# -----------------------------
# Native drag-and-drop for PDF files (Windows)
# -----------------------------

_DND_CALLBACK_REFS = []
def hook_native_drag_drop(tkwin, on_files):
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
        _DND_CALLBACK_REFS.append((proc_ref, old_proc))
        SetWL(hwnd, GWL_WNDPROC, ctypes.cast(proc_ref, ctypes.c_void_p))

        def _restore_wndproc(_event=None):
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
# Scrollable layout
# -----------------------------

class AutoScrollbar(tk.Scrollbar):
    def set(self, first, last):
        first_f = float(first); last_f = float(last)
        if first_f <= 0.0 and last_f >= 1.0:
            self.grid_remove()
        else:
            self.grid()
        tk.Scrollbar.set(self, first, last)


class ScrollableFrame(tk.Frame):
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
        self.vbar.set(*self.canvas.yview())
        self.hbar.set(*self.canvas.xview())

    def _on_canvas_configure(self, event=None):
        req_width = self.inner.winfo_reqwidth()
        canvas_width = self.canvas.winfo_width()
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


# --- Phase 2d migration: shared shell helper (see header) ---
from workbench.core.shell_helpers import is_executable
# --- Phase B output-verification guards (2026-12-18) ---
from workbench.core.output_guards import (
    NoOutputError, require_positive, reject_output_collisions,
    verify_pdf_output, write_pdf_atomically)





# -----------------------------
# Enhancement presets
# -----------------------------

ENHANCE_PRESETS = {
    "Custom": {
        "brightness": 1.0, "contrast": 1.0, "gamma": 1.0,
        "auto_contrast": False, "denoise": False, "denoise_strength": 2,
        "white_balance": False, "binarize": False, "threshold_value": 128,
        "sharpen_amount": 0, "hist_match": False,
        "description": "Adjust sliders manually for custom enhancement.",
    },
    "Darken Faded Text": {
        "brightness": 0.85, "contrast": 1.4, "gamma": 0.7,
        "auto_contrast": False, "denoise": True, "denoise_strength": 1,
        "white_balance": True, "binarize": False, "threshold_value": 128,
        "sharpen_amount": 200, "hist_match": False,
        "description": "Darkens light/faded text. Good for old photocopies and faded prints.",
    },
    "Lighten Dark Scan": {
        "brightness": 1.3, "contrast": 1.1, "gamma": 1.5,
        "auto_contrast": True, "denoise": True, "denoise_strength": 2,
        "white_balance": True, "binarize": False, "threshold_value": 128,
        "sharpen_amount": 100, "hist_match": False,
        "description": "Brightens dark/underexposed scans while preserving detail.",
    },
    "Clean Dirty Background": {
        "brightness": 1.1, "contrast": 1.5, "gamma": 1.2,
        "auto_contrast": True, "denoise": True, "denoise_strength": 3,
        "white_balance": True, "binarize": True, "threshold_value": 180,
        "sharpen_amount": 0, "hist_match": False,
        "description": "Removes dirty/dark backgrounds. Good for documents with stained paper.",
    },
    "High Contrast B&W": {
        "brightness": 1.0, "contrast": 1.0, "gamma": 1.0,
        "auto_contrast": True, "denoise": True, "denoise_strength": 2,
        "white_balance": True, "binarize": True, "threshold_value": 128,
        "sharpen_amount": 200, "hist_match": False,
        "description": "Pure black and white output. Best for text-only documents.",
    },
    "Subtle Enhancement": {
        "brightness": 0.95, "contrast": 1.15, "gamma": 1.1,
        "auto_contrast": False, "denoise": False, "denoise_strength": 1,
        "white_balance": False, "binarize": False, "threshold_value": 128,
        "sharpen_amount": 100, "hist_match": False,
        "description": "Light enhancement for slightly faded documents.",
    },
    "Normalize Across Pages": {
        "brightness": 1.0, "contrast": 1.0, "gamma": 1.0,
        "auto_contrast": True, "denoise": True, "denoise_strength": 2,
        "white_balance": True, "binarize": False, "threshold_value": 128,
        "sharpen_amount": 150, "hist_match": True,
        "description": "Normalizes color/brightness across all pages for a consistent look.",
    },
}

DENOISE_LABELS = {1: "Light (3x3)", 2: "Medium (5x5)", 3: "Strong (7x7)", 4: "Heavy (9x9)"}

# -----------------------------
# Image processing functions
# -----------------------------

def apply_white_balance(img):
    if img.mode != "RGB":
        img = img.convert("RGB")
    r, g, b = img.split()
    r_data = list(r.getdata()); g_data = list(g.getdata()); b_data = list(b.getdata())
    r_avg = sum(r_data) / max(len(r_data), 1)
    g_avg = sum(g_data) / max(len(g_data), 1)
    b_avg = sum(b_data) / max(len(b_data), 1)
    gray_avg = (r_avg + g_avg + b_avg) / 3.0
    r_scale = gray_avg / r_avg if r_avg > 1 else 1.0
    g_scale = gray_avg / g_avg if g_avg > 1 else 1.0
    b_scale = gray_avg / b_avg if b_avg > 1 else 1.0
    r_scale = min(r_scale, 3.0); g_scale = min(g_scale, 3.0); b_scale = min(b_scale, 3.0)
    r = r.point(lambda x: min(255, int(x * r_scale)))
    g = g.point(lambda x: min(255, int(x * g_scale)))
    b = b.point(lambda x: min(255, int(x * b_scale)))
    return Image.merge("RGB", (r, g, b))


def histogram_match_channel(src_ch, ref_ch):
    s_hist = src_ch.histogram()
    r_hist = ref_ch.histogram()
    s_cdf = [0] * 256; r_cdf = [0] * 256
    s_cdf[0] = s_hist[0]; r_cdf[0] = r_hist[0]
    for i in range(1, 256):
        s_cdf[i] = s_cdf[i - 1] + s_hist[i]
        r_cdf[i] = r_cdf[i - 1] + r_hist[i]
    s_total = float(s_cdf[255]); r_total = float(r_cdf[255])
    if s_total < 1 or r_total < 1:
        return src_ch
    lut = [0] * 256
    for i in range(256):
        s_val = s_cdf[i] / s_total
        lo, hi = 0, 255
        while lo < hi:
            mid = (lo + hi) // 2
            if r_cdf[mid] / r_total < s_val:
                lo = mid + 1
            else:
                hi = mid
        lut[i] = lo
    return src_ch.point(lut)


def histogram_match(source, reference):
    if source.mode != "RGB":
        source = source.convert("RGB")
    if reference.mode != "RGB":
        reference = reference.convert("RGB")
    s_channels = source.split()
    r_channels = reference.split()
    matched = []
    for s_ch, r_ch in zip(s_channels, r_channels):
        matched.append(histogram_match_channel(s_ch, r_ch))
    return Image.merge("RGB", matched)


def enhance_image(img, brightness, contrast, gamma, auto_contrast, do_denoise, denoise_strength,
                  do_white_balance, do_threshold, threshold_value, sharpen_amount):
    # Phase B: blanking parameters are rejected, never applied.  A
    # threshold <= 0 makes every page white, >= 256 makes it black;
    # brightness/contrast/gamma <= 0 likewise destroy the page.
    if do_threshold and not (1 <= threshold_value <= 255):
        raise NoOutputError(
            "Binarize threshold must be between 1 and 255 (got %r): "
            "0 or below would blank every page white and 256 or above "
            "would blacken it." % (threshold_value,))
    for _name, _val in (("Brightness", brightness), ("Contrast", contrast),
                        ("Gamma", gamma)):
        if not (_val and _val > 0):
            raise NoOutputError(
                "%s must be greater than zero (got %r): zero or below "
                "would blank/blacken every page." % (_name, _val))
    result = img.copy()
    if result.mode != "RGB":
        result = result.convert("RGB")
    if do_white_balance:
        result = apply_white_balance(result)
    if auto_contrast:
        result = ImageOps.autocontrast(result, cutoff=0.5)
    if brightness != 1.0:
        result = ImageEnhance.Brightness(result).enhance(brightness)
    if contrast != 1.0:
        result = ImageEnhance.Contrast(result).enhance(contrast)
    if gamma != 1.0:
        lut = [int(255 * (i / 255.0) ** (1.0 / gamma)) for i in range(256)]
        r_ch, g_ch, b_ch = result.split()
        r_ch = r_ch.point(lut); g_ch = g_ch.point(lut); b_ch = b_ch.point(lut)
        result = Image.merge("RGB", (r_ch, g_ch, b_ch))
    if do_threshold:
        result = result.convert("L")
        result = result.point(lambda x: 0 if x < threshold_value else 255)
        result = result.convert("RGB")
    else:
        if do_denoise and denoise_strength >= 1:
            kernel_size = denoise_strength * 2 + 1
            result = result.filter(ImageFilter.MedianFilter(size=kernel_size))
        if sharpen_amount > 0:
            radius = 2
            percent = int(sharpen_amount)
            threshold = 3
            result = result.filter(ImageFilter.UnsharpMask(radius=radius, percent=percent, threshold=threshold))
    return result

# -----------------------------
# PDFium rendering / rebuild (Phase 3 licensing swap)
# -----------------------------
# These two functions replace the Ghostscript command builders that
# used to live here (build_render_command / build_rebuild_command).
# Ghostscript is AGPL and must not be bundled; PDFium (pypdfium2,
# BSD/Apache) performs both jobs directly.

def render_pdf_to_images(input_pdf, output_pattern, dpi):
    """Render every page of input_pdf to a PNG file via PDFium.

    Drop-in replacement for the Ghostscript png16m render pass: files
    are named by output_pattern with a 1-based page number
    (page_%04d.png -> page_0001.png), exactly the names the worker
    globs for. Pixel dimensions are round(page_pt * dpi / 72) per
    axis - the sizes Ghostscript's png16m device produced (verified
    against Ghostscript 10.02.1 on the suite fixtures; pypdfium2's
    own render() rounds up instead, which would add a pixel
    row/column and change the rebuilt page size). Returns the list
    of written paths; raises on failure.
    """
    import math

    import pypdfium2 as pdfium
    from pypdfium2 import raw as pdfium_c

    if not (dpi and float(dpi) > 0):
        raise NoOutputError("Render DPI must be greater than zero (got %r)." % (dpi,))
    try:
        from pypdf import PdfReader as _ProbeReader
        _probe = _ProbeReader(input_pdf)
        try:
            _probe_pages = len(_probe.pages)
        finally:
            try:
                _probe.close()
            except Exception:
                pass
        if _probe_pages == 0:
            raise ValueError(
                "%s has 0 pages - there is nothing to enhance."
                % os.path.basename(str(input_pdf)))
    except ValueError:
        raise
    except Exception:
        pass  # PDFium below reports the real read error
    doc = pdfium.PdfDocument(input_pdf)
    try:
        if len(doc) == 0:
            raise NoOutputError(
                "%s has 0 pages - there is nothing to enhance."
                % os.path.basename(str(input_pdf)))
        doc.init_forms()
        scale = float(dpi) / 72.0
        written = []
        for i in range(len(doc)):
            page = doc[i]
            try:
                pw, ph = page.get_size()
                if not (pw > 0 and ph > 0):
                    raise NoOutputError(
                        "Page %d of %s has no size (%s x %s pt) - it "
                        "would render as a blank page."
                        % (i + 1, os.path.basename(str(input_pdf)), pw, ph))
                width = int(math.floor(pw * scale + 0.5))
                height = int(math.floor(ph * scale + 0.5))
                bitmap = pdfium.PdfBitmap.new_native(
                    width, height, format=pdfium_c.FPDFBitmap_BGR,
                    rev_byteorder=True)
                try:
                    bitmap.fill_rect((255, 255, 255, 255), 0, 0, width, height)
                    flags = pdfium_c.FPDF_ANNOT
                    pdfium_c.FPDF_RenderPageBitmap(
                        bitmap, page, 0, 0, width, height, 0, flags)
                    if page.formenv:
                        pdfium_c.FPDF_FFLDraw(
                            page.formenv, bitmap, page, 0, 0, width, height,
                            0, flags)
                    img = bitmap.to_pil()
                finally:
                    bitmap.close()
                if img.mode != "RGB":
                    img = img.convert("RGB")
                out_path = output_pattern % (i + 1)
                img.save(out_path, "PNG")
                img.close()
                written.append(out_path)
            finally:
                page.close()
        return written
    finally:
        doc.close()


def rebuild_pdf_from_images(image_files, output_pdf, dpi):
    """Rebuild a PDF from image files via PDFium (replaces GS pdfwrite).

    Each image becomes one page sized (pixels * 72 / dpi) points -
    the geometry Ghostscript produced from the images' embedded DPI,
    and the same geometry this module's Pillow fallback produces
    with resolution=dpi. Images are embedded losslessly. Returns
    True on success, False on failure.
    """
    import pypdfium2 as pdfium
    from PIL import Image

    if not image_files:
        return False
    doc = pdfium.PdfDocument.new()
    try:
        for path in image_files:
            with Image.open(path) as im:
                w_px, h_px = im.size
                rgb = im.convert("RGB")
            w_pt = w_px * 72.0 / float(dpi)
            h_pt = h_px * 72.0 / float(dpi)
            bmp = pdfium.PdfBitmap.from_pil(rgb)
            rgb.close()
            image = pdfium.PdfImage.new(doc)
            image.set_bitmap(bmp)
            # A PDF image XObject is drawn in a 1x1 unit square, so the
            # matrix scales are the full page size in points.
            image.set_matrix(pdfium.PdfMatrix(a=w_pt, d=h_pt))
            page = doc.new_page(w_pt, h_pt)
            page.insert_obj(image)
            page.gen_content()
            page.close()
            image.close()
            bmp.close()
        doc.save(output_pdf)
        return True
    except Exception:
        return False
    finally:
        doc.close()

# -----------------------------
# Utility
# -----------------------------



def safe_output_name(input_pdf, output_dir, suffix, overwrite):
    base = os.path.splitext(os.path.basename(input_pdf))[0]
    if not suffix:
        suffix = "_enhanced"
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
    fd, path = tempfile.mkstemp(prefix=".__pdf_enhance_tmp_", suffix=".pdf", dir=folder)
    os.close(fd)
    try:
        os.remove(path)
    except Exception:
        pass
    return path

# -----------------------------
# Phase B output-verification guards
# -----------------------------

def _check_suffix(suffix):
    """Reject a suffix that would escape the output folder."""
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
    return os.path.join(output_dir, base + (suffix or "_enhanced") + ".pdf")


def _planned_outputs(files, output_dir, suffix, overwrite, inplace):
    """Nominal + planned output paths, collision-checked (Phase B).

    Duplicate basenames and output=input collisions are refused up
    front listing the names, including cases the overwrite-off '_2'
    suffixing would have rescued (Victor-approved).  Inplace output
    is its own input by design, so only duplicate inputs are checked.
    """
    if inplace:
        seen = {}
        problems = []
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
    """Page count via pypdf; raises on unreadable/encrypted input."""
    from pypdf import PdfReader
    reader = PdfReader(path)
    try:
        return len(reader.pages)
    finally:
        try:
            reader.close()
        except Exception:
            pass


def _acroform_widget_pages(path):
    """Sorted 1-based pages carrying AcroForm widgets ([] if none).

    recover_acroform() only recreates page-1 widgets and returns
    False both for 'no fields' and for failure; this probe lets the
    worker tell those apart instead of silently losing fields.
    """
    try:
        from pypdf import PdfReader
        reader = PdfReader(path)
        try:
            pages = []
            for i, page in enumerate(reader.pages):
                for ref in (page.get("/Annots") or []):
                    try:
                        if ref.get_object().get("/Subtype") == "/Widget":
                            pages.append(i + 1)
                            break
                    except Exception:
                        continue
            return pages
        finally:
            try:
                reader.close()
            except Exception:
                pass
    except Exception:
        return []


def _image_extreme(img):
    """'white'/'black' when an RGB image is (near-)uniform extreme."""
    try:
        extrema = img.convert("RGB").getextrema()
    except Exception:
        return None
    if min(band[0] for band in extrema) >= 250:
        return "white"
    if max(band[1] for band in extrema) <= 5:
        return "black"
    return None


def _validate_enhance_params(values):
    """Validate every numeric/choice parameter on the UI thread.

    Returns (cleaned dict, warnings list).  Raises NoOutputError
    naming the cause for blank/non-numeric/out-of-range values -
    in particular the free-text threshold and JPEG quality, whose
    int() conversion used to kill the worker and wedge Start.
    Ranges are the UI slider/entry ranges: a hand-edited settings
    value outside them is an instruction defect, not a feature.
    """
    def num(key, label, lo, hi):
        raw = values.get(key)
        number = require_positive(raw, label, allow_zero=(lo == 0),
                                  maximum=hi)
        if number < lo:
            raise NoOutputError(
                "%s must be at least %s (got %r)." % (label, lo, raw))
        return number

    def integer(key, label, lo, hi):
        raw = values.get(key)
        if isinstance(raw, bool) or raw is None or \
                (isinstance(raw, str) and not raw.strip()):
            raise NoOutputError(
                "%s is blank - enter a whole number between %d and %d."
                % (label, lo, hi))
        try:
            number = int(str(raw).strip()) if isinstance(raw, str) \
                else int(raw)
        except (TypeError, ValueError):
            raise NoOutputError(
                "%s must be a whole number between %d and %d (got %r)."
                % (label, lo, hi, raw))
        if isinstance(raw, float) and raw != number:
            raise NoOutputError(
                "%s must be a whole number between %d and %d (got %r)."
                % (label, lo, hi, raw))
        if not (lo <= number <= hi):
            raise NoOutputError(
                "%s must be between %d and %d (got %r)%s."
                % (label, lo, hi, raw,
                   ": 0 or below would blank every page white and 256 "
                   "or above would blacken it"
                   if label == "Binarize threshold" else ""))
        return number

    cleaned = {}
    cleaned["brightness"] = num("brightness", "Brightness", 0.3, 2.0)
    cleaned["contrast"] = num("contrast", "Contrast", 0.3, 4.0)
    cleaned["gamma"] = num("gamma", "Gamma", 0.3, 3.0)
    cleaned["sharpen_amount"] = num("sharpen_amount", "Sharpen", 0, 500)
    cleaned["denoise_strength"] = integer(
        "denoise_strength", "Denoise strength", 1, 4)
    cleaned["threshold_value"] = integer(
        "threshold_value", "Binarize threshold", 1, 255)
    cleaned["jpgquality"] = integer("jpgquality", "JPEG quality", 1, 100)
    dpi_setting = str(values.get("dpi") or "").strip()
    if dpi_setting == "Auto (from PDF)":
        cleaned["dpi"] = 300
        cleaned["auto_dpi"] = True
    else:
        cleaned["dpi"] = integer("dpi", "Render DPI", 72, 1200)
        cleaned["auto_dpi"] = False
    imgfmt = str(values.get("imgfmt") or "").strip().upper()
    if imgfmt not in ("PNG", "JPEG"):
        raise NoOutputError(
            "Image format must be PNG or JPEG (got %r)."
            % (values.get("imgfmt"),))
    cleaned["imgfmt"] = imgfmt
    preset = values.get("preset")
    if preset is not None and preset not in ENHANCE_PRESETS:
        raise NoOutputError(
            "Unknown preset %r - choose one of: %s."
            % (preset, ", ".join(ENHANCE_PRESETS)))
    cleaned["preset"] = preset
    for key in ("auto_contrast", "denoise", "white_balance", "binarize",
                "hist_match"):
        cleaned[key] = bool(values.get(key))
    warnings = []
    if cleaned["binarize"] and cleaned["denoise"]:
        warnings.append("Binarize is on: denoise is ignored in "
                        "binarize mode.")
    if cleaned["binarize"] and cleaned["sharpen_amount"] > 0:
        warnings.append("Binarize is on: sharpen is ignored in "
                        "binarize mode.")
    if cleaned["hist_match"]:
        warnings.append("Normalize pages: single-page PDFs are left "
                        "unchanged by histogram matching.")
    return cleaned, warnings


# -----------------------------
# PDF DPI detection
# -----------------------------

def detect_pdf_dpi(pdf_path, gs_path=None):
    # Phase 3 licensing swap: the Ghostscript implementation of this
    # function ran three Ghostscript passes (bbox, nullpage, a 300-DPI
    # render to stdout) and discarded every measurement - both of its
    # return statements are the constant 300, proven by AST inspection
    # of the original in tests/test_phase3_enhance.py. Returning the
    # same constant directly is behaviour-identical for every input,
    # and the gs_path parameter is kept only so old call sites parse.
    return 300

# -----------------------------
# AcroForm recovery
# -----------------------------

def recover_acroform(original_pdf, enhanced_pdf):
    """Recreate the original's page-1 AcroForm widgets on the rebuilt PDF.

    Phase 3 licensing swap: pypdf re-implementation of the PyMuPDF
    original. The original's observable semantics are preserved
    exactly (proven field-for-field in tests/test_phase3_enhance.py):
    page-1 widgets only, in /Annots order; a fresh field per widget
    carrying the inherited name, field type, the subtype /Ff bit
    (pushbutton/radio/combo) and the value - but only when the value
    is a non-empty string for text/choice fields; button fields get
    /V and /AS from the widget's appearance state (defaulting to
    /Off, which is also what the original produced for an unchecked
    box, whose fitz field_value is empty and therefore not copied).
    The widget rect is NOT copied verbatim: the original read it in
    fitz (top-left origin) coordinates of the original page and
    wrote it into the enhanced page, shifting the raw /Rect by the
    two pages' mediabox delta; that shift is reproduced here.
    Appearance nuance (see analysis/licensing_swap_map.md): PyMuPDF
    regenerates each widget's /AP appearance stream with its own
    defaults, dropping the original's /BS, /MK and /Opt data. This
    version instead clones the original widget's /AP, preserving
    the field's pre-enhancement appearance exactly; the field data
    (name/type/rect/value) is identical either way, and rendered
    output was measured pixel-identical on the form fixtures.
    Returns True if widgets were recovered, False otherwise.
    """
    try:
        from pypdf import PdfReader, PdfWriter
        from pypdf.generic import (ArrayObject, BooleanObject, DictionaryObject,
                                    FloatObject, NameObject, NumberObject,
                                    TextStringObject)
    except Exception:
        return False
    try:
        reader = PdfReader(original_pdf)
        if len(reader.pages) == 0:
            return False
        orig_page = reader.pages[0]
        annots = orig_page.get("/Annots") or []

        def _inh(obj, key):
            node = obj
            while node is not None:
                node = node.get_object() if hasattr(node, "get_object") else node
                val = node.get(key)
                if val is not None:
                    return val
                node = node.get("/Parent")
            return None

        jobs = []
        for annot_ref in annots:
            annot = annot_ref.get_object()
            if annot.get("/Subtype") != "/Widget":
                continue
            name = _inh(annot, "/T")
            ft = _inh(annot, "/FT")
            rect = annot.get("/Rect")
            if name is None or ft is None or rect is None:
                continue
            ff = _inh(annot, "/Ff")
            ff = int(ff) if ff is not None else 0
            value = _inh(annot, "/V")
            as_state = annot.get("/AS")
            as_state = str(as_state).lstrip("/") if as_state is not None else None
            ap = annot.get("/AP")
            jobs.append((str(name), str(ft), ff, value, as_state,
                         [float(x) for x in rect],
                         ap.get_object() if ap is not None else None))
        if not jobs:
            return False

        writer = PdfWriter()
        writer.append(PdfReader(enhanced_pdf))
        if len(writer.pages) == 0:
            return False
        page = writer.pages[0]

        # The fitz rect round-trip shift described in the docstring.
        _omb = orig_page.mediabox
        _emb = page.mediabox
        _dx = float(_emb.left) - float(_omb.left)
        _dy = float(_emb.top) - float(_omb.top)

        root = writer.root_object
        acro = root.get("/AcroForm")
        if acro is None:
            acro = DictionaryObject()
            acro[NameObject("/Fields")] = ArrayObject()
            root[NameObject("/AcroForm")] = writer._add_object(acro)
        else:
            acro = acro.get_object()
            if acro.get("/Fields") is None:
                acro[NameObject("/Fields")] = ArrayObject()
        acro[NameObject("/NeedAppearances")] = BooleanObject(False)
        fields = acro.get("/Fields")

        page_annots = page.get("/Annots")
        new_annots = ArrayObject()
        if page_annots is not None:
            new_annots.extend(list(page_annots))
        page[NameObject("/Annots")] = new_annots

        for name, ft, ff, value, as_state, rect, ap in jobs:
            subtype_ff = 0
            v_obj = None
            widget_as = None
            if ft == "/Btn":
                if ff & 65536:
                    subtype_ff = 65536
                elif ff & 32768:
                    subtype_ff = 32768
                    state = as_state or "Off"
                    v_obj = NameObject("/" + state)
                    widget_as = state
                else:
                    state = as_state or "Off"
                    v_obj = NameObject("/" + state)
                    widget_as = state
            elif ft == "/Ch":
                if ff & 131072:
                    subtype_ff = 131072
                if isinstance(value, str) and value:
                    v_obj = TextStringObject(value)
            else:
                if isinstance(value, str) and value:
                    v_obj = TextStringObject(value)

            field = DictionaryObject()
            field[NameObject("/T")] = TextStringObject(name)
            field[NameObject("/FT")] = NameObject(ft)
            field[NameObject("/Ff")] = NumberObject(subtype_ff)
            field[NameObject("/DA")] = TextStringObject("0 0 0 rg /Helv 0 Tf")
            if v_obj is not None:
                field[NameObject("/V")] = v_obj
            field_ref = writer._add_object(field)

            widget = DictionaryObject()
            widget[NameObject("/Type")] = NameObject("/Annot")
            widget[NameObject("/Subtype")] = NameObject("/Widget")
            widget[NameObject("/Rect")] = ArrayObject([
                FloatObject(rect[0] + _dx), FloatObject(rect[1] + _dy),
                FloatObject(rect[2] + _dx), FloatObject(rect[3] + _dy)])
            widget[NameObject("/F")] = NumberObject(4)
            bs = DictionaryObject()
            bs[NameObject("/S")] = NameObject("/S")
            bs[NameObject("/W")] = NumberObject(0)
            widget[NameObject("/BS")] = bs
            widget[NameObject("/Parent")] = field_ref
            widget[NameObject("/P")] = page.indirect_reference
            if widget_as is not None:
                widget[NameObject("/AS")] = NameObject("/" + widget_as)
            if ap is not None:
                widget[NameObject("/AP")] = ap.clone(writer)
            widget_ref = writer._add_object(widget)

            field[NameObject("/Kids")] = ArrayObject([widget_ref])
            new_annots.append(widget_ref)
            fields.append(field_ref)

        tmp_out = enhanced_pdf + ".acroform_tmp.pdf"
        with open(tmp_out, "wb") as fh:
            writer.write(fh)
        shutil.move(tmp_out, enhanced_pdf)
        return True
    except Exception:
        return False

# -----------------------------
# GUI
# -----------------------------

class App(tk.Tk):
    def __init__(self):
        tk.Tk.__init__(self)
        self.title("%s %s" % (APP_NAME, APP_VERSION))
        self.geometry("1060x880")
        self.minsize(640, 520)

        self.files = []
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
        self.scales = []
        self.checkbuttons = []

        self.var_dark = tk.BooleanVar(value=self.settings.get("dark_mode", True))
        self.var_outdir = tk.StringVar(value=self.settings.get("output_dir", os.path.expanduser("~")))
        self.var_suffix = tk.StringVar(value=self.settings.get("suffix", "_enhanced"))
        self.var_recursive = tk.BooleanVar(value=self.settings.get("recursive", True))
        self.var_overwrite = tk.BooleanVar(value=self.settings.get("overwrite", False))
        self.var_inplace = tk.BooleanVar(value=self.settings.get("inplace", False))

        self.var_preset = tk.StringVar(value=self.settings.get("preset", "Darken Faded Text"))
        self.var_brightness = tk.DoubleVar(value=self.settings.get("brightness", 0.85))
        self.var_contrast = tk.DoubleVar(value=self.settings.get("contrast", 1.4))
        self.var_gamma = tk.DoubleVar(value=self.settings.get("gamma", 0.7))
        self.var_auto_contrast = tk.BooleanVar(value=self.settings.get("auto_contrast", False))
        self.var_denoise = tk.BooleanVar(value=self.settings.get("denoise", True))
        self.var_denoise_strength = tk.IntVar(value=self.settings.get("denoise_strength", 1))
        self.var_white_balance = tk.BooleanVar(value=self.settings.get("white_balance", True))
        self.var_binarize = tk.BooleanVar(value=self.settings.get("binarize", False))
        self.var_threshold = tk.IntVar(value=self.settings.get("threshold_value", 128))
        self.var_sharpen_amount = tk.DoubleVar(value=self.settings.get("sharpen_amount", 200))
        self.var_hist_match = tk.BooleanVar(value=self.settings.get("hist_match", False))
        self.var_dpi = tk.StringVar(value=self.settings.get("dpi", "300"))
        self.var_imgfmt = tk.StringVar(value=self.settings.get("imgfmt", "PNG"))
        self.var_jpgquality = tk.IntVar(value=self.settings.get("jpgquality", 85))

        self.style = ttk.Style(self)
        self.create_widgets()
        self.apply_theme()
        self.update_output_controls_state()
        self.update_threshold_state()
        self.update_denoise_state()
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
        # Phase B: a blank/non-numeric entry makes IntVar.get() raise;
        # settings saving must never wedge the GUI (Start re-enable
        # and window close both pass through here).
        try:
            return self._save_settings_inner()
        except Exception:
            return False

    def _save_settings_inner(self):
        data = {
            "dark_mode": self.var_dark.get(),
            "output_dir": self.var_outdir.get(),
            "suffix": self.var_suffix.get(),
            "recursive": self.var_recursive.get(),
            "overwrite": self.var_overwrite.get(),
            "inplace": self.var_inplace.get(),
            "preset": self.var_preset.get(),
            "brightness": self.var_brightness.get(),
            "contrast": self.var_contrast.get(),
            "gamma": self.var_gamma.get(),
            "auto_contrast": self.var_auto_contrast.get(),
            "denoise": self.var_denoise.get(),
            "denoise_strength": self.var_denoise_strength.get(),
            "white_balance": self.var_white_balance.get(),
            "binarize": self.var_binarize.get(),
            "threshold_value": self.var_threshold.get(),
            "sharpen_amount": self.var_sharpen_amount.get(),
            "hist_match": self.var_hist_match.get(),
            "dpi": self.var_dpi.get(),
            "imgfmt": self.var_imgfmt.get(),
            "jpgquality": self.var_jpgquality.get(),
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
        for s in self.scales:
            self._style_scale(s)
        for combo in getattr(self, "comboboxes", []):
            try:
                combo.configure(style="App.TCombobox")
                self._theme_combobox_popup(combo)
            except Exception:
                pass
        self.after_idle(self._theme_all_combobox_popups)
        self.save_settings()

    def _style_scale(self, scale):
        t = self.theme
        try:
            scale.configure(
                bg=t["panel"], fg=t["text"],
                troughcolor=t["panel_alt"],
                activebackground=t["accent"],
                highlightbackground=t["border"], highlightthickness=1,
            )
        except Exception:
            pass

    def _theme_combobox_popup(self, combo):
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
        title = ttk.Label(header, text="Batch PDF Enhance Scans", font=(self.detect_font(), 16, "bold"))
        title.grid(row=0, column=0, sticky="w")
        self.chk_dark = ttk.Checkbutton(header, text="Dark mode", variable=self.var_dark, command=self.apply_theme)
        self.chk_dark.grid(row=0, column=1, sticky="e", padx=8)
        subtitle = ttk.Label(header, text="Denoise, sharpen, color-correct, contrast-boost for scanned documents", style="Muted.TLabel")
        subtitle.grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))

        files_frame = self.themed_labelframe(outer, "2) Input PDFs  --  drag & drop PDF files here")
        files_frame.grid(row=2, column=0, sticky="nsew", padx=10, pady=6)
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

        options = self.themed_labelframe(outer, "3) Enhancement options")
        options.grid(row=3, column=0, sticky="ew", padx=10, pady=6)
        for i in range(6):
            options.columnconfigure(i, weight=1)

        row = 0
        ttk.Label(options, text="Preset:").grid(row=row, column=0, sticky="w", padx=6, pady=4)
        self.combo_preset = ttk.Combobox(options, textvariable=self.var_preset, state="readonly",
                                         values=list(ENHANCE_PRESETS.keys()), width=24)
        self._register_combobox(self.combo_preset)
        self.combo_preset.grid(row=row, column=1, columnspan=2, sticky="ew", padx=6, pady=4)
        self.combo_preset.bind("<<ComboboxSelected>>", self.on_preset_changed)
        self.desc_label = ttk.Label(options, text="", style="Muted.TLabel")
        self.desc_label.grid(row=row, column=3, columnspan=3, sticky="w", padx=6, pady=4)
        self.update_description()

        row = 1
        ttk.Label(options, text="Brightness:").grid(row=row, column=0, sticky="w", padx=6, pady=2)
        self.scale_brightness = tk.Scale(options, variable=self.var_brightness, from_=0.3, to=2.0,
                                         resolution=0.05, orient="horizontal", length=200, showvalue=True,
                                         command=lambda v: self.save_settings())
        self.scale_brightness.grid(row=row, column=1, columnspan=2, sticky="ew", padx=6, pady=2)
        self.scales.append(self.scale_brightness)
        ttk.Label(options, text="< darker | brighter >", style="Muted.TLabel").grid(row=row, column=3, columnspan=3, sticky="w", padx=6, pady=2)

        row = 2
        ttk.Label(options, text="Contrast:").grid(row=row, column=0, sticky="w", padx=6, pady=2)
        self.scale_contrast = tk.Scale(options, variable=self.var_contrast, from_=0.3, to=4.0,
                                       resolution=0.1, orient="horizontal", length=200, showvalue=True,
                                       command=lambda v: self.save_settings())
        self.scale_contrast.grid(row=row, column=1, columnspan=2, sticky="ew", padx=6, pady=2)
        self.scales.append(self.scale_contrast)
        ttk.Label(options, text="< flat | punchy >", style="Muted.TLabel").grid(row=row, column=3, columnspan=3, sticky="w", padx=6, pady=2)

        row = 3
        ttk.Label(options, text="Gamma:").grid(row=row, column=0, sticky="w", padx=6, pady=2)
        self.scale_gamma = tk.Scale(options, variable=self.var_gamma, from_=0.3, to=3.0,
                                    resolution=0.1, orient="horizontal", length=200, showvalue=True,
                                    command=lambda v: self.save_settings())
        self.scale_gamma.grid(row=row, column=1, columnspan=2, sticky="ew", padx=6, pady=2)
        self.scales.append(self.scale_gamma)
        ttk.Label(options, text="< darker | brighter >", style="Muted.TLabel").grid(row=row, column=3, columnspan=3, sticky="w", padx=6, pady=2)

        row = 4
        self.chk_denoise = ttk.Checkbutton(options, text="Denoise (median filter)", variable=self.var_denoise, command=self.update_denoise_state)
        self.chk_denoise.grid(row=row, column=0, sticky="w", padx=6, pady=3)
        ttk.Label(options, text="Strength:").grid(row=row, column=1, sticky="w", padx=(10, 2), pady=3)
        self.combo_denoise = ttk.Combobox(options, textvariable=self.var_denoise_strength, state="readonly",
                                          values=[1, 2, 3, 4], width=4)
        self._register_combobox(self.combo_denoise)
        self.combo_denoise.grid(row=row, column=2, sticky="w", padx=6, pady=3)
        self.lbl_denoise_hint = ttk.Label(options, text="Light (3x3)", style="Muted.TLabel")
        self.lbl_denoise_hint.grid(row=row, column=3, sticky="w", padx=6, pady=3)
        self.var_denoise_strength.trace_add("write", self._on_denoise_strength_changed)

        row = 5
        ttk.Label(options, text="Sharpen:").grid(row=row, column=0, sticky="w", padx=6, pady=2)
        self.scale_sharpen = tk.Scale(options, variable=self.var_sharpen_amount, from_=0, to=500,
                                      resolution=10, orient="horizontal", length=200, showvalue=True,
                                      command=lambda v: self.save_settings())
        self.scale_sharpen.grid(row=row, column=1, columnspan=2, sticky="ew", padx=6, pady=2)
        self.scales.append(self.scale_sharpen)
        ttk.Label(options, text="0 = off, 150 = moderate, 300+ = strong", style="Muted.TLabel").grid(row=row, column=3, columnspan=3, sticky="w", padx=6, pady=2)

        row = 6
        self.chk_auto_contrast = ttk.Checkbutton(options, text="Auto-contrast", variable=self.var_auto_contrast)
        self.chk_auto_contrast.grid(row=row, column=0, sticky="w", padx=6, pady=3)
        self.chk_white_balance = ttk.Checkbutton(options, text="White balance", variable=self.var_white_balance)
        self.chk_white_balance.grid(row=row, column=1, sticky="w", padx=6, pady=3)
        self.chk_hist_match = ttk.Checkbutton(options, text="Normalize pages", variable=self.var_hist_match)
        self.chk_hist_match.grid(row=row, column=2, sticky="w", padx=6, pady=3)
        ttk.Label(options, text="(match color across all pages)", style="Muted.TLabel").grid(row=row, column=3, columnspan=3, sticky="w", padx=6, pady=3)

        row = 7
        self.chk_binarize = ttk.Checkbutton(options, text="Binarize (B&W threshold)", variable=self.var_binarize, command=self.update_threshold_state)
        self.chk_binarize.grid(row=row, column=0, sticky="w", padx=6, pady=3)
        ttk.Label(options, text="Threshold:").grid(row=row, column=1, sticky="w", padx=(10, 2), pady=3)
        self.entry_threshold = ttk.Entry(options, textvariable=self.var_threshold, width=5)
        self.entry_threshold.grid(row=row, column=2, sticky="w", padx=6, pady=3)
        ttk.Label(options, text="0-255, lower = more black", style="Muted.TLabel").grid(row=row, column=3, columnspan=3, sticky="w", padx=6, pady=3)

        row = 8
        ttk.Label(options, text="Render DPI:").grid(row=row, column=0, sticky="w", padx=6, pady=4)
        self.combo_dpi = ttk.Combobox(options, textvariable=self.var_dpi, state="readonly",
                                      values=["Auto (from PDF)", "150", "200", "300", "400", "600"], width=14)
        self._register_combobox(self.combo_dpi)
        self.combo_dpi.grid(row=row, column=1, sticky="w", padx=6, pady=4)
        ttk.Label(options, text="Format:").grid(row=row, column=2, sticky="w", padx=(10, 2), pady=4)
        self.combo_imgfmt = ttk.Combobox(options, textvariable=self.var_imgfmt, state="readonly",
                                         values=["PNG", "JPEG"], width=8)
        self._register_combobox(self.combo_imgfmt)
        self.combo_imgfmt.grid(row=row, column=3, sticky="w", padx=6, pady=4)
        self.combo_imgfmt.bind("<<ComboboxSelected>>", lambda e: self.save_settings())
        ttk.Label(options, text="JPEG Q:").grid(row=row, column=4, sticky="w", padx=6, pady=4)
        self.entry_jpgquality = ttk.Entry(options, textvariable=self.var_jpgquality, width=5)
        self.entry_jpgquality.grid(row=row, column=5, sticky="w", padx=6, pady=4)

        row = 9
        note = ttk.Label(options, text="Note: Rasterizing loses vector text. Run OCR afterwards if text search is needed.",
                         style="Muted.TLabel")
        note.grid(row=row, column=0, columnspan=6, sticky="w", padx=6, pady=4)

        output = self.themed_labelframe(outer, "4) Output options")
        output.grid(row=4, column=0, sticky="ew", padx=10, pady=6)
        for i in range(6):
            output.columnconfigure(i, weight=1)
        self.chk_inplace = ttk.Checkbutton(output, text="Inplace -- replace original PDF files", variable=self.var_inplace, command=self.update_output_controls_state)
        self.chk_inplace.grid(row=0, column=0, columnspan=3, sticky="w", padx=6, pady=4)
        self.lbl_inplace = ttk.Label(output, text="Replaces originals only after successful conversion. Keep a backup.", style="Muted.TLabel")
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
        run_frame.grid(row=5, column=0, sticky="ew", padx=10, pady=6)
        self.panels.append(run_frame)
        run_frame.columnconfigure(0, weight=1)
        self.progress = ttk.Progressbar(run_frame, mode="determinate")
        self.progress.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.btn_start = ttk.Button(run_frame, text="Start enhancement", style="Accent.TButton", command=self.start_conversion)
        self.btn_start.grid(row=0, column=1, padx=4)
        self.btn_stop = ttk.Button(run_frame, text="Stop", command=self.request_stop, state=tk.DISABLED)
        self.btn_stop.grid(row=0, column=2, padx=4)

        log_frame = self.themed_labelframe(outer, "Log")
        log_frame.grid(row=6, column=0, sticky="nsew", padx=10, pady=(6, 10))
        log_frame.columnconfigure(0, weight=1)
        log_frame.rowconfigure(0, weight=1)
        self.log = tk.Text(log_frame, height=10, wrap=tk.WORD, width=120)
        self.log.grid(row=0, column=0, sticky="nsew", padx=6, pady=6)
        log_sb = ttk.Scrollbar(log_frame, orient=tk.VERTICAL, command=self.log.yview)
        log_sb.grid(row=0, column=1, sticky="ns")
        self.log.configure(yscrollcommand=log_sb.set)
        self.tk_widgets.append(self.log)

        self.log_msg("Ready. Select a preset or adjust sliders, add PDF files, click Start.")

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

    def update_threshold_state(self):
        self.set_widget_state(self.entry_threshold, self.var_binarize.get())

    def update_denoise_state(self):
        enabled = self.var_denoise.get()
        self.set_widget_state(self.combo_denoise, enabled)

    def _on_denoise_strength_changed(self, *args):
        try:
            val = int(self.var_denoise_strength.get())
            self.lbl_denoise_hint.configure(text=DENOISE_LABELS.get(val, ""))
        except Exception:
            pass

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
        added = 0; current = set(self.files)
        for p in paths:
            p = os.path.abspath(p)
            if p.lower().endswith(".pdf") and os.path.isfile(p) and p not in current:
                self.files.append(p)
                self.listbox.insert(tk.END, p)
                current.add(p)
                added += 1
        self.log_msg("Added %d PDF(s). Total: %d." % (added, len(self.files)))

    def remove_selected(self):
        selected = list(self.listbox.curselection()); selected.reverse()
        for idx in selected:
            del self.files[idx]
            self.listbox.delete(idx)
        self.log_msg("Removed %d PDF(s)." % len(selected))

    def clear_files(self):
        self.files = []
        self.listbox.delete(0, tk.END)
        self.log_msg("Cleared input list.")

    def browse_outdir(self):
        d = filedialog.askdirectory(title="Select output folder")
        if d:
            self.var_outdir.set(d)

    def on_preset_changed(self, event=None):
        name = self.var_preset.get()
        info = ENHANCE_PRESETS.get(name, {})
        if info and name != "Custom":
            self.var_brightness.set(info["brightness"])
            self.var_contrast.set(info["contrast"])
            self.var_gamma.set(info["gamma"])
            self.var_auto_contrast.set(info["auto_contrast"])
            self.var_denoise.set(info["denoise"])
            self.var_denoise_strength.set(info["denoise_strength"])
            self.var_white_balance.set(info["white_balance"])
            self.var_binarize.set(info["binarize"])
            self.var_threshold.set(info["threshold_value"])
            self.var_sharpen_amount.set(info["sharpen_amount"])
            self.var_hist_match.set(info["hist_match"])
            self.update_threshold_state()
            self.update_denoise_state()
        self.update_description()

    def update_description(self):
        p = ENHANCE_PRESETS.get(self.var_preset.get(), {})
        self.desc_label.configure(text=p.get("description", ""))

    def _values_from_vars(self):
        """Raw parameter values from the widgets (UI thread).

        Threshold/JPEG quality are read as entry TEXT so blank or
        non-numeric input is validated (and rejected by name) here,
        instead of raising inside IntVar.get() in the worker.
        """
        def var_get(var, label):
            try:
                return var.get()
            except Exception:
                raise NoOutputError(
                    "%s is blank or non-numeric - enter a valid number."
                    % label)
        def entry_text(entry, var, label):
            try:
                return entry.get()
            except Exception:
                return var_get(var, label)
        return {
            "brightness": var_get(self.var_brightness, "Brightness"),
            "contrast": var_get(self.var_contrast, "Contrast"),
            "gamma": var_get(self.var_gamma, "Gamma"),
            "sharpen_amount": var_get(self.var_sharpen_amount, "Sharpen"),
            "denoise_strength": var_get(self.var_denoise_strength,
                                        "Denoise strength"),
            "threshold_value": entry_text(
                getattr(self, "entry_threshold", None),
                self.var_threshold, "Binarize threshold"),
            "jpgquality": entry_text(
                getattr(self, "entry_jpgquality", None),
                self.var_jpgquality, "JPEG quality"),
            "dpi": var_get(self.var_dpi, "Render DPI"),
            "imgfmt": var_get(self.var_imgfmt, "Image format"),
            "preset": var_get(self.var_preset, "Preset"),
            "auto_contrast": var_get(self.var_auto_contrast,
                                     "Auto-contrast"),
            "denoise": var_get(self.var_denoise, "Denoise"),
            "white_balance": var_get(self.var_white_balance,
                                     "White balance"),
            "binarize": var_get(self.var_binarize, "Binarize"),
            "hist_match": var_get(self.var_hist_match, "Normalize pages"),
        }

    def _preflight(self):
        """Whole-run rejection for instruction defects (Phase B).

        Runs before makedirs, settings writes, temp files and the
        inplace confirm.  Per-item defects (one corrupt/0-page file)
        are NOT whole-run rejections - the worker skips/fails and
        reports them - unless every input is empty/unreadable, in
        which case nothing could be written at all.
        """
        if not self.files:
            raise NoOutputError("Please add at least one PDF file.")
        params, warnings = _validate_enhance_params(
            self._values_from_vars())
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
        empty, unreadable = [], []
        for f in self.files:
            if not os.path.isfile(f):
                unreadable.append("%s (not found)" % os.path.basename(f))
                continue
            try:
                if _input_page_count(f) == 0:
                    empty.append(os.path.basename(f))
            except Exception as exc:
                unreadable.append("%s (%s)" % (os.path.basename(f), exc))
        if len(empty) + len(unreadable) == len(self.files):
            raise NoOutputError(
                "Nothing would be written: every input is empty or "
                "unreadable - %s."
                % "; ".join(empty + unreadable))
        if empty:
            warnings.append("0-page input(s) will be skipped: %s"
                            % ", ".join(empty))
        if unreadable:
            warnings.append("Unreadable input(s) will fail: %s"
                            % "; ".join(unreadable))
        return {"params": params, "warnings": warnings,
                "inplace": inplace, "outdir": outdir, "suffix": suffix,
                "overwrite": overwrite, "planned": planned,
                "files": list(self.files)}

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
            # Start must never stay wedged disabled after a rejection.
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
            params = plan["params"]
            inplace = plan["inplace"]
            dpi = params["dpi"]
            auto_dpi = params["auto_dpi"]
            imgfmt = params["imgfmt"]
            jpgquality = params["jpgquality"]
            self.queue_log(
                "Starting enhancement of %d file(s). Mode: %s."
                % (total, "INPLACE" if inplace else "OUTPUT FOLDER"))
            self.queue_log(
                "Settings: brightness=%.2f contrast=%.1f gamma=%.1f "
                "denoise=%s(w=%d) white_bal=%s auto_ct=%s binarize=%s "
                "sharpen=%d hist_match=%s dpi=%d fmt=%s"
                % (params["brightness"], params["contrast"],
                   params["gamma"], params["denoise"],
                   params["denoise_strength"], params["white_balance"],
                   params["auto_contrast"], params["binarize"],
                   int(params["sharpen_amount"]), params["hist_match"],
                   dpi, imgfmt))
            for idx, input_pdf in enumerate(plan["files"], start=1):
                if self.stop_requested:
                    not_run = total - (idx - 1)
                    self.queue_log("Stopped by user.")
                    break
                final_label = plan["planned"][idx - 1]
                temp_dir = tempfile.mkdtemp(prefix=".__pdf_enhance_")
                try:
                    self.queue_log("%d/%d: %s" % (
                        idx, total, os.path.basename(input_pdf)))
                    if not os.path.isfile(input_pdf):
                        failed += 1
                        self.queue_log("FAILED: input not found: %s"
                                       % input_pdf)
                        continue
                    try:
                        input_pages = _input_page_count(input_pdf)
                    except Exception as exc:
                        failed += 1
                        self.queue_log("FAILED: cannot read %s (%s)"
                                       % (os.path.basename(input_pdf), exc))
                        continue
                    if input_pages == 0:
                        skipped_empty += 1
                        self.queue_log(
                            "SKIPPED (empty result): %s has 0 pages - "
                            "nothing written."
                            % os.path.basename(input_pdf))
                        continue
                    file_dpi = dpi
                    if auto_dpi:
                        file_dpi = detect_pdf_dpi(input_pdf)
                        self.queue_log("Auto-detected DPI: %d" % file_dpi)
                    render_pattern = os.path.join(temp_dir, "page_%04d.png")
                    self.queue_log("Rendering pages at %d DPI..." % file_dpi)
                    try:
                        render_pdf_to_images(input_pdf, render_pattern,
                                             file_dpi)
                    except NoOutputError:
                        raise
                    except Exception as render_exc:
                        failed += 1
                        self.queue_log("FAILED to render. %s" % render_exc)
                        continue
                    rendered = sorted(glob.glob(
                        os.path.join(temp_dir, "page_*.png")))
                    if not rendered:
                        skipped_empty += 1
                        self.queue_log(
                            "SKIPPED (empty result): no pages rendered "
                            "from %s - nothing written."
                            % os.path.basename(input_pdf))
                        continue
                    if len(rendered) != input_pages:
                        failed += 1
                        self.queue_log(
                            "FAILED: rendered %d of %d page(s) - partial "
                            "output is not written as success."
                            % (len(rendered), input_pages))
                        continue
                    self.queue_log("Enhancing %d page(s)..." % len(rendered))
                    enhanced_files = []
                    page_failures = []
                    for page_idx, page_path in enumerate(rendered):
                        try:
                            img = Image.open(page_path)
                            enhanced = enhance_image(
                                img, params["brightness"],
                                params["contrast"], params["gamma"],
                                params["auto_contrast"], params["denoise"],
                                params["denoise_strength"],
                                params["white_balance"], params["binarize"],
                                params["threshold_value"],
                                params["sharpen_amount"])
                            _in_extreme = _image_extreme(img)
                            _out_extreme = _image_extreme(enhanced)
                            if _out_extreme and _out_extreme != _in_extreme:
                                raise NoOutputError(
                                    "enhancement settings blanked this "
                                    "page %s" % _out_extreme)
                            ext = ".jpg" if imgfmt == "JPEG" else ".png"
                            enhanced_path = os.path.join(
                                temp_dir,
                                "enhanced_%04d%s" % (page_idx + 1, ext))
                            if imgfmt == "JPEG":
                                enhanced.save(enhanced_path, "JPEG",
                                              quality=jpgquality,
                                              dpi=(dpi, dpi))
                            else:
                                enhanced.save(enhanced_path, "PNG",
                                              dpi=(dpi, dpi))
                            enhanced_files.append(enhanced_path)
                            img.close(); enhanced.close()
                        except Exception as exc:
                            page_failures.append(
                                "page %d: %s" % (page_idx + 1, exc))
                    if page_failures:
                        # Victor-approved: partial page failure = the
                        # whole file failed; no partial output.
                        failed += 1
                        self.queue_log(
                            "FAILED: %d of %d page(s) could not be "
                            "enhanced (%s) - no partial output written."
                            % (len(page_failures), len(rendered),
                               "; ".join(page_failures)))
                        continue
                    if params["hist_match"]:
                        if len(enhanced_files) > 1:
                            self.queue_log(
                                "Normalizing colors across pages "
                                "(reference: page 1)...")
                            try:
                                reference = Image.open(enhanced_files[0])
                                for ef in enhanced_files[1:]:
                                    src = Image.open(ef)
                                    matched = histogram_match(src, reference)
                                    matched.save(
                                        ef,
                                        quality=jpgquality
                                        if imgfmt == "JPEG" else 100,
                                        dpi=(dpi, dpi))
                                    src.close(); matched.close()
                                reference.close()
                                self.queue_log(
                                    "Color normalization complete.")
                            except Exception as exc:
                                failed += 1
                                self.queue_log(
                                    "FAILED: histogram match failed: %s - "
                                    "no output written." % exc)
                                continue
                        else:
                            self.queue_log(
                                "Warning: Normalize pages has no effect "
                                "on a single-page PDF.")
                    self.queue_log(
                        "Rebuilding PDF from %d enhanced page(s)..."
                        % len(enhanced_files))

                    def _write_output(tmp_path):
                        rebuild_ok = False
                        try:
                            if rebuild_pdf_from_images(
                                    enhanced_files, tmp_path, file_dpi) \
                                    and os.path.isfile(tmp_path) \
                                    and os.path.getsize(tmp_path) > 0:
                                with open(tmp_path, "rb") as _rf:
                                    rebuild_ok = _rf.read(5) == b"%PDF-"
                        except Exception:
                            rebuild_ok = False
                        if not rebuild_ok:
                            self.queue_log(
                                "PDFium rebuild failed, using Pillow PDF "
                                "fallback...")
                            pil_images = []
                            for ef in enhanced_files:
                                pil_images.append(
                                    Image.open(ef).convert("RGB"))
                            if not pil_images:
                                raise NoOutputError(
                                    "No enhanced pages to rebuild.")
                            pil_images[0].save(
                                tmp_path, "PDF", save_all=True,
                                append_images=pil_images[1:],
                                resolution=file_dpi)
                            for pi in pil_images:
                                pi.close()
                        widget_pages = _acroform_widget_pages(input_pdf)
                        if widget_pages:
                            if max(widget_pages) > 1:
                                raise NoOutputError(
                                    "AcroForm fields on page(s) %s would "
                                    "be lost (only page-1 fields can be "
                                    "recovered) - no output written."
                                    % ", ".join(str(x) for x in widget_pages
                                                if x > 1))
                            if recover_acroform(input_pdf, tmp_path):
                                self.queue_log(
                                    "AcroForm widgets recovered from "
                                    "original PDF.")
                            else:
                                try:
                                    _leftover = tmp_path + ".acroform_tmp.pdf"
                                    if os.path.exists(_leftover):
                                        os.remove(_leftover)
                                except Exception:
                                    pass
                                raise NoOutputError(
                                    "AcroForm recovery failed for %s - "
                                    "fields would be lost, so no output "
                                    "was written."
                                    % os.path.basename(input_pdf))

                    try:
                        write_pdf_atomically(
                            final_label, _write_output,
                            expected_pages=len(enhanced_files))
                    except Exception as exc:
                        failed += 1
                        self.queue_log("FAILED: %s" % exc)
                        continue
                    ok += 1
                    self.queue_log("OK -> %s (%d pages)"
                                   % (final_label, len(enhanced_files)))
                except NoOutputError as exc:
                    failed += 1
                    self.queue_log("FAILED: %s" % exc)
                except Exception as exc:
                    failed += 1
                    self.queue_log("FAILED: %s" % exc)
                finally:
                    shutil.rmtree(temp_dir, ignore_errors=True)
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
                    "Enhancement produced no output.\n\n"
                    "Success: %d, Failed: %d, Skipped (empty result): "
                    "%d, Not run: %d.\nSee the log for the cause of "
                    "each failure."
                    % (counts.get("success", 0), counts.get("failed", 0),
                       counts.get("skipped_empty", 0),
                       counts.get("not_run", 0)))
        self.after(0, _done)

    def on_close(self):
        if self.worker and self.worker.is_alive():
            if not messagebox.askyesno("Enhancement running", "An enhancement is running. Quit anyway?"):
                return
            self.stop_requested = True
        self.save_settings()
        self.destroy()


def main():
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
