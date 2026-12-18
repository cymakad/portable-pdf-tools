# Built on the stage-12 swapped copy below (dead Ghostscript path already
# removed). This step removes ALL remaining MuPDF usage:
# page_count/get_page_size, the geometry layer, widget capture/rescale,
# the prune family, clear_page_contents, the graft, the clone, previews
# and repair_missing_short_field_calculations are now pypdf / PDFium.
# The graft is bench_graft's measured option B (hand-built Form
# XObject); save_doc uses the measured pypdf optimise A. Three measured
# original bugs are fixed with Eva's approval (see the engine header
# comment and analysis/phase3_pagereplacer_report.md). Every original
# function is accounted for in the classification table in that report;
# tests/test_phase3_pagereplacer.py re-proves it on every harness run.

# BatchPdfPageReplacer_v1.pyw
# Python 3.6+ / Windows, macOS, Linux
# Batch PDF Page Replacer
# - Dark GUI following Batch PDF Pages Editor style
# - Multiple original PDFs and replacement PDF pool
# - Same or individual replacement settings using plain text spec
# - One-to-one page visual replacement; no merge, no delete, no reorder
# - pypdf / PDFium rendering and previews
# - Optional PDF optimization

from __future__ import print_function

# --- Release layout: make the sibling workbench/ package importable ---
import os as _os, sys as _sys
_RELEASE_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _RELEASE_ROOT not in _sys.path:
    _sys.path.insert(0, _RELEASE_ROOT)

import os, sys, json, glob, shutil, queue, threading, subprocess, tempfile, traceback, importlib.util, time, re
try:
    from concurrent.futures import ThreadPoolExecutor
except Exception:
    ThreadPoolExecutor = None

# ---------------- Dependencies ----------------

def ensure_module(module_name, package_name):
    if importlib.util.find_spec(module_name) is None:
        raise RuntimeError(
            "Missing Python package: %s. Install with: "
            "pip install -r requirements.txt" % package_name)

try:
    ensure_module("pypdf", "pypdf")
    ensure_module("pypdfium2", "pypdfium2")
except Exception:
    try:
        import tkinter as tk
        from tkinter import messagebox
        r = tk.Tk(); r.withdraw()
        messagebox.showerror("Dependency error", traceback.format_exc())
        r.destroy()
    except Exception:
        pass
    raise

from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject,
    IndirectObject, NameObject, NullObject, NumberObject,
    RectangleObject, StreamObject, TextStringObject,
)
try:
    import pypdfium2 as pdfium
except Exception:
    pdfium = None

import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, filedialog, messagebox

APP_NAME = "Batch PDF Page Replacer"
APP_VERSION = "ver 1.17 resource-pruned replacement"
SETTINGS_NAME = "batch_pdf_page_replacer_settings.json"

PDF_OPTIMIZE_NONE = "None - maximum compatibility"
PDF_OPTIMIZE_SAFE = "Safe compression - recommended"
PDF_OPTIMIZE_CLEAN = "Clean compression - smallest, removes unused images"
PDF_OPTIMIZE_CLEAN_LEGACY = "Clean compression - smallest, test in Acrobat"
PDF_OPTIMIZE_VALUES = [PDF_OPTIMIZE_NONE, PDF_OPTIMIZE_SAFE, PDF_OPTIMIZE_CLEAN]

SIZE_WARN = "Warn when mismatch detected"
SIZE_FIT = "Fit entire page"
SIZE_FIT_V = "Fit vertical"
SIZE_FIT_H = "Fit horizontal"
SIZE_CROP = "Crop to original size"
SIZE_REPLACE = "Replace page size"
SIZE_VALUES = [SIZE_FIT, SIZE_FIT_V, SIZE_FIT_H, SIZE_CROP, SIZE_REPLACE]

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

LIGHT = {"bg":"#f3f4f6","panel":"#ffffff","panel_alt":"#f8fafc","text":"#000000","muted":"#111827","accent":"#003ea8","accent_text":"#ffffff","selection_bg":"#0057d9","selection_fg":"#ffffff","inactive_selection_bg":"#0047b3","inactive_selection_fg":"#ffffff","entry_bg":"#ffffff","entry_focus_bg":"#dbeafe","entry_fg":"#000000","border":"#374151","button_bg":"#e5e7eb","button_hover":"#d1d5db","button_pressed":"#cbd5e1","button_fg":"#000000","accent_hover":"#0057d9","accent_pressed":"#002f7a","disabled_bg":"#e5e7eb","disabled_fg":"#6b7280","canvas":"#e5e7eb","mapped":"#dcfce7","warning":"#fef3c7","error":"#fee2e2"}
DARK = {"bg":"#000000","panel":"#111827","panel_alt":"#1f2937","text":"#ffffff","muted":"#f9fafb","accent":"#93c5fd","accent_text":"#000000","selection_bg":"#1d4ed8","selection_fg":"#ffffff","inactive_selection_bg":"#1e3a8a","inactive_selection_fg":"#ffffff","entry_bg":"#111827","entry_focus_bg":"#172554","entry_fg":"#ffffff","border":"#d1d5db","button_bg":"#374151","button_hover":"#4b5563","button_pressed":"#1f2937","button_fg":"#ffffff","accent_hover":"#60a5fa","accent_pressed":"#2563eb","disabled_bg":"#05070a","disabled_fg":"#6b7280","canvas":"#030712","mapped":"#064e3b","warning":"#78350f","error":"#7f1d1d"}
LIGHT.update(SHARED_LIGHT)
DARK.update(SHARED_DARK)

# ---------------- Utility ----------------

def app_dir():
    try:
        return os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))
    except Exception:
        return os.getcwd()

SETTINGS_FILE = os.path.join(app_dir(), SETTINGS_NAME)

# --- Phase 2d migration: shared shell helper (see header) ---
from workbench.core.shell_helpers import is_executable



def page_count(path):
    reader = PdfReader(path)
    try: return len(reader.pages)
    finally:
        try: reader.close()
        except Exception: pass

def get_page_size(path, page_index):
    reader = PdfReader(path)
    try:
        r = _display_rect(reader.pages[page_index])
        return round(float(r.width), 2), round(float(r.height), 2)
    finally:
        try: reader.close()
        except Exception: pass

def format_size(sz):
    return "%.2f x %.2f pt" % (float(sz[0]), float(sz[1]))

def safe_out(path, outdir, suffix, overwrite):
    base = os.path.splitext(os.path.basename(path))[0]
    suffix = suffix or "_replaced"
    out = os.path.join(outdir, base + suffix + ".pdf")
    if overwrite or not os.path.exists(out):
        return out
    n = 2
    while True:
        c = os.path.join(outdir, "%s%s_%d.pdf" % (base, suffix, n))
        if not os.path.exists(c): return c
        n += 1

def tmp_inplace(path):
    fd, p = tempfile.mkstemp(prefix=".__pdf_replace_tmp_", suffix=".pdf", dir=os.path.dirname(os.path.abspath(path)) or os.getcwd())
    os.close(fd)
    try: os.remove(p)
    except Exception: pass
    return p

def open_file_default(path):
    try:
        if os.name == "nt": os.startfile(path)
        elif sys.platform == "darwin": subprocess.Popen(["open", path])
        else: subprocess.Popen(["xdg-open", path])
    except Exception:
        pass

# ---------------- Native drag-and-drop for PDF files (Windows) ----------------

def hook_native_drag_drop(tkwin, on_files):
    """Hook Explorer file drops (WM_DROPFILES) onto tkwin's OS window.

    on_files(pdf_paths, skipped_count, screen_point_or_None) runs on the Tk
    thread shortly after each drop; screen_point lets callers route a drop to
    different target lists. The Windows callback never touches Tk; a lightweight
    poller delivers batches on the interpreter thread.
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
        proc_ref = proto(wnd_proc)          # keep alive for app lifetime
        SetWL(hwnd, GWL_WNDPROC, ctypes.cast(proc_ref, ctypes.c_void_p))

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


# ---------------- Scrollable GUI helpers ----------------

class AutoScrollbar(tk.Scrollbar):
    def set(self, first, last):
        try:
            first_f = float(first); last_f = float(last)
            if first_f <= 0.0 and last_f >= 1.0:
                self.grid_remove()
            else:
                self.grid()
        except Exception:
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
        self.rowconfigure(0, weight=1); self.columnconfigure(0, weight=1)
        self.inner = tk.Frame(self.canvas)
        self.window_id = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", self._update)
        self.canvas.bind("<Configure>", self._canvas_config)
        self.canvas.bind("<Enter>", self._bind_wheel)
        self.canvas.bind("<Leave>", self._unbind_wheel)
    def _update(self, _event=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
    def _canvas_config(self, event):
        try: self.canvas.itemconfigure(self.window_id, width=max(event.width, self.inner.winfo_reqwidth()))
        except Exception: pass
    def _on_wheel(self, event):
        if getattr(event, 'state', 0) & 0x0001:
            self.canvas.xview_scroll(int(-1*(event.delta/120)), "units")
        else:
            self.canvas.yview_scroll(int(-1*(event.delta/120)), "units")
    def _bind_wheel(self, _event=None):
        self.canvas.bind_all("<MouseWheel>", self._on_wheel)
    def _unbind_wheel(self, _event=None):
        self.canvas.unbind_all("<MouseWheel>")

# ---------------- Spec parsing ----------------

class ReplacementRef(object):
    def __init__(self, repl_index, page_index, size_mode=None):
        self.repl_index = int(repl_index)
        self.page_index = int(page_index)
        self.size_mode = size_mode
    def key(self):
        return (self.repl_index, self.page_index)
    def __repr__(self):
        return "R%d:%d" % (self.repl_index+1, self.page_index+1)

def parse_page_range_token(token, total=None):
    token = (token or "").strip().lower()
    if token in ("", "all"):
        if total is None: raise ValueError("'all' requires page count")
        return list(range(total))
    if token == "first": return [0]
    if token == "last":
        if total is None: raise ValueError("'last' requires page count")
        return [total-1]
    if "-" in token:
        a, b = token.split("-", 1)
        if a.strip() == "last":
            if total is None: raise ValueError("last needs page count")
            av = total
        else: av = int(a)
        if b.strip() == "last":
            if total is None: raise ValueError("last needs page count")
            bv = total
        else: bv = int(b)
        step = 1 if bv >= av else -1
        return [n-1 for n in range(av, bv+step, step) if n >= 1 and (total is None or n <= total)]
    n = int(token)
    if n < 1 or (total is not None and n > total):
        raise ValueError("page %s is out of range" % token)
    return [n-1]

def parse_repl_ref(expr, repl_counts):
    expr = expr.strip()
    opt_mode = None
    if "|" in expr:
        expr, opt_mode = expr.split("|", 1)
        opt_mode = opt_mode.strip().lower()
    m = re.match(r'^R(\d+)\s*:\s*(.+)$', expr, re.I)
    if not m:
        raise ValueError("replacement reference must be like R1:1 or R1:1-3")
    ridx = int(m.group(1)) - 1
    if ridx < 0 or ridx >= len(repl_counts):
        raise ValueError("R%d does not exist" % (ridx+1))
    pages = parse_page_range_token(m.group(2), repl_counts[ridx])
    return ridx, pages, opt_mode

def normalize_size_mode_token(tok):
    if not tok: return None
    t = tok.strip().lower()
    m = {
        "fit": SIZE_FIT,
        "fit_all": SIZE_FIT,
        "fit_entire": SIZE_FIT,
        "fit_v": SIZE_FIT_V,
        "fit_vertical": SIZE_FIT_V,
        "fit_h": SIZE_FIT_H,
        "fit_horizontal": SIZE_FIT_H,
        "crop": SIZE_CROP,
        "replace": SIZE_REPLACE,
        "replace_size": SIZE_REPLACE,
    }
    return m.get(t, tok)

def parse_replacement_spec(text, orig_paths, repl_paths, mode_same=False, allow_reuse_same_original=False):
    """Return mapping: {original_index: {page_index: ReplacementRef}}, warnings list.
    mode_same is kept for backward compatibility but ignored; lines without an O1: block
    are always applied to all originals (backward-compatible with old same-mode specs)."""
    orig_counts = [page_count(p) for p in orig_paths]
    repl_counts = [page_count(p) for p in repl_paths]
    mapping = {i:{} for i in range(len(orig_paths))}
    warnings = []
    current_orig = None
    lines = (text or "").splitlines()
    for no, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if re.match(r'^O\d+\s*:\s*$', line, re.I):
            current_orig = int(re.findall(r'\d+', line)[0]) - 1
            if current_orig < 0 or current_orig >= len(orig_paths):
                raise ValueError("Line %d: O%d does not exist" % (no, current_orig+1))
            continue
        left_part = None
        right_part = None
        explicit_orig = None
        # Single-line individual: O1:5=R1:1
        m = re.match(r'^O(\d+)\s*:\s*(.+)$', line, re.I)
        if m and "=" in m.group(2):
            explicit_orig = int(m.group(1)) - 1
            line2 = m.group(2).strip()
            left_part, right_part = line2.split("=", 1)
        elif "=" in line:
            left_part, right_part = line.split("=", 1)
        else:
            raise ValueError("Line %d: missing '='" % no)
        targets = []
        if explicit_orig is not None:
            if explicit_orig < 0 or explicit_orig >= len(orig_paths):
                raise ValueError("Line %d: O%d does not exist" % (no, explicit_orig+1))
            targets = [explicit_orig]
        elif current_orig is not None:
            targets = [current_orig]
        else:
            # No O1: block header - apply to all originals (backward compatible)
            targets = list(range(len(orig_paths)))
        ridx, repl_pages, opt_mode = parse_repl_ref(right_part, repl_counts)
        opt_mode = normalize_size_mode_token(opt_mode)
        for oi in targets:
            orig_pages = parse_page_range_token(left_part, orig_counts[oi])
            if len(orig_pages) != len(repl_pages):
                raise ValueError("Line %d: range length mismatch for O%d (%d original page(s), %d replacement page(s))" % (no, oi+1, len(orig_pages), len(repl_pages)))
            used_repl = {}
            for op, rp in zip(orig_pages, repl_pages):
                if op in mapping[oi]:
                    warnings.append("O%d page %d is mapped more than once; later mapping wins." % (oi+1, op+1))
                if not allow_reuse_same_original:
                    k = (ridx, rp)
                    if k in used_repl:
                        raise ValueError("Line %d: replacement R%d:%d reused inside O%d. Enable reuse option if intended." % (no, ridx+1, rp+1, oi+1))
                    # Also check already assigned earlier in same original.
                    for existing in mapping[oi].values():
                        if existing.key() == k:
                            raise ValueError("Line %d: replacement R%d:%d reused inside O%d. Enable reuse option if intended." % (no, ridx+1, rp+1, oi+1))
                    used_repl[k] = True
                mapping[oi][op] = ReplacementRef(ridx, rp, opt_mode)
    return mapping, warnings

def mapping_to_spec(mapping, mode_same=False):
    lines = []
    for oi in sorted(mapping):
        lines.append("O%d:" % (oi+1))
        for op in sorted(mapping[oi]):
            rr = mapping[oi][op]
            tail = ""
            if rr.size_mode:
                inv = {SIZE_FIT:"fit", SIZE_FIT_V:"fit_v", SIZE_FIT_H:"fit_h", SIZE_CROP:"crop", SIZE_REPLACE:"replace_size"}
                tail = "|" + inv.get(rr.size_mode, rr.size_mode)
            lines.append("%d=R%d:%d%s" % (op+1, rr.repl_index+1, rr.page_index+1, tail))
        lines.append("")
    return "\n".join(lines).strip()

# ---------------- PDF Replacement Engine ----------------
# [Phase 3 licensing swap - PageReplacer full swap]
# The engine below is the pypdf / PDFium port of the original MuPDF
# engine. The graft is the hand-built Form XObject measured as option B
# in bench_graft (RESULTS.md): A and B were pixel-identical on all 19
# mapped pages, and B keeps the original's object shape (source content
# stream carried byte-identical inside a Form XObject, source resources
# isolated under the form, one explicit placement matrix at draw time).
# Three measured defects of the original are fixed here, with Eva's
# approval (QUALITY_GATE rule 3; numbers in bench_graft/RESULTS.md):
#   1. rotated-source grafts are no longer clipped (MuPDF's
#      show_pdf_page wrapper BBox sat in a shifted frame and cut
#      ~31-33% of the ink on rotated sources);
#   2. the clone path no longer loses stored widget appearance images
#      (the repair helper's unconditional /NeedAppearances=true side
#      effect is not reproduced - see
#      repair_missing_short_field_calculations);
#   3. SIZE_REPLACE widget rects are written in true PDF coordinates
#      (the original wrote MuPDF display-frame numbers into /Rect,
#      landing widgets vertically mirrored).
# The geometry helpers keep the original's numeric conventions exactly
# (probed against the original: _display_rect, _display_to_unrotated_rect
# and _placement_for_pages return the same numbers the MuPDF versions
# returned); only the final widget-rect write converts frames (fix 3).

class _Rect(object):
    """Plain (x0, y0, x1, y1) rectangle with the attribute surface the
    geometry helpers use (.x0/.y0/.x1/.y1/.width/.height). Replaces
    MuPDF Rect in the ported geometry layer."""

    __slots__ = ("x0", "y0", "x1", "y1")

    def __init__(self, x0, y0=None, x1=None, y1=None):
        if y0 is None and x1 is None and y1 is None:
            x0, y0, x1, y1 = x0
        self.x0 = float(x0)
        self.y0 = float(y0)
        self.x1 = float(x1)
        self.y1 = float(y1)

    @property
    def width(self):
        return self.x1 - self.x0

    @property
    def height(self):
        return self.y1 - self.y0

    def __iter__(self):
        return iter((self.x0, self.y0, self.x1, self.y1))

    def __eq__(self, other):
        try:
            return tuple(self) == tuple(other)
        except Exception:
            return NotImplemented

    def __ne__(self, other):
        eq = self.__eq__(other)
        return eq if eq is NotImplemented else not eq

    __hash__ = None

    def __repr__(self):
        return "_Rect(%g, %g, %g, %g)" % (self.x0, self.y0, self.x1, self.y1)


def _page_raw_size(page):
    """(width, height) of a pypdf page's mediabox, unrotated."""
    mb = page.mediabox
    return float(mb.width), float(mb.height)


def _normalized_rotation(page):
    """Return a page rotation normalized to 0 / 90 / 180 / 270."""
    try:
        return int(page.get("/Rotate", 0) or 0) % 360
    except Exception:
        return 0


def _display_rect(page):
    """Return the visible page rectangle in rotated / viewer coordinates."""
    w, h = _page_raw_size(page)
    if _normalized_rotation(page) in (90, 270):
        w, h = h, w
    return _Rect(0, 0, w, h)


def _display_to_unrotated_rect(page, display_rect):
    """Convert a visible rectangle to the unrotated PDF coordinate system.

    Exact port of the original's derotation-matrix transform (the MuPDF
    derotation matrices for a raw w x h page are: rot 0 identity;
    rot 90 (x, y) -> (y, h - x); rot 180 (x, y) -> (w - x, h - y);
    rot 270 (x, y) -> (w - y, x) - probed against the original).
    """
    w, h = _page_raw_size(page)
    rot = _normalized_rotation(page)
    r = _Rect(display_rect)
    pts = []
    for (x, y) in ((r.x0, r.y0), (r.x0, r.y1), (r.x1, r.y0), (r.x1, r.y1)):
        if rot == 90:
            nx, ny = y, h - x
        elif rot == 180:
            nx, ny = w - x, h - y
        elif rot == 270:
            nx, ny = w - y, x
        else:
            nx, ny = x, y
        pts.append((nx, ny))
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return _Rect(min(xs), min(ys), max(xs), max(ys))


def _placement_for_pages(target_page, source_page, mode):
    """Return an unrotated destination rectangle and rotation compensation."""
    display_dest = fit_rect(_display_rect(target_page),
                            _display_rect(source_page), mode)
    unrotated_dest = _display_to_unrotated_rect(target_page, display_dest)
    rotation = (_normalized_rotation(source_page) -
                _normalized_rotation(target_page)) % 360
    return unrotated_dest, rotation


def fit_rect(orig_rect, repl_rect, mode):
    ow, oh = float(orig_rect.width), float(orig_rect.height)
    rw, rh = float(repl_rect.width), float(repl_rect.height)
    if rw <= 0 or rh <= 0:
        return _Rect(0, 0, ow, oh)
    if mode == SIZE_FIT_V:
        scale = oh / rh
    elif mode == SIZE_FIT_H:
        scale = ow / rw
    elif mode == SIZE_CROP:
        scale = max(ow / rw, oh / rh)
    else:
        scale = min(ow / rw, oh / rh)
    nw, nh = rw * scale, rh * scale
    x0 = (ow - nw) / 2.0
    y0 = (oh - nh) / 2.0
    return _Rect(x0, y0, x0 + nw, y0 + nh)


# --- Placement matrix (bench_graft option B, measured) ----------------
# Affine matrices as (a, b, c, d, e, f): x' = a x + c y + e,
# y' = b x + d y + f, in PDF user-space coordinates unless the matrix
# is a raw->screen transform (screen = display coords: origin top-left
# of the displayed page, y down, points).

def _compose(m1, m2):
    """Apply m2 first, then m1."""
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (a1 * a2 + c1 * b2, b1 * a2 + d1 * b2,
            a1 * c2 + c1 * d2, b1 * c2 + d1 * d2,
            a1 * e2 + c1 * f2 + e1, b1 * e2 + d1 * f2 + f1)


def _invert(m):
    a, b, c, d, e, f = m
    det = a * d - b * c
    ia, ib, ic, id_ = d / det, -b / det, -c / det, a / det
    return (ia, ib, ic, id_, -(ia * e + ic * f), -(ib * e + id_ * f))


def _apply(m, x, y):
    a, b, c, d, e, f = m
    return (a * x + c * y + e, b * x + d * y + f)


def _raw_to_screen(w, h, rot):
    """PDF raw user space (mediabox origin 0, size w x h) -> display
    (screen) coordinates for a page with the given /Rotate."""
    if rot == 90:
        return (0, 1, 1, 0, 0, 0)          # X = y,        Y = x
    if rot == 180:
        return (-1, 0, 0, 1, w, 0)         # X = w - x,    Y = y
    if rot == 270:
        return (0, -1, -1, 0, h, w)       # X = h - y,    Y = w - x
    return (1, 0, 0, -1, 0, h)             # X = x,        Y = h - y


def _disp_size(page):
    w, h = _page_raw_size(page)
    if _normalized_rotation(page) in (90, 270):
        return (h, w)
    return (w, h)


def _fit_rect_disp(ow, oh, rw, rh, mode):
    """Mirror of fit_rect, on plain display sizes."""
    if rw <= 0 or rh <= 0:
        return (0.0, 0.0, ow, oh)
    if mode == SIZE_FIT_V:
        s = oh / rh
    elif mode == SIZE_FIT_H:
        s = ow / rw
    elif mode == SIZE_CROP:
        s = max(ow / rw, oh / rh)
    else:
        s = min(ow / rw, oh / rh)
    nw, nh = rw * s, rh * s
    return ((ow - nw) / 2.0, (oh - nh) / 2.0,
            (ow + nw) / 2.0, (oh + nh) / 2.0)


def placement_matrix(tpage, spage, mode):
    """Matrix P mapping source raw user space -> target raw user space
    so the displayed result equals the original's display-space fit:
    screen_t(P(p)) = fit(screen_s(p)). Measured in bench_graft: this
    is the placement the B graft draws with; it reproduces the
    original's placements where the original is correct and fixes the
    rotated-source clipping (header, fix 1)."""
    tw, th = _page_raw_size(tpage)
    sw, sh = _page_raw_size(spage)
    trot, srot = _normalized_rotation(tpage), _normalized_rotation(spage)
    tdw, tdh = _disp_size(tpage)
    sdw, sdh = _disp_size(spage)
    dx0, dy0, dx1, dy1 = _fit_rect_disp(tdw, tdh, sdw, sdh, mode)
    sx = (dx1 - dx0) / sdw
    sy = (dy1 - dy0) / sdh
    m_fit = (sx, 0, 0, sy, dx0, dy0)
    m_s = _raw_to_screen(sw, sh, srot)
    m_t_inv = _invert(_raw_to_screen(tw, th, trot))
    return _compose(m_t_inv, _compose(m_fit, m_s))


def _frame_rotate_point(x, y, w, h, rot):
    """The original's MuPDF rotation_matrix (unrotated MuPDF frame ->
    display frame) applied to one point of a raw w x h page."""
    if rot == 90:
        return (h - y, x)
    if rot == 180:
        return (w - x, h - y)
    if rot == 270:
        return (y, w - x)
    return (x, y)


def _capture_widget_rects(page):
    """Capture raw and displayed rectangles for every retained widget.

    Returns (annot_ref, raw, shown) triples whose numeric values match
    the original's (xref, raw, shown): raw is the widget rect in the
    original's MuPDF frame (y down from the top of the unrotated page,
    converted from the PDF /Rect), shown is raw rotated into display
    coordinates by the MuPDF rotation matrix. annot_ref is the pypdf
    IndirectObject of the widget annotation (the pypdf analogue of
    the original's int xref).
    """
    captured = []
    try:
        w, h = _page_raw_size(page)
        rot = _normalized_rotation(page)
        annots = page.get("/Annots")
        if not annots:
            return captured
        for ref in list(annots):
            try:
                annot = ref.get_object()
                if annot.get("/Subtype") != "/Widget":
                    continue
                r = [float(v) for v in annot["/Rect"]]
                raw = _Rect(r[0], h - r[3], r[2], h - r[1])
                pts = [_frame_rotate_point(px, py, w, h, rot)
                       for (px, py) in ((raw.x0, raw.y0), (raw.x0, raw.y1),
                                        (raw.x1, raw.y0), (raw.x1, raw.y1))]
                xs = [p[0] for p in pts]
                ys = [p[1] for p in pts]
                shown = _Rect(min(xs), min(ys), max(xs), max(ys))
                captured.append((ref, raw, shown))
            except Exception:
                continue
    except Exception:
        pass
    return captured


def _scale_widget_rects_after_page_resize(writer, page_index, captured,
                                           old_display_rect, new_display_rect,
                                           log_func=None):
    """Move widget centres proportionally in visible coordinates.

    Visible widget width and height stay unchanged. Rect is written
    directly, avoiding widget.update(), which can replace inherited
    orientation, font, alignment, and appearance data.

    Port note (approved fix 3): the original computed the new rect in
    the MuPDF frame and wrote those numbers straight into the PDF
    /Rect, which lands widgets vertically mirrored (MuPDF frame is
    y-down, /Rect is y-up). This port converts the MuPDF-frame result
    back to true PDF coordinates before writing - the bench_graft
    ground-truth numbers ([5.8 297.8 205.8 321.8] for the Name field)
    are what this produces.
    """
    if (not captured or old_display_rect.width <= 0 or
            old_display_rect.height <= 0):
        return 0
    sx = float(new_display_rect.width) / float(old_display_rect.width)
    sy = float(new_display_rect.height) / float(old_display_rect.height)
    page = writer.pages[page_index]
    raw_w, raw_h = _page_raw_size(page)
    moved = 0
    for ref, _raw, shown in captured:
        width, height = float(shown.width), float(shown.height)
        cx = ((shown.x0 + shown.x1) / 2.0) * sx
        cy = ((shown.y0 + shown.y1) / 2.0) * sy
        x0 = min(max(0.0, cx - width / 2.0),
                 max(0.0, float(new_display_rect.width) - width))
        y0 = min(max(0.0, cy - height / 2.0),
                 max(0.0, float(new_display_rect.height) - height))
        shown_new = _Rect(x0, y0,
                          min(float(new_display_rect.width), x0 + width),
                          min(float(new_display_rect.height), y0 + height))
        raw_new = _display_to_unrotated_rect(page, shown_new)
        if raw_new.width < 1 or raw_new.height < 1:
            continue
        # MuPDF frame (y down from the top) -> PDF /Rect (y up):
        pdf_rect = (raw_new.x0, raw_h - raw_new.y1,
                    raw_new.x1, raw_h - raw_new.y0)
        try:
            annot = ref.get_object()
            annot[NameObject("/Rect")] = ArrayObject(
                [FloatObject(v) for v in pdf_rect])
            moved += 1
        except Exception as exc:
            if log_func:
                log_func("Could not reposition form field: %s" % (exc,))
    return moved


def _resize_page_keep_rotation(page, wanted_display_rect):
    """Match visible page size without changing the original page /Rotate."""
    rot = _normalized_rotation(page)
    dw, dh = float(wanted_display_rect.width), float(wanted_display_rect.height)
    raw_w, raw_h = (dh, dw) if rot in (90, 270) else (dw, dh)
    raw_box = _Rect(0, 0, raw_w, raw_h)
    box = RectangleObject((0, 0, raw_w, raw_h))
    page.mediabox = box
    page.cropbox = RectangleObject((0, 0, raw_w, raw_h))
    return raw_box


def clear_page_contents(writer, page):
    """Detach this page from old streams without modifying shared objects."""
    empty = DecodedStreamObject()
    empty.set_data(b"")
    ref = writer._add_object(empty)
    page[NameObject("/Contents")] = ref
    return int(ref.idnum)


# ---------------- Unused resource trimming ----------------

# PDF "Do" operators and indirect references inside resource dictionaries.
_PDF_DO_RE = re.compile(rb"/([^\s/<>\[\](){}%]+)\s+Do(?![A-Za-z0-9])")
_PDF_REF_RE = re.compile(r"/([^\s/<>\[\](){}%]+)\s+(\d+)\s+0\s+R")
_PDF_ANY_REF_RE = re.compile(r"(\d+)\s+0\s+R")


# --- Phase 2c migration: shared PDF engine helpers (see header) ---
from workbench.core.pdf_engine_helpers import (
    _drawn_names,
    _content_drawn_names,
    _inherited_drawn_names,
    _shared_resource_counts,
    _resource_dict_text,
)




# --- Phase 2d migration: shared PDF engine helper (see header) ---
from workbench.core.pdf_engine_helpers import _appearance_drawn_names


# --- Phase 3 licensing swap: pypdf plumbing for the prune family ----
# The drawn-names analysis above is renderer-independent and stays in
# core; the functions below are the pypdf object-access mirrors of the
# MuPDF surface those helpers used, following the PageEditor optimise
# port pattern (plus the bench_graft guard for pages whose /Resources
# has no /XObject entry at all).

def _pypdf_stream_bytes(obj):
    try:
        return obj.get_data() or b""
    except Exception:
        return b""


def _pypdf_is_stream(obj):
    return isinstance(obj, StreamObject)


def _pypdf_appearance_names(annot):
    """Mirror of _appearance_drawn_names for one pypdf annotation:
    names drawn by AP/N, AP/R, AP/D streams that carry no /Resources
    of their own."""
    names = set()
    try:
        ap = annot.get("/AP")
        if ap is None:
            return names
        ap = ap.get_object()
        for key in ("/N", "/R", "/D"):
            val = ap.get(key)
            if val is None:
                continue
            val = val.get_object()
            streams = []
            if _pypdf_is_stream(val):
                streams = [val]
            elif hasattr(val, "keys"):
                streams = [v.get_object() for v in val.values()
                           if _pypdf_is_stream(v.get_object())]
            for s in streams:
                res = s.get("/Resources")
                if res is not None and not isinstance(res, NullObject):
                    continue  # appearance resolves against its own resources
                names |= _drawn_names(_pypdf_stream_bytes(s))
    except Exception:
        pass
    return names


def _pypdf_inherited_names(entries, depth=0):
    """Mirror of _inherited_drawn_names on pypdf objects. entries is a
    list of (name, xobject)."""
    if depth > 8:
        return set()
    names = set()
    by_name = dict(entries)
    for name, obj in entries:
        try:
            if obj.get("/Subtype") != "/Form":
                continue
            res = obj.get("/Resources")
            if res is not None and not isinstance(res, NullObject):
                continue
            used = _drawn_names(_pypdf_stream_bytes(obj))
        except Exception:
            continue
        names |= used
        children = [(c, by_name[c]) for c in used if c in by_name]
        if children:
            names |= _pypdf_inherited_names(children, depth + 1)
    return names


def _pypdf_refkey(obj):
    if isinstance(obj, IndirectObject):
        return (obj.idnum, obj.generation)
    return None


def _pypdf_resource_counts(pages):
    """Mirror of _shared_resource_counts on pypdf page objects.
    Returns (resource_count, xobject_count, page_info); page_info has
    one dict per page with its raw /Resources and /XObject entries."""
    resource_count, xobject_count = {}, {}
    page_info = []
    for page in pages:
        res_raw = page.raw_get("/Resources")
        info = {"page": page, "res_raw": res_raw, "xo_raw": None}
        k = _pypdf_refkey(res_raw)
        if k is not None:
            resource_count[k] = resource_count.get(k, 0) + 1
        res_obj = res_raw.get_object() if res_raw is not None else None
        if res_obj is not None:
            xo_raw = None
            if hasattr(res_obj, "raw_get"):
                try:
                    xo_raw = res_obj.raw_get("/XObject")
                except Exception:
                    xo_raw = None  # bench_graft guard: no /XObject entry
            info["xo_raw"] = xo_raw
            k2 = _pypdf_refkey(xo_raw)
            if k2 is not None:
                xobject_count[k2] = xobject_count.get(k2, 0) + 1
        page_info.append(info)
    return resource_count, xobject_count, page_info


def prune_unused_page_objects(writer, page, include_annots=True, counts=None):
    """Drop /XObject entries that nothing on this page actually draws.

    Replacement PDFs produced by repeated flattening keep image objects in the
    page /Resources dictionary long after their content stopped drawing them.
    show_pdf_page() and insert_pdf() copy that whole dictionary, so the dead
    images travel into the output and garbage collection cannot drop them.

    This only rewrites resource dictionaries, in place, and never touches page
    content, annotations or appearance streams. Shared dictionaries are left
    alone. Removed objects become unreachable and are collected on save.
    Returns the number of removed entries.

    pypdf port (Phase 3 licensing swap): the drawn-names analysis is the
    same core logic the original version used; only the object plumbing
    is pypdf. `writer` is the PdfWriter holding the page; `counts` is
    the _pypdf_resource_counts triple for the writer's pages.
    """
    if counts is None:
        counts = _pypdf_resource_counts(list(writer.pages))
    resource_count, xobject_count, page_info = counts
    info = None
    for cand in page_info:
        if cand["page"] is page:
            info = cand
            break
    if info is None:
        return 0
    res_raw = info["res_raw"]
    if res_raw is None:
        return 0
    rk = _pypdf_refkey(res_raw)
    if rk is not None and resource_count.get(rk, 0) > 1:
        return 0  # shared /Resources dictionary: left alone, as before
    xo_raw = info["xo_raw"]
    if xo_raw is None:
        return 0
    xk = _pypdf_refkey(xo_raw)
    if xk is not None and xobject_count.get(xk, 0) > 1:
        return 0  # shared /XObject dictionary: left alone, as before
    xo_dict = xo_raw.get_object()
    if not hasattr(xo_dict, "keys"):
        return 0
    used = set()
    try:
        contents = page.get_contents()
        if contents is not None:
            used |= _drawn_names(contents.get_data() or b"")
    except Exception:
        pass
    if include_annots:
        try:
            annots = page.get("/Annots")
            if annots:
                for annot in annots:
                    used |= _pypdf_appearance_names(annot.get_object())
        except Exception:
            pass
    entries = []
    for key in list(xo_dict.keys()):
        try:
            entries.append((str(key)[1:], xo_dict[key].get_object()))
        except Exception:
            pass
    if not entries:
        return 0
    used |= _pypdf_inherited_names(
        [e for e in entries if e[0] in used])
    keep = {e[0] for e in entries if e[0] in used}
    dropped = 0
    for name, _obj in entries:
        if name not in keep:
            try:
                del xo_dict[NameObject("/" + name)]
                dropped += 1
            except Exception:
                pass
    return dropped


def prune_document_unused_objects(writer):
    """Trim unused image resources on every page (used by Clean compression)."""
    pages = list(writer.pages)
    counts = _pypdf_resource_counts(pages)
    removed = 0
    for page in pages:
        removed += prune_unused_page_objects(writer, page, True, counts)
    return removed


def _graft_page_b(writer, tpage, spage, mode):
    """Graft spage onto tpage as a hand-built Form XObject (option B).

    The source page's content stream is carried byte-identical inside
    the Form XObject (source resources cloned under the form), and the
    target page draws it with `q <P> cm /FmGraft Do Q` where P is
    placement_matrix(). This mirrors the object shape of the original
    MuPDF show_pdf_page graft without its rotated-source BBox defect.
    """
    p = placement_matrix(tpage, spage, mode)
    form = StreamObject()
    try:
        data = spage.get_contents().get_data()
    except Exception:
        data = b""
    form.set_data(data or b"")
    mb = spage.mediabox
    form.update({
        NameObject("/Type"): NameObject("/XObject"),
        NameObject("/Subtype"): NameObject("/Form"),
        NameObject("/FormType"): NumberObject(1),
        NameObject("/BBox"): ArrayObject(
            [FloatObject(float(v)) for v in
             (mb.left, mb.bottom, mb.right, mb.top)]),
        NameObject("/Matrix"): ArrayObject(
            [FloatObject(v) for v in (1, 0, 0, 1, 0, 0)]),
    })
    res = spage.get("/Resources")
    if res is not None:
        form[NameObject("/Resources")] = res.get_object().clone(writer)
    form_ref = writer._add_object(form)
    res_t = tpage.get("/Resources")
    res_t = res_t.get_object() if res_t is not None else DictionaryObject()
    tpage[NameObject("/Resources")] = res_t
    xo = res_t.get("/XObject")
    xo = xo.get_object() if xo is not None else DictionaryObject()
    res_t[NameObject("/XObject")] = xo
    name = "/FmGraft"
    n = 0
    while NameObject(name) in xo:
        n += 1
        name = "/FmGraft%d" % n
    xo[NameObject(name)] = form_ref

    def _num(v):
        # PDF numbers have no exponent form; %r on float dust like
        # 8.2e-06 produces exactly that and strict parsers (MuPDF)
        # reject the stream. Fixed-point, trimmed (bench_graft lesson).
        s = ("%.6f" % float(v)).rstrip("0").rstrip(".")
        return s if s not in ("", "-0") else "0"

    ops = ("q %s %s %s %s %s %s cm %s Do Q"
           % (tuple(_num(v) for v in p) + (name,))).encode()
    existing = b""
    contents = tpage.get("/Contents")
    if contents is not None:
        obj = contents.get_object()
        if hasattr(obj, "get_data"):
            existing = obj.get_data() or b""
    stream = DecodedStreamObject()
    stream.set_data(existing + b"\n" + ops)
    tpage[NameObject("/Contents")] = writer._add_object(stream)


def _swap_page_into(writer, idx, spage):
    """Put spage into the writer's page tree at slot idx (clone-path
    SIZE_REPLACE). Also registers the swapped-in page's root fields in
    the document AcroForm /Fields - MuPDF's insert_pdf does this for
    source fields, and without it the widgets are on the page but
    invisible to AcroForm-driven readers (bench_graft measurement)."""
    new_page = writer.add_page(spage)
    pages = writer._pages.get_object()
    kids = pages["/Kids"]
    new_ref = kids[len(kids) - 1]
    del kids[len(kids) - 1]
    kids[idx] = new_ref
    pages[NameObject("/Count")] = NumberObject(len(kids))
    new_page[NameObject("/Parent")] = writer._pages
    annots = new_page.get("/Annots")
    if annots is not None:
        root = writer._root_object
        acro = root.get("/AcroForm")
        if acro is None:
            acro = DictionaryObject()
            acro[NameObject("/Fields")] = ArrayObject()
            root[NameObject("/AcroForm")] = writer._add_object(acro)
        acro = acro.get_object()
        fields = acro.get("/Fields")
        if fields is None:
            fields = ArrayObject()
            acro[NameObject("/Fields")] = fields
        have = {(r.idnum, r.generation) for r in fields
                if hasattr(r, "idnum")}
        for annot_ref in list(annots.get_object()):
            annot = annot_ref.get_object()
            if annot.get("/Subtype") != "/Widget":
                continue
            node_ref, node = annot_ref, annot
            while node.get("/Parent") is not None:
                node_ref = node["/Parent"]
                node = node_ref.get_object()
            if node.get("/T") is None and node.get("/FT") is None:
                continue
            key = (node_ref.idnum, node_ref.generation) \
                if hasattr(node_ref, "idnum") else None
            if key is not None and key not in have:
                fields.append(node_ref)
                have.add(key)
    return new_page


def _replace_page_with_inserted_pdf(outdoc, page_index, rdoc, repl_page_index):
    """Replace one complete page while retaining all other pages in outdoc."""
    page_index = int(page_index)
    return _swap_page_into(outdoc, page_index,
                           rdoc.pages[int(repl_page_index)])

def remove_page_annots(page):
    try:
        if page.get("/Annots") is not None:
            del page[NameObject("/Annots")]
    except Exception:
        pass

def replace_pdf_visual(orig_path, repl_paths, page_map, out_path, default_size_mode, replace_annots=False, optimize_mode=PDF_OPTIMIZE_SAFE, log_func=None):
    def log(msg):
        if log_func: log_func(msg)
    default_size_mode = default_size_mode if default_size_mode in SIZE_VALUES else SIZE_FIT
    if not page_map:
        shutil.copy2(orig_path, out_path)
        return
    # Annotation/form replacement and in-place replacement both work on
    # one whole-document clone in a PdfWriter. (The original edited the
    # document in place in one path and cloned it with a single
    # insert_pdf in the other; bench_graft measured the whole-document
    # pypdf append clone equivalent - page tree unfragmented, shared
    # AcroForm parents and cross-page field relationships intact.)
    writer = PdfWriter()
    writer.append(PdfReader(orig_path))
    repl_writers = {}

    def repl_writer(rpath):
        if rpath not in repl_writers:
            w = PdfWriter()
            w.append(PdfReader(rpath))
            # Widgets carry /P back-references to their pages, so a page
            # copy can drag in every page of the source document. Trim
            # the whole replacement document once to keep those pages
            # from bringing their dead images along.
            try:
                removed = prune_document_unused_objects(w)
                if removed:
                    log("Replacement %s: detached %d unused resource entries." %
                        (os.path.basename(rpath), removed))
            except Exception:
                pass
            repl_writers[rpath] = w
        return repl_writers[rpath]

    try:
        out_counts = _pypdf_resource_counts(list(writer.pages))
        for i in sorted(page_map):
            if i < 0 or i >= len(writer.pages):
                continue
            rr = page_map[i]
            rpath = repl_paths[rr.repl_index]
            rdoc = repl_writer(rpath)
            if rr.page_index < 0 or rr.page_index >= len(rdoc.pages):
                raise ValueError("Replacement page R%d:%d is out of range" %
                                 (rr.repl_index+1, rr.page_index+1))
            mode = rr.size_mode or default_size_mode
            rp = rdoc.pages[rr.page_index]
            if replace_annots and mode == SIZE_REPLACE:
                _replace_page_with_inserted_pdf(writer, i, rdoc, rr.page_index)
                continue
            page = writer.pages[i]
            captured_widgets = []
            if not replace_annots and mode == SIZE_REPLACE:
                old_display_rect = _display_rect(page)
                captured_widgets = _capture_widget_rects(page)
                try:
                    _resize_page_keep_rotation(page, _display_rect(rp))
                    new_display_rect = _display_rect(page)
                    moved = _scale_widget_rects_after_page_resize(
                        writer, i, captured_widgets,
                        old_display_rect, new_display_rect, log)
                    if moved:
                        log("Repositioned %d original form field(s) on resized page %d without changing page rotation." %
                            (moved, i + 1))
                except Exception as exc:
                    log("Page-size/form-field adjustment warning on page %d: %s" %
                        (i + 1, exc))
            rect, placement_rotation = _placement_for_pages(page, rp, mode)
            clear_page_contents(writer, page)
            # Old page resources are still attached after clearing
            # /Contents; detach the images nothing draws any more.
            prune_unused_page_objects(writer, page, True, out_counts)
            _graft_page_b(writer, page, rp, mode)
            log("Page %d orientation: target /Rotate=%d, source /Rotate=%d, compensation=%d." %
                (i + 1, _normalized_rotation(page),
                 _normalized_rotation(rp), placement_rotation))
        repair_missing_short_field_calculations(writer, log)
        save_doc(writer, out_path, optimize_mode)
    finally:
        for w in repl_writers.values():
            try: w.close()
            except Exception: pass
        try: writer.close()
        except Exception: pass

def _optimise_a_file(path, prune_first=False):
    """The measured pypdf optimise (bench option A) applied to a file:
    prune (Clean only, mirroring the original save_doc), the
    garbage=4-analogue orphan/duplicate removal on small/medium files,
    single-stream-only content compression (bench_optimise hazard fix),
    and keep-only-if-smaller. Returns True if the file was replaced."""
    try:
        src_size = os.path.getsize(path)
    except Exception:
        return False
    tmp = path + ".__optimized__.pdf"
    try:
        try:
            if os.path.exists(tmp): os.remove(tmp)
        except Exception:
            pass
        writer = PdfWriter(clone_from=path)
        try:
            npages = len(writer.pages)
        except Exception:
            npages = 0
        heavy = src_size <= 50 * 1024 * 1024 and npages <= 500
        if prune_first:
            try:
                prune_document_unused_objects(writer)
            except Exception:
                pass
        if heavy:
            try:
                writer.compress_identical_objects(
                    remove_duplicates=True, remove_unreferenced=True)
            except Exception:
                pass
        for page in writer.pages:
            try:
                if isinstance(page.raw_get("/Contents"), ArrayObject):
                    continue
                page.compress_content_streams()
            except Exception:
                pass
        with open(tmp, "wb") as fh:
            writer.write(fh)
        writer.close()
        new_size = os.path.getsize(tmp)
        if src_size and new_size >= src_size:
            try: os.remove(tmp)
            except Exception: pass
            return False
        os.replace(tmp, path)
        return True
    except Exception:
        try:
            if os.path.exists(tmp): os.remove(tmp)
        except Exception: pass
        return False


def save_doc(writer, out_path, optimize_mode):
    tmp = out_path + ".__tmp__.pdf"
    try:
        if os.path.exists(tmp): os.remove(tmp)
    except Exception: pass
    with open(tmp, "wb") as fh:
        writer.write(fh)
    if optimize_mode != PDF_OPTIMIZE_NONE:
        if optimize_mode == PDF_OPTIMIZE_CLEAN:
            # The original's clean pass shrinks these files too, but can
            # leave PDFs that Adobe Reader renders without their images,
            # so only trim unused image resources and otherwise save
            # normally (here: prune inside the pypdf optimise pass).
            _optimise_a_file(tmp, prune_first=True)
        else:
            _optimise_a_file(tmp, prune_first=False)
    try:
        if os.path.exists(out_path): os.remove(out_path)
    except Exception: pass
    os.replace(tmp, out_path)


# ---------------- Preview helpers ----------------

def _render_pdf_page_to_png(path, page_index, zoom, out):
    """Render one page of a PDF file to a PNG file with PDFium."""
    doc = pdfium.PdfDocument(path)
    try:
        try:
            doc.init_forms()
        except Exception:
            pass
        page = doc[page_index]
        bitmap = page.render(scale=float(zoom))
        img = bitmap.to_pil().convert("RGB")
        img.save(out)
    finally:
        doc.close()


def render_page_image(path, page_index, max_w=420, max_h=560):
    if pdfium is None: return None, None
    fd, out = tempfile.mkstemp(prefix=".__replacer_preview_", suffix=".png")
    os.close(fd)
    try:
        try: os.remove(out)
        except Exception: pass
        reader = PdfReader(path)
        page = reader.pages[page_index]
        r = _display_rect(page)
        z = min(float(max_w)/max(1.0, r.width), float(max_h)/max(1.0, r.height))
        z = max(0.05, min(3.0, z))
        _render_pdf_page_to_png(path, page_index, z, out)
        img = tk.PhotoImage(file=out)
        return img, out
    except Exception:
        try:
            if os.path.exists(out): os.remove(out)
        except Exception: pass
        return None, None


def render_replacement_preview(orig_path, orig_page, repl_path, repl_page, size_mode, max_w=420, max_h=560):
    """Render the mapped result so fit / vertical / horizontal / crop / replace-size is visible."""
    if pdfium is None: return None, None
    fd, out = tempfile.mkstemp(prefix=".__replacer_mapped_preview_", suffix=".png")
    os.close(fd)
    fd2, tmp_pdf = tempfile.mkstemp(prefix=".__replacer_mapped_preview_", suffix=".pdf")
    os.close(fd2)
    try:
        try: os.remove(out)
        except Exception: pass
        try: os.remove(tmp_pdf)
        except Exception: pass
        ordr = PdfReader(orig_path); rdr = PdfReader(repl_path)
        op = ordr.pages[orig_page]; rp = rdr.pages[repl_page]
        mode = size_mode if size_mode in SIZE_VALUES else SIZE_FIT
        tmp_writer = PdfWriter()
        if mode == SIZE_REPLACE:
            disp = _display_rect(rp)
        else:
            disp = _display_rect(op)
        page = tmp_writer.add_blank_page(width=disp.width, height=disp.height)
        _graft_page_b(tmp_writer, page, rp, mode)
        with open(tmp_pdf, "wb") as fh:
            tmp_writer.write(fh)
        tmp_writer.close()
        z = min(float(max_w)/max(1.0, disp.width), float(max_h)/max(1.0, disp.height))
        z = max(0.05, min(3.0, z))
        _render_pdf_page_to_png(tmp_pdf, 0, z, out)
        img = tk.PhotoImage(file=out)
        return img, out
    except Exception:
        try:
            if os.path.exists(out): os.remove(out)
        except Exception: pass
        return None, None
    finally:
        try:
            if os.path.exists(tmp_pdf): os.remove(tmp_pdf)
        except Exception: pass

def _doc_acroform_xref(writer):
    """Object number of the document AcroForm when it is an indirect
    object (the pypdf analogue of the original's MuPDF xref), else None."""
    try:
        raw = writer._root_object.raw_get("/AcroForm")
        if isinstance(raw, IndirectObject):
            return int(raw.idnum)
    except Exception:
        pass
    return None

def _pdf_escape_literal(value):
    return str(value).replace('\\', '\\\\').replace('(', '\\(').replace(')', '\\)')

def _field_name(annot):
    """Full (dotted) field name of a widget annotation, walking the
    /Parent chain - the pypdf analogue of MuPDF's widget.field_name."""
    parts = []
    node = annot
    seen = 0
    while node is not None and seen < 32:
        seen += 1
        try:
            t = node.get("/T")
        except Exception:
            t = None
        if t is not None:
            parts.append(str(t))
        parent = node.get("/Parent") if hasattr(node, "get") else None
        node = parent.get_object() if parent is not None else None
    parts.reverse()
    return ".".join(parts) if parts else None

def _calc_js(annot):
    """The widget's /AA/C JavaScript text (MuPDF's widget.script_calc)."""
    try:
        aa = annot.get("/AA")
        if aa is None:
            return ""
        c = aa.get_object().get("/C")
        if c is None:
            return ""
        js = c.get_object().get("/JS")
        return str(js) if js is not None else ""
    except Exception:
        return ""

def repair_missing_short_field_calculations(writer, log_func=None):
    """Restore missing Short X calculations with a real low-level /AA/C action.

    pypdf port (Phase 3 licensing swap). One deliberate difference from
    the original, approved as bug fix 2 (see the engine header): the
    original set /NeedAppearances=true (and rewrote /CO) whenever the
    AcroForm was an indirect object - which is always the case after
    its insert_pdf clone - and readers honouring that flag regenerate
    appearances from values, silently discarding stored widget
    appearance images. This port updates /CO with the repaired fields
    exactly as the original did, but never sets /NeedAppearances.
    """
    widgets = {}
    for page in writer.pages:
        try:
            annots = page.get("/Annots")
        except Exception:
            annots = None
        if not annots:
            continue
        for ref in list(annots):
            try:
                annot = ref.get_object()
                if annot.get("/Subtype") != "/Widget":
                    continue
                name = _field_name(annot)
                if name and name not in widgets:
                    widgets[name] = (annot, ref)
            except Exception:
                continue
    repaired = []
    for name, (short_annot, short_ref) in list(widgets.items()):
        if not name.startswith("Short "): continue
        long_entry = widgets.get("Long " + name[6:])
        if long_entry is None: continue
        long_annot = long_entry[0]
        try:
            aa_raw = short_annot.raw_get("/AA")
            c_raw = None
            if aa_raw is not None:
                c_raw = aa_raw.get_object().raw_get("/C")
            if isinstance(c_raw, IndirectObject):
                continue  # a real /AA/C action reference already exists
        except Exception: pass
        long_js = _calc_js(long_annot)
        match = re.search(r'getField\s*\(\s*["\']([^"\']+)["\']\s*\)', str(long_js))
        if not match or match.group(1) not in widgets: continue
        source = match.group(1)
        script = 'event.value = this.getField("%s").value;' % source.replace('"', '\\"')
        try:
            action = DictionaryObject()
            action[NameObject("/S")] = NameObject("/JavaScript")
            action[NameObject("/JS")] = TextStringObject(script)
            action_ref = writer._add_object(action)
            aa = short_annot.get("/AA")
            aa = aa.get_object() if aa is not None else DictionaryObject()
            aa[NameObject("/C")] = action_ref
            short_annot[NameObject("/AA")] = aa
            repaired.append(short_ref)
            if log_func: log_func("Restored calculation: %s <- %s" % (name, source))
        except Exception as exc:
            if log_func: log_func("Could not restore %s calculation: %s" % (name, exc))
    acro_xref = _doc_acroform_xref(writer)
    if acro_xref:
        try:
            acro = writer._root_object.get("/AcroForm").get_object()
            co = acro.get("/CO")
            refs = []
            have = set()
            if co is not None:
                for r in list(co.get_object()):
                    if isinstance(r, IndirectObject):
                        refs.append(r)
                        have.add((r.idnum, r.generation))
            for ref in repaired:
                key = (ref.idnum, ref.generation)
                if key not in have:
                    refs.append(ref)
                    have.add(key)
            acro[NameObject("/CO")] = ArrayObject(refs)
            # NOTE: /NeedAppearances is deliberately NOT set here
            # (approved bug fix 2 - see docstring).
        except Exception as exc:
            if log_func: log_func("Could not update calculation order: %s" % exc)
    return len(repaired)


def place_window_on_owner(win, owner, width=None, height=None):
    """Place a popup on the same/current screen as its owner window."""
    try:
        owner.update_idletasks()
        win.update_idletasks()
        w = int(width or win.winfo_reqwidth() or 640)
        h = int(height or win.winfo_reqheight() or 480)
        ox, oy = owner.winfo_rootx(), owner.winfo_rooty()
        ow, oh = max(1, owner.winfo_width()), max(1, owner.winfo_height())
        x = ox + max(0, (ow - w) // 2)
        y = oy + max(0, (oh - h) // 2)
        # Tk's virtual-root bounds include the active multi-monitor desktop.
        vx, vy = win.winfo_vrootx(), win.winfo_vrooty()
        vw, vh = win.winfo_vrootwidth(), win.winfo_vrootheight()
        if vw > 1 and vh > 1:
            x = min(max(x, vx), vx + max(0, vw - w))
            y = min(max(y, vy), vy + max(0, vh - h))
        win.geometry("%dx%d%+d%+d" % (w, h, x, y))
    except Exception:
        if width and height:
            try: win.geometry("%dx%d" % (width, height))
            except Exception: pass

# ---------------- Expand Window ----------------

class ExpandWindow(tk.Toplevel):
    def __init__(self, app, initial_mapping):
        tk.Toplevel.__init__(self, app)
        self.app = app
        self.theme = DARK if app.var_dark.get() else LIGHT
        self.mapping = initial_mapping
        self.current_original = tk.IntVar(value=0)
        self.selected_pool_ref = None
        self.var_target_range = tk.StringVar(value="1")
        self.selection_source = None
        self._pool_selection_guard = False
        self.preview_paths = []
        self.images = {}
        self.title("Expand replacement setting")
        self.configure(bg=self.theme["bg"])
        self.transient(app)
        place_window_on_owner(self, app, 1180, 820)
        self.create_widgets()
        self.refresh_all()

    def create_widgets(self):
        t = self.theme
        top = ttk.Frame(self, padding=8, style="Panel.TFrame"); top.pack(fill=tk.X)
        ttk.Label(top, text="Original PDF:").pack(side=tk.LEFT, padx=(0,4))
        vals = ["O%d | %s" % (i+1, os.path.basename(p)) for i,p in enumerate(self.app.originals)]
        self.combo_orig = ttk.Combobox(top, state="readonly", values=vals, width=60)
        self.combo_orig.current(0 if vals else -1)
        self.combo_orig.pack(side=tk.LEFT, padx=4)
        self.combo_orig.bind("<<ComboboxSelected>>", self.on_orig_change)
        ttk.Button(top, text="Save setting", style="Accent.TButton", command=self.save_setting).pack(side=tk.RIGHT, padx=4)
        ttk.Button(top, text="Replace all", style="Accent.TButton", command=self.replace_all).pack(side=tk.RIGHT, padx=4)
        ttk.Button(top, text="Replace selected", command=self.replace_selected).pack(side=tk.RIGHT, padx=4)

        self.nb = ttk.Notebook(self); self.nb.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)
        self.tab_list = ttk.Frame(self.nb, style="Panel.TFrame")
        self.tab_graph = ttk.Frame(self.nb, style="Panel.TFrame")
        self.nb.add(self.tab_list, text="List Mode")
        self.nb.add(self.tab_graph, text="Graphic Mode")
        self.nb.bind("<<NotebookTabChanged>>", lambda e: self.refresh_graphic())

        # List mode
        self.tab_list.columnconfigure(0, weight=1); self.tab_list.columnconfigure(2, weight=1); self.tab_list.rowconfigure(0, weight=1)
        leftf = ttk.LabelFrame(self.tab_list, text="Replacement Setting", padding=6); leftf.grid(row=0, column=0, sticky="nsew", padx=6, pady=6); leftf.rowconfigure(0, weight=1); leftf.columnconfigure(0, weight=1)
        midf = ttk.Frame(self.tab_list, padding=6, style="Panel.TFrame"); midf.grid(row=0, column=1, sticky="ns", padx=2, pady=6)
        rightf = ttk.LabelFrame(self.tab_list, text="Replacement page pool / assigned pages", padding=6); rightf.grid(row=0, column=2, sticky="nsew", padx=6, pady=6); rightf.rowconfigure(0, weight=1); rightf.columnconfigure(0, weight=1)
        self.list_orig = tk.Listbox(leftf, selectmode=tk.EXTENDED, bg=t["entry_bg"], fg=t["entry_fg"], selectbackground=t["selection_bg"], selectforeground=t["selection_fg"], height=25)
        self.list_orig.grid(row=0, column=0, sticky="nsew")
        ttk.Scrollbar(leftf, orient=tk.VERTICAL, command=self.list_orig.yview).grid(row=0,column=1,sticky="ns")
        self.list_orig.configure(yscrollcommand=lambda f,l: None)
        self.list_pool = tk.Listbox(rightf, selectmode=tk.EXTENDED, bg=t["entry_bg"], fg=t["entry_fg"], selectbackground=t["selection_bg"], selectforeground=t["selection_fg"], height=25)
        self.list_pool.grid(row=0, column=0, sticky="nsew")
        ttk.Scrollbar(rightf, orient=tk.VERTICAL, command=self.list_pool.yview).grid(row=0,column=1,sticky="ns")
        self.list_orig.bind("<Button-1>", self.on_setting_pointer, add="+")
        self.list_orig.bind("<<ListboxSelect>>", self.on_setting_selected, add="+")
        self.list_pool.bind("<Button-1>", self.on_pool_pointer, add="+")
        self.list_pool.bind("<<ListboxSelect>>", self.on_pool_selected, add="+")
        ttk.Button(midf, text="Replace to the top", command=self.replace_to_top).pack(fill=tk.X, pady=3)
        ttk.Button(midf, text="Replace to the end", command=self.replace_to_end).pack(fill=tk.X, pady=3)
        ttk.Label(midf, text="Replace to page range:").pack(anchor="w", pady=(8,2))
        ttk.Entry(midf, textvariable=self.var_target_range, width=18).pack(fill=tk.X, pady=2)
        ttk.Button(midf, text="Replace to...", command=self.replace_to_range).pack(fill=tk.X, pady=3)
        ttk.Button(midf, text="Clear selected mapping", command=self.clear_selected).pack(fill=tk.X, pady=3)
        ttk.Button(midf, text="Reset", command=self.clear_current).pack(fill=tk.X, pady=3)
        ttk.Separator(midf).pack(fill=tk.X, pady=8)
        ttk.Button(midf, text="Show original", command=self.show_original).pack(fill=tk.X, pady=3)
        ttk.Button(midf, text="Show updated preview", command=self.show_updated).pack(fill=tk.X, pady=3)

        # Graphic mode
        tool = ttk.Frame(self.tab_graph, padding=6, style="Panel.TFrame"); tool.pack(fill=tk.X)
        ttk.Button(tool, text="Add pages from pool...", command=self.open_pool_window).pack(side=tk.LEFT, padx=4)
        ttk.Button(tool, text="Reset", command=self.clear_current).pack(side=tk.LEFT, padx=4)
        ttk.Label(tool, text="Pages are shown as vertical pairing lanes. Double-click a thumbnail to preview.", style="Muted.TLabel").pack(side=tk.LEFT, padx=12)
        self.graph_canvas = tk.Canvas(self.tab_graph, bg=t["canvas"], highlightthickness=0)
        self.graph_canvas.pack(fill=tk.BOTH, expand=True)
        self.graph_canvas.bind("<Double-Button-1>", self.graph_double)
        self.graph_canvas.bind("<Button-1>", self.graph_click)
        self.graph_canvas.bind("<Configure>", lambda e: self.refresh_graphic())
        self.graph_canvas.bind("<MouseWheel>", lambda e: self.graph_canvas.yview_scroll(int(-1*(e.delta/120)), "units"))
        self.gbar = ttk.Scrollbar(self.tab_graph, orient=tk.VERTICAL, command=self.graph_canvas.yview)
        self.gbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.graph_canvas.configure(yscrollcommand=self.gbar.set)

        # list focus shortcuts
        self.bind("<Control-s>", lambda e: self.save_setting())
        self.protocol("WM_DELETE_WINDOW", self.save_and_close)

    def on_orig_change(self, _event=None):
        self.current_original.set(max(0, self.combo_orig.current()))
        self.selection_source = None
        self.refresh_all(preserve=True)

    def current_i(self):
        return max(0, self.combo_orig.current())

    def _capture_view_state(self):
        state = {"tab": 0, "orig_y": 0.0, "pool_y": 0.0, "orig_sel": (), "pool_sel": ()}
        try: state["tab"] = self.nb.index(self.nb.select())
        except Exception: pass
        try: state["orig_y"] = self.list_orig.yview()[0]
        except Exception: pass
        try: state["pool_y"] = self.list_pool.yview()[0]
        except Exception: pass
        try: state["orig_sel"] = tuple(self.list_orig.curselection())
        except Exception: pass
        try: state["pool_sel"] = tuple(self.list_pool.curselection())
        except Exception: pass
        return state

    def _restore_view_state(self, state):
        try: self.nb.select(state.get("tab", 0))
        except Exception: pass
        try:
            self.list_orig.selection_clear(0, tk.END)
            for i in state.get("orig_sel", ()): 
                if i < self.list_orig.size(): self.list_orig.selection_set(i)
            self.list_orig.yview_moveto(state.get("orig_y", 0.0))
        except Exception: pass
        try:
            self._pool_selection_guard = True
            self.list_pool.selection_clear(0, tk.END)
            for i in state.get("pool_sel", ()):
                if i < self.list_pool.size(): self.list_pool.selection_set(i)
            self.list_pool.yview_moveto(state.get("pool_y", 0.0))
        except Exception: pass
        finally: self._pool_selection_guard = False

    def refresh_all(self, preserve=True):
        state = self._capture_view_state() if preserve else None
        self.refresh_list()
        self.refresh_pool()
        self.refresh_graphic()
        if state: self._restore_view_state(state)

    def refresh_list(self):
        oi = self.current_i()
        self.list_orig.delete(0, tk.END)
        if not self.app.originals: return
        c = page_count(self.app.originals[oi])
        m = self.mapping.setdefault(oi, {})
        for i in range(c):
            if i in m:
                mode = m[i].size_mode or "same size / default"
                txt = "O%d Pg %d  ->  R%d Pg %d  |  %s" % (oi+1, i+1, m[i].repl_index+1, m[i].page_index+1, mode)
            else:
                txt = "O%d Pg %d  ->  [unchanged]" % (oi+1, i+1)
            self.list_orig.insert(tk.END, txt)

    def used_pool_keys(self, oi=None):
        oi = self.current_i() if oi is None else oi
        return set(rr.key() for rr in self.mapping.get(oi, {}).values())

    def refresh_pool(self):
        self.list_pool.delete(0, tk.END)
        self.pool_refs = []
        used = self.used_pool_keys()
        allow = bool(self.app.var_allow_reuse_same.get())
        for ri, path in enumerate(self.app.replacements):
            try: count = page_count(path)
            except Exception: count = 0
            for pi in range(count):
                ref = (ri, pi); self.pool_refs.append(ref)
                suffix = " [already used]" if (ref in used and not allow) else ""
                self.list_pool.insert(tk.END, "R%d Pg %d | %s%s" % (ri+1, pi+1, os.path.basename(path), suffix))
                if ref in used and not allow:
                    try:
                        self.list_pool.itemconfig(tk.END, fg=self.theme["disabled_fg"], selectforeground=self.theme["disabled_fg"])
                    except Exception: pass

    def on_setting_pointer(self, _event=None):
        self.selection_source = "setting"
        try: self.list_pool.selection_clear(0, tk.END)
        except Exception: pass

    def on_setting_selected(self, _event=None):
        if self.list_orig.curselection(): self.selection_source = "setting"

    def on_pool_pointer(self, _event=None):
        self.selection_source = "pool"
        try: self.list_orig.selection_clear(0, tk.END)
        except Exception: pass

    def on_pool_selected(self, _event=None):
        if self._pool_selection_guard: return
        self.selection_source = "pool"
        if self.app.var_allow_reuse_same.get(): return
        used = self.used_pool_keys()
        blocked = [i for i in self.list_pool.curselection() if i < len(self.pool_refs) and self.pool_refs[i] in used]
        if blocked:
            self._pool_selection_guard = True
            try:
                for i in blocked: self.list_pool.selection_clear(i)
            finally: self._pool_selection_guard = False
            messagebox.showwarning("Replacement page already used", "The selected replacement page is already mapped inside this original PDF. Enable 'Allow same replacement page to be reused inside the same original PDF' to reuse it.", parent=self)

    def selected_orig_pages(self):
        return list(self.list_orig.curselection())

    def selected_pool_pages(self):
        return [self.pool_refs[i] for i in self.list_pool.curselection() if i < len(self.pool_refs)]

    def _assign_pool_to_targets(self, targets):
        oi = self.current_i()
        right = self.selected_pool_pages()
        if not right:
            messagebox.showerror("Select replacement pages", "Select page(s) in the replacement page pool first.", parent=self)
            return False
        if len(targets) != len(right):
            messagebox.showerror("Count mismatch", "The target original page count must equal the selected replacement page count.", parent=self)
            return False
        if len(set(targets)) != len(targets):
            messagebox.showerror("Duplicate target page", "The original page range contains the same page more than once.", parent=self)
            return False
        if not self.app.var_allow_reuse_same.get():
            if len(set(right)) != len(right):
                messagebox.showwarning("Replacement page reused", "The same replacement page was selected more than once.", parent=self); return False
            existing = self.mapping.setdefault(oi, {})
            occupied = set(rr.key() for op, rr in existing.items() if op not in set(targets))
            duplicate = [ref for ref in right if ref in occupied]
            if duplicate:
                ri, rp = duplicate[0]
                messagebox.showwarning("Replacement page already used", "R%d page %d is already mapped inside O%d. Enable the reuse option to use it again." % (ri+1, rp+1, oi+1), parent=self)
                return False
        new_refs = []
        for op, (ri, rp) in zip(targets, right):
            rr = ReplacementRef(ri, rp, None)
            if not self.app.resolve_single_mapping_size(oi, op, rr, owner=self): return False
            new_refs.append((op, rr))
        for op, rr in new_refs: self.mapping.setdefault(oi, {})[op] = rr
        self.selection_source = "pool"
        self.refresh_all(preserve=True)
        return True

    def replace_to_top(self):
        right = self.selected_pool_pages()
        self._assign_pool_to_targets(list(range(len(right))))

    def replace_to_end(self):
        right = self.selected_pool_pages()
        if not right:
            self._assign_pool_to_targets([]); return
        total = page_count(self.app.originals[self.current_i()])
        self._assign_pool_to_targets(list(range(max(0,total-len(right)), total)))

    def replace_to_range(self):
        right = self.selected_pool_pages()
        if not right:
            self._assign_pool_to_targets([]); return
        total = page_count(self.app.originals[self.current_i()])
        try:
            targets = []
            for tok in self.var_target_range.get().replace(';',',').split(','):
                if tok.strip(): targets.extend(parse_page_range_token(tok.strip(), total))
        except Exception as e:
            messagebox.showerror("Invalid target range", str(e)); return
        self._assign_pool_to_targets(targets)

    def assign_selected(self):
        # Compatibility alias: use the explicit target range instead of selecting both lists.
        self.replace_to_range()

    def assign_sequential(self):
        self.replace_to_range()

    def clear_selected(self):
        if self.selection_source != "setting" or not self.list_orig.curselection():
            messagebox.showwarning("Select a replacement setting", "Select one or more rows in Replacement Setting first. A selection in the replacement page pool will not clear any mapping.", parent=self)
            return
        oi = self.current_i()
        selected = list(self.list_orig.curselection())
        changed = False
        for op in selected:
            if op in self.mapping.setdefault(oi, {}):
                self.mapping[oi].pop(op, None); changed = True
        if not changed:
            messagebox.showinfo("No mapping to clear", "The selected Replacement Setting row(s) are already unchanged.", parent=self)
            return
        self.refresh_all(preserve=True)

    def clear_current(self):
        oi = self.current_i()
        if messagebox.askyesno("Clear mapping", "Clear all mapping for O%d?" % (oi+1), parent=self):
            self.mapping[oi] = {}
            self.selection_source = None
            self.refresh_all(preserve=True)

    def show_original(self):
        sel = self.selected_orig_pages()
        if not sel: return
        self.preview_page(self.app.originals[self.current_i()], sel[0], "Original O%d page %d" % (self.current_i()+1, sel[0]+1))

    def show_updated(self):
        sel = self.selected_orig_pages()
        if not sel: return
        oi = self.current_i(); op = sel[0]
        rr = self.mapping.get(oi, {}).get(op)
        if not rr:
            self.preview_page(self.app.originals[oi], op, "Unchanged O%d page %d" % (oi+1, op+1))
        else:
            self.preview_mapped(self.app.originals[oi], op, self.app.replacements[rr.repl_index], rr.page_index, rr.size_mode or self.app.var_size_mode.get())

    def preview_page(self, path, page_index, title):
        win = tk.Toplevel(self); win.title(title); win.configure(bg=self.theme["bg"]); win.transient(self)
        place_window_on_owner(win, self, 920, 920)
        img, tmp = render_page_image(path, page_index, 900, 900)
        if img is None:
            ttk.Label(win, text="Preview failed").pack(padx=20, pady=20); return
        self.preview_paths.append(tmp)
        lbl = tk.Label(win, image=img, bg=self.theme["bg"]); lbl.image = img; lbl.pack(padx=8, pady=8)

    def preview_mapped(self, opath, op, rpath, rp, mode):
        win = tk.Toplevel(self); win.title("Updated preview: O%d page %d" % (self.current_i()+1, op+1)); win.configure(bg=self.theme["bg"]); win.transient(self)
        place_window_on_owner(win, self, 920, 920)
        img, tmp = render_replacement_preview(opath, op, rpath, rp, mode, 900, 900)
        if img is None:
            ttk.Label(win, text="Updated preview failed").pack(padx=20,pady=20); return
        if tmp: self.preview_paths.append(tmp)
        lbl = tk.Label(win, image=img, bg=self.theme["bg"]); lbl.image=img; lbl.pack(padx=8,pady=8)

    def preview_pair(self, opath, op, rpath, rp):
        win = tk.Toplevel(self); win.title("Updated preview: O%d page %d" % (self.current_i()+1, op+1)); win.configure(bg=self.theme["bg"]); win.transient(self)
        place_window_on_owner(win, self, 920, 920)
        frm = ttk.Frame(win, padding=8, style="Panel.TFrame"); frm.pack(fill=tk.BOTH, expand=True)
        img1, tmp1 = render_page_image(opath, op, 420, 560)
        img2, tmp2 = render_page_image(rpath, rp, 420, 560)
        for tmp in [tmp1, tmp2]:
            if tmp: self.preview_paths.append(tmp)
        if img1:
            l1 = ttk.Label(frm, text="Original"); l1.grid(row=0,column=0)
            lab1 = tk.Label(frm, image=img1, bg=self.theme["bg"]); lab1.image=img1; lab1.grid(row=1,column=0,padx=6,pady=6)
        if img2:
            l2 = ttk.Label(frm, text="Replacement visual"); l2.grid(row=0,column=1)
            lab2 = tk.Label(frm, image=img2, bg=self.theme["bg"]); lab2.image=img2; lab2.grid(row=1,column=1,padx=6,pady=6)

    def _build_replacement_pool(self, win):
        header = ttk.Frame(win, padding=6, style="Panel.TFrame"); header.pack(fill=tk.X)
        filt = tk.StringVar(value="All")
        vals = ["All"] + ["R%d | %s" % (i+1, os.path.basename(path)) for i, path in enumerate(self.app.replacements)]
        ttk.Label(header, text="Filter:").pack(side=tk.LEFT)
        combo = ttk.Combobox(header, state="readonly", values=vals, textvariable=filt, width=42)
        combo.pack(side=tk.LEFT, padx=4)
        listbox = tk.Listbox(win, selectmode=tk.EXTENDED, bg=self.theme["entry_bg"], fg=self.theme["entry_fg"], selectbackground=self.theme["accent"], selectforeground=self.theme["accent_text"])
        listbox.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)
        refs = []
        def refill(*_):
            refs[:] = []; listbox.delete(0, tk.END)
            current = combo.current(); used = self.used_pool_keys(); allow = self.app.var_allow_reuse_same.get()
            for ri, path in enumerate(self.app.replacements):
                if current > 0 and ri != current - 1: continue
                try: count = page_count(path)
                except Exception: count = 0
                for pi in range(count):
                    ref = (ri, pi); refs.append(ref)
                    suffix = " [already used]" if ref in used and not allow else ""
                    listbox.insert(tk.END, "R%d Pg %d | %s%s" % (ri+1, pi+1, os.path.basename(path), suffix))
                    if suffix:
                        try: listbox.itemconfig(tk.END, fg=self.theme["disabled_fg"])
                        except Exception: pass
        combo.bind("<<ComboboxSelected>>", refill); refill()
        return header, listbox, refs

    def _transfer_popup_pool_selection(self, listbox, refs, win):
        selected = [refs[i] for i in listbox.curselection() if i < len(refs)]
        if not selected:
            messagebox.showwarning("Select replacement pages", "Select one or more pages from Replacement Page Pool.", parent=win); return []
        if not self.app.var_allow_reuse_same.get():
            used = self.used_pool_keys()
            conflict = [ref for ref in selected if ref in used]
            if conflict:
                ri, pi = conflict[0]
                messagebox.showwarning("Replacement page already used", "R%d page %d is already mapped in this original PDF." % (ri+1, pi+1), parent=win); return []
        self._pool_selection_guard = True
        try:
            self.list_pool.selection_clear(0, tk.END)
            for idx, ref in enumerate(self.pool_refs):
                if ref in selected: self.list_pool.selection_set(idx)
        finally: self._pool_selection_guard = False
        self.selection_source = "pool"
        return selected

    def open_pool_window(self):
        """Full Graphic Mode pool menu, matching the List Mode placement controls."""
        win = tk.Toplevel(self); win.title("Replacement Page Pool"); win.configure(bg=self.theme["bg"]); win.transient(self)
        place_window_on_owner(win, self, 980, 700)
        header, listbox, refs = self._build_replacement_pool(win)
        controls = ttk.Frame(win, padding=8, style="Panel.TFrame"); controls.pack(fill=tk.X, padx=8, pady=(0,8))
        range_var = tk.StringVar(value=self.var_target_range.get())
        def run(action):
            if not self._transfer_popup_pool_selection(listbox, refs, win): return
            if action == "top": ok = self._assign_pool_to_targets(list(range(len(self.selected_pool_pages()))))
            elif action == "end":
                total = page_count(self.app.originals[self.current_i()]); count = len(self.selected_pool_pages())
                ok = self._assign_pool_to_targets(list(range(max(0, total-count), total)))
            else:
                self.var_target_range.set(range_var.get())
                total = page_count(self.app.originals[self.current_i()])
                try:
                    targets = []
                    for token in range_var.get().replace(';', ',').split(','):
                        if token.strip(): targets.extend(parse_page_range_token(token.strip(), total))
                except Exception as exc:
                    messagebox.showerror("Invalid target range", str(exc), parent=win); return
                ok = self._assign_pool_to_targets(targets)
            if ok: win.destroy()
        def clear_mapping():
            # Clear only an explicit setting selection made before opening the menu.
            if not self.list_orig.curselection():
                messagebox.showwarning("Select a replacement setting", "Select a mapped page in Replacement Setting or Graphic Mode first.", parent=win); return
            self.selection_source = "setting"; self.clear_selected()
        ttk.Button(controls, text="Replace to the top", command=lambda: run("top")).pack(side=tk.LEFT, padx=4)
        ttk.Button(controls, text="Replace to the end", command=lambda: run("end")).pack(side=tk.LEFT, padx=4)
        ttk.Label(controls, text="Replace to page range:").pack(side=tk.LEFT, padx=(14,4))
        ttk.Entry(controls, textvariable=range_var, width=18).pack(side=tk.LEFT, padx=4)
        ttk.Button(controls, text="Replace to...", command=lambda: run("range")).pack(side=tk.LEFT, padx=4)
        ttk.Button(controls, text="Clear selected mapping", command=clear_mapping).pack(side=tk.LEFT, padx=(14,4))
        ttk.Button(controls, text="Close", command=win.destroy).pack(side=tk.RIGHT, padx=4)

    def open_selected_pool_window(self, target_start):
        """Simple direct-lane chooser; selecting a page immediately assigns it."""
        win = tk.Toplevel(self); win.title("Selected from Replacement Page Pool"); win.configure(bg=self.theme["bg"]); win.transient(self)
        place_window_on_owner(win, self, 900, 650)
        header, listbox, refs = self._build_replacement_pool(win)
        ttk.Label(header, text="Click a replacement page to assign it to O%d page %d." % (self.current_i()+1, target_start+1), style="Muted.TLabel").pack(side=tk.LEFT, padx=12)
        def choose(_event=None):
            selection = listbox.curselection()
            if not selection: return
            # Direct lane selection is one replacement page for one target page.
            listbox.selection_clear(0, tk.END); listbox.selection_set(selection[-1])
            selected = self._transfer_popup_pool_selection(listbox, refs, win)
            if selected and self._assign_pool_to_targets([target_start]): win.destroy()
        listbox.bind("<<ListboxSelect>>", choose)
        ttk.Button(header, text="Close", command=win.destroy).pack(side=tk.RIGHT, padx=4)

    def refresh_graphic(self):
        if not hasattr(self, 'graph_canvas'): return
        if self.nb.index(self.nb.select()) != 1: return
        self.graph_canvas.delete("all")
        self.images = {}
        oi = self.current_i()
        if not self.app.originals: return
        path = self.app.originals[oi]
        try: count = page_count(path)
        except Exception: count = 0
        w = max(700, self.graph_canvas.winfo_width())
        x1, x2 = 40, int(w/2)+30
        y = 30; row_h = 250
        self.graph_hit = []
        self.graph_canvas.create_text(x1, 10, text="Original lane", fill=self.theme["text"], anchor="nw")
        self.graph_canvas.create_text(x2, 10, text="Replacement lane", fill=self.theme["text"], anchor="nw")
        for i in range(count):
            rr = self.mapping.get(oi, {}).get(i)
            img, tmp = render_page_image(path, i, 150, 200)
            if img:
                self.images[("o", i)] = img
                self.graph_canvas.create_image(x1, y, anchor="nw", image=img)
            color = self.theme["accent"] if rr else self.theme["border"]
            self.graph_canvas.create_rectangle(x1-4, y-4, x1+160, y+210, outline=color, width=2)
            self.graph_canvas.create_text(x1, y+212, text="O%d Pg %d" % (oi+1, i+1), fill=self.theme["text"], anchor="nw")
            self.graph_canvas.create_text(x1+180, y+80, text="-->", fill=self.theme["muted"], anchor="nw", font=("Arial", 20, "bold"))
            if rr:
                rpath = self.app.replacements[rr.repl_index]
                img2, tmp2 = render_replacement_preview(path, i, rpath, rr.page_index, rr.size_mode or self.app.var_size_mode.get(), 150, 200)
                if img2:
                    self.images[("r", i)] = img2
                    self.graph_canvas.create_image(x2, y, anchor="nw", image=img2)
                self.graph_canvas.create_rectangle(x2-4, y-4, x2+160, y+210, outline="#22c55e", width=3)
                self.graph_canvas.create_text(x2, y+212, text="R%d Pg %d" % (rr.repl_index+1, rr.page_index+1), fill=self.theme["text"], anchor="nw")
            else:
                self.graph_canvas.create_rectangle(x2-4, y-4, x2+160, y+210, outline=self.theme["border"], width=1)
                self.graph_canvas.create_text(x2+15, y+80, text="unchanged", fill=self.theme["muted"], anchor="nw")
            self.graph_hit.append((x1-4, y-4, x1+160, y+210, "o", i))
            self.graph_hit.append((x2-4, y-4, x2+160, y+210, "r", i))
            y += row_h
        self.graph_canvas.configure(scrollregion=(0,0,w,y+30))

    def graph_click(self, event):
        y = self.graph_canvas.canvasy(event.y); x = self.graph_canvas.canvasx(event.x)
        for x1,y1,x2,y2,kind,i in getattr(self, 'graph_hit', []):
            if x1 <= x <= x2 and y1 <= y <= y2:
                self.list_orig.selection_clear(0, tk.END)
                self.list_orig.selection_set(i)
                self.list_orig.see(i)
                if kind == "r":
                    self.open_selected_pool_window(target_start=i)
                break

    def graph_double(self, event):
        y = self.graph_canvas.canvasy(event.y); x = self.graph_canvas.canvasx(event.x)
        oi = self.current_i()
        for x1,y1,x2,y2,kind,i in getattr(self, 'graph_hit', []):
            if x1 <= x <= x2 and y1 <= y <= y2:
                if kind == "o":
                    self.preview_page(self.app.originals[oi], i, "Original O%d page %d" % (oi+1, i+1))
                else:
                    rr = self.mapping.get(oi, {}).get(i)
                    if rr:
                        self.preview_page(self.app.replacements[rr.repl_index], rr.page_index, "Replacement R%d page %d" % (rr.repl_index+1, rr.page_index+1))
                break

    def save_setting(self):
        self.app.set_spec_text(mapping_to_spec(self.mapping, False))
        self.app.log("Replacement setting saved from Expand window.")
        self.destroy()

    def save_and_close(self):
        self.save_setting()

    def replace_selected(self):
        """Directly output the original selected by this window's drop-down."""
        oi = self.current_i()
        if oi < 0 or oi >= len(self.app.originals):
            messagebox.showerror("No original selected", "Select an original PDF in the Original PDF drop-down.", parent=self); return
        self.app.set_spec_text(mapping_to_spec(self.mapping, False))
        self.app.run_replace_with_mapping([oi], self.mapping, owner=self)

    def replace_all(self):
        self.app.set_spec_text(mapping_to_spec(self.mapping, False))
        self.app.run_replace_with_mapping(list(range(len(self.app.originals))), self.mapping, owner=self)

    def destroy(self):
        for p in self.preview_paths:
            try:
                if p and os.path.exists(p): os.remove(p)
            except Exception: pass
        tk.Toplevel.destroy(self)

# ---------------- Main App ----------------

class App(tk.Tk):
    def __init__(self):
        tk.Tk.__init__(self)
        self.title("%s %s" % (APP_NAME, APP_VERSION))
        self.geometry("1180x860")
        self.minsize(760, 520)
        self.originals = []
        self.replacements = []
        self.worker = None
        self.stop = False
        self.q = queue.Queue()
        self.settings = self.load_settings()
        self.tk_widgets = []
        self.var_dark = tk.BooleanVar(value=self.settings.get("dark_mode", True))
        self.var_recursive = tk.BooleanVar(value=self.settings.get("recursive", True))
        self.var_threads = tk.IntVar(value=int(self.settings.get("threads", 4)))
        self.var_outdir = tk.StringVar(value=self.settings.get("output_dir", os.path.expanduser("~")))
        self.var_suffix = tk.StringVar(value=self.settings.get("suffix", "_replaced"))
        self.var_overwrite = tk.BooleanVar(value=self.settings.get("overwrite", False))
        self.var_inplace = tk.BooleanVar(value=self.settings.get("inplace", False))
        self.var_pdf_optimize = tk.StringVar(value=self.settings.get("pdf_optimize", PDF_OPTIMIZE_SAFE))
        if self.var_pdf_optimize.get() == PDF_OPTIMIZE_CLEAN_LEGACY:
            self.var_pdf_optimize.set(PDF_OPTIMIZE_CLEAN)
        if self.var_pdf_optimize.get() not in PDF_OPTIMIZE_VALUES: self.var_pdf_optimize.set(PDF_OPTIMIZE_SAFE)
        self.var_size_mode = tk.StringVar(value=self.settings.get("size_mode", SIZE_WARN))
        if self.var_size_mode.get() not in SIZE_VALUES: self.var_size_mode.set(SIZE_FIT)
        self.var_apply_mismatch_all = tk.BooleanVar(value=self.settings.get("apply_mismatch_all", False))
        self.var_replace_annots = tk.BooleanVar(value=self.settings.get("replace_annots", False))
        self.var_allow_reuse_same = tk.BooleanVar(value=self.settings.get("allow_reuse_same", False))
        self.style = ttk.Style(self)
        # Cover every ttk Combobox, including controls in preview/expand dialogs.
        self.bind_class("TCombobox", "<Button-1>", self._on_any_combobox_open, add="+")
        self.build()
        self.theme()
        self.after(100, self.poll)
        self.after(400, self.activate_drag_drop)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    def load_settings(self):
        try:
            with open(SETTINGS_FILE, "r") as f: return json.load(f)
        except Exception:
            return {}

    def save_settings(self):
        d = {
            "dark_mode": self.var_dark.get(), "recursive": self.var_recursive.get(), "threads": self.var_threads.get(),
            "output_dir": self.var_outdir.get(), "suffix": self.var_suffix.get(), "overwrite": self.var_overwrite.get(),
            "inplace": self.var_inplace.get(), "pdf_optimize": self.var_pdf_optimize.get(), "size_mode": self.var_size_mode.get(),
            "apply_mismatch_all": self.var_apply_mismatch_all.get(), "replace_annots": self.var_replace_annots.get(), "allow_reuse_same": self.var_allow_reuse_same.get(),
            "spec": self.get_spec_text()
        }
        try:
            with open(SETTINGS_FILE, "w") as f: json.dump(d, f, indent=2)
        except Exception: pass

    def font(self):
        try: return "Segoe UI" if "Segoe UI" in set(tkfont.families(self)) else "TkDefaultFont"
        except Exception: return "TkDefaultFont"

    def theme(self):
        t = DARK if self.var_dark.get() else LIGHT
        self.configure(bg=t["bg"])
        try: self.style.theme_use("clam")
        except Exception: pass
        # Clear option-database colors from the previously active theme. This is
        # required for the Default size mismatch handling and PDF optimization
        # combobox popups, which otherwise retain dark-mode colors in light mode.
        try:
            self.option_clear()
        except Exception:
            pass
        self.option_add("*Font", (self.font(), 10), 80)
        # Tk/ttk combobox drop-down list uses a separate Listbox option name on some platforms.
        # Apply both patterns so dark mode affects Default size handling / PDF optimization options.
        self.option_add("*TCombobox*Listbox.background", t["entry_bg"], 80)
        self.option_add("*TCombobox*Listbox.foreground", t["entry_fg"], 80)
        self.option_add("*TCombobox*Listbox.selectBackground", t["selection_bg"], 80)
        self.option_add("*TCombobox*Listbox.selectForeground", t["selection_fg"], 80)
        self.option_add("*_TCombobox_Listbox.background", t["entry_bg"], 80)
        self.option_add("*_TCombobox_Listbox.foreground", t["entry_fg"], 80)
        self.option_add("*_TCombobox_Listbox.selectBackground", t["selection_bg"], 80)
        self.option_add("*_TCombobox_Listbox.selectForeground", t["selection_fg"], 80)
        self.style.configure(".", background=t["bg"], foreground=t["text"])
        self.style.configure("TFrame", background=t["bg"])
        self.style.configure("Panel.TFrame", background=t["panel"])
        self.style.configure("TLabelframe", background=t["panel"], foreground=t["text"], bordercolor=t["border"])
        self.style.configure("TLabelframe.Label", background=t["panel"], foreground=t["accent"], font=(self.font(), 10, "bold"))
        self.style.configure("TLabel", background=t["panel"], foreground=t["text"])
        self.style.configure("Muted.TLabel", background=t["panel"], foreground=t["muted"])
        self.style.configure("TButton", background=t["button_bg"], foreground=t["button_fg"], padding=(8,4))
        self.style.configure("Accent.TButton", background=t["accent"], foreground=t["accent_text"], padding=(10,5))
        self.style.map("TButton", background=[("pressed", t["button_pressed"]), ("active", t["button_hover"]), ("disabled", t["disabled_bg"])], foreground=[("disabled", t["disabled_fg"]), ("!disabled", t["button_fg"])])
        self.style.map("Accent.TButton", background=[("pressed", t["accent_pressed"]), ("active", t["accent_hover"]), ("disabled", t["disabled_bg"])], foreground=[("disabled", t["disabled_fg"]), ("!disabled", t["accent_text"])])
        self.style.configure("TNotebook", background=t["panel"], bordercolor=t["border"])
        self.style.configure("TNotebook.Tab", background=t["button_bg"], foreground=t["button_fg"], padding=(14,7))
        self.style.map("TNotebook.Tab", background=[("selected", t["accent"]), ("active", t["button_hover"])], foreground=[("selected", t["accent_text"]), ("active", t["button_fg"])])
        self.style.configure("TCheckbutton", background=t["panel"], foreground=t["text"])
        self.style.configure("TRadiobutton", background=t["panel"], foreground=t["text"])
        # Explicit hover/selected maps prevent the native ttk theme from using a bright unreadable hover background.
        self.style.map("TCheckbutton", background=[("active", t["panel_alt"]), ("selected", t["panel"]), ("disabled", t["disabled_bg"])], foreground=[("active", t["text"]), ("selected", t["text"]), ("disabled", t["disabled_fg"])])
        self.style.map("TRadiobutton", background=[("active", t["panel_alt"]), ("selected", t["panel"]), ("disabled", t["disabled_bg"])], foreground=[("active", t["text"]), ("selected", t["text"]), ("disabled", t["disabled_fg"])])
        self.style.configure("TEntry", fieldbackground=t["entry_bg"], foreground=t["entry_fg"], insertcolor=t["entry_fg"], selectbackground=t["selection_bg"], selectforeground=t["selection_fg"])
        self.style.map("TEntry", fieldbackground=[("disabled", t["disabled_bg"]), ("focus", t["entry_focus_bg"]), ("!focus", t["entry_bg"])], foreground=[("disabled", t["disabled_fg"]), ("focus", t["entry_fg"]), ("!focus", t["entry_fg"])])
        self.style.map("TEntry", selectbackground=[("focus", t["selection_bg"]), ("!focus", t["inactive_selection_bg"])], selectforeground=[("focus", t["selection_fg"]), ("!focus", t["inactive_selection_fg"])])
        # Strictly separate light and dark drop-down colors. The readonly state
        # is evaluated before focus/active states so the opposite theme cannot leak in.
        self.style.configure("TCombobox", fieldbackground=t["entry_bg"], foreground=t["entry_fg"], background=t["button_bg"], arrowcolor=t["text"], bordercolor=t["border"], lightcolor=t["border"], darkcolor=t["border"], selectbackground=t["selection_bg"], selectforeground=t["selection_fg"])
        self.style.map("TCombobox",
            fieldbackground=[("disabled", t["disabled_bg"]), ("readonly", t["entry_bg"]), ("focus", t["entry_bg"]), ("active", t["entry_bg"]), ("!disabled", t["entry_bg"])],
            foreground=[("disabled", t["disabled_fg"]), ("readonly", t["entry_fg"]), ("focus", t["entry_fg"]), ("active", t["entry_fg"]), ("!disabled", t["entry_fg"])],
            background=[("disabled", t["disabled_bg"]), ("readonly", t["button_bg"]), ("active", t["button_bg"]), ("!disabled", t["button_bg"])],
            arrowcolor=[("disabled", t["disabled_fg"]), ("!disabled", t["text"])],
            selectbackground=[("focus", t["selection_bg"]), ("!focus", t["inactive_selection_bg"])],
            selectforeground=[("focus", t["selection_fg"]), ("!focus", t["inactive_selection_fg"])])
        self.style.configure("Horizontal.TProgressbar", background=t["accent"], troughcolor=t["panel_alt"])
        for w in self.tk_widgets:
            try:
                opts = {"bg":t["entry_bg"], "fg":t["entry_fg"], "selectbackground":t["selection_bg"], "selectforeground":t["selection_fg"], "highlightbackground":t["border"]}
                if not isinstance(w, tk.Listbox): opts["insertbackground"] = t["entry_fg"]
                w.configure(**opts)
            except Exception: pass
        try:
            self.txt_spec.configure(bg=t["panel_alt"], fg=t["entry_fg"], insertbackground=t["entry_fg"], selectbackground=t["selection_bg"], selectforeground=t["selection_fg"], inactiveselectbackground=t["inactive_selection_bg"], highlightbackground=t["border"])
        except Exception: pass
        try: self.scroll.canvas.configure(bg=t["bg"]); self.scroll.inner.configure(bg=t["bg"])
        except Exception: pass
        self.after_idle(self._refresh_all_comboboxes)
        self.save_settings()

    def _walk_widgets(self, parent):
        for child in parent.winfo_children():
            yield child
            for nested in self._walk_widgets(child):
                yield nested

    def _theme_combobox_popup(self, combo):
        """Set the actual native pop-down Listbox, not only the ttk field style."""
        t = DARK if self.var_dark.get() else LIGHT
        try:
            popdown = self.tk.call("ttk::combobox::PopdownWindow", str(combo))
            listbox = popdown + ".f.l"
            self.tk.call(listbox, "configure",
                         "-background", t["entry_bg"],
                         "-foreground", t["entry_fg"],
                         "-selectbackground", t["selection_bg"],
                         "-selectforeground", t["selection_fg"],
                         "-highlightbackground", t["border"],
                         "-highlightcolor", t["accent"])
            try:
                self.tk.call(popdown + ".f", "configure", "-background", t["entry_bg"])
            except Exception:
                pass
        except Exception:
            pass

    def _refresh_all_comboboxes(self):
        # Includes main-window, Expand window, and dynamically created dialogs.
        for top in [self] + list(self.winfo_children()):
            try:
                widgets = [top] + list(self._walk_widgets(top))
            except Exception:
                widgets = []
            for widget in widgets:
                try:
                    if widget.winfo_class() == "TCombobox":
                        widget.configure(style="TCombobox")
                        self._theme_combobox_popup(widget)
                except Exception:
                    pass

    def _on_any_combobox_open(self, event):
        combo = event.widget
        # Create and recolor the native popup immediately before it becomes visible.
        self._theme_combobox_popup(combo)
        self.after_idle(lambda c=combo: self._theme_combobox_popup(c))

    def lf(self, parent, text):
        return ttk.LabelFrame(parent, text=text, padding=8)

    def build(self):
        self.scroll = ScrollableFrame(self, self); self.scroll.pack(fill=tk.BOTH, expand=True)
        o = self.scroll.inner; o.columnconfigure(0, weight=1)
        head = ttk.Frame(o, padding=(12,10,12,4), style="Panel.TFrame"); head.grid(row=0,column=0,sticky="ew",padx=10,pady=(10,6)); head.columnconfigure(0,weight=1)
        ttk.Label(head, text=APP_NAME, font=(self.font(),16,"bold")).grid(row=0,column=0,sticky="w")
        ttk.Checkbutton(head, text="Dark mode", variable=self.var_dark, command=self.theme).grid(row=0,column=1,sticky="e")
        ttk.Label(head, text="One-to-one batch page visual replacement. No merge, no delete, no reorder.", style="Muted.TLabel").grid(row=1,column=0,columnspan=2,sticky="w",pady=(4,0))

        gs = self.lf(o, "1) Preview Engine")
        gs.grid(row=1,column=0,sticky="ew",padx=10,pady=6); gs.columnconfigure(1,weight=1)
        ttk.Label(gs,text="Preview render threads:").grid(row=2,column=0,sticky="w",padx=6,pady=4)
        self.spin_threads = tk.Spinbox(gs, from_=1, to=8, textvariable=self.var_threads, width=6); self.spin_threads.grid(row=2,column=1,sticky="w",padx=6,pady=4); self.tk_widgets.append(self.spin_threads)

        inp = self.lf(o, "2) Original PDFs  —  drag & drop PDF files here")
        inp.grid(row=2,column=0,sticky="nsew",padx=10,pady=6); inp.columnconfigure(0,weight=1); inp.rowconfigure(0,weight=1)
        self.list_orig_files = self.make_file_list(inp); self.list_orig_files[1].grid(row=0,column=0,sticky="nsew",padx=6,pady=6)
        fb = ttk.Frame(inp,style="Panel.TFrame"); fb.grid(row=0,column=1,sticky="ns",padx=6,pady=6)
        ttk.Button(fb,text="Add PDFs...",command=lambda:self.add_files('orig')).pack(fill=tk.X,pady=2)
        ttk.Button(fb,text="Add Folder...",command=lambda:self.add_folder('orig')).pack(fill=tk.X,pady=2)
        ttk.Checkbutton(fb,text="Recursive",variable=self.var_recursive).pack(anchor=tk.W,pady=4)
        ttk.Button(fb,text="Remove Selected",command=lambda:self.remove_selected('orig')).pack(fill=tk.X,pady=2)
        ttk.Button(fb,text="Clear",command=lambda:self.clear_files('orig')).pack(fill=tk.X,pady=2)

        repl = self.lf(o, "3) Replacement PDF Pool  —  drag & drop PDF files here")
        repl.grid(row=3,column=0,sticky="nsew",padx=10,pady=6); repl.columnconfigure(0,weight=1); repl.rowconfigure(0,weight=1)
        self.list_repl_files = self.make_file_list(repl); self.list_repl_files[1].grid(row=0,column=0,sticky="nsew",padx=6,pady=6)
        rb = ttk.Frame(repl,style="Panel.TFrame"); rb.grid(row=0,column=1,sticky="ns",padx=6,pady=6)
        ttk.Button(rb,text="Add PDFs...",command=lambda:self.add_files('repl')).pack(fill=tk.X,pady=2)
        ttk.Button(rb,text="Add Folder...",command=lambda:self.add_folder('repl')).pack(fill=tk.X,pady=2)
        ttk.Button(rb,text="Remove Selected",command=lambda:self.remove_selected('repl')).pack(fill=tk.X,pady=2)
        ttk.Button(rb,text="Clear",command=lambda:self.clear_files('repl')).pack(fill=tk.X,pady=2)

        spec = self.lf(o, "4) Replacement Setting")
        spec.grid(row=4,column=0,sticky="ew",padx=10,pady=6); spec.columnconfigure(0,weight=1)
        self.txt_spec = tk.Text(spec, height=8, width=120, wrap=tk.NONE)
        self.txt_spec.grid(row=0,column=0,columnspan=4,sticky="ew",padx=6,pady=6); self.tk_widgets.append(self.txt_spec)
        saved_spec = self.settings.get("spec") or "5=R1:1\n6=R1:2\n# Individual mode also supports:\n# O1:5=R1:1\n# O2:\n# 3=R1:1"
        self.txt_spec.insert("1.0", saved_spec)
        ttk.Button(spec,text="Validate setting",command=self.validate_spec_popup).grid(row=1,column=0,sticky="w",padx=6,pady=4)
        ttk.Button(spec,text="Expand...",command=self.open_expand).grid(row=1,column=1,sticky="w",padx=6,pady=4)
        ttk.Button(spec,text="Export mapping...",command=self.export_mapping).grid(row=1,column=2,sticky="w",padx=6,pady=4)
        ttk.Button(spec,text="Import mapping...",command=self.import_mapping).grid(row=1,column=3,sticky="w",padx=6,pady=4)
        ttk.Button(spec,text="Apply setting to all originals",style="Accent.TButton",command=self.apply_to_all_mapping).grid(row=2,column=0,sticky="w",padx=6,pady=4)
        ttk.Label(spec,text="Spec examples: 5=R1:1, 5-7=R1:1-3, O1:5=R2:4, block style O2: then mappings below.",style="Muted.TLabel").grid(row=3,column=0,columnspan=4,sticky="w",padx=6)

        opt = self.lf(o, "5) Page Size / Annotation Options")
        opt.grid(row=5,column=0,sticky="ew",padx=10,pady=6); opt.columnconfigure(1,weight=1)
        ttk.Label(opt,text="Default size mismatch handling:").grid(row=0,column=0,sticky="w",padx=6,pady=4)
        ttk.Combobox(opt,textvariable=self.var_size_mode,state="readonly",values=SIZE_VALUES,width=34).grid(row=0,column=1,sticky="w",padx=6,pady=4)
        ttk.Checkbutton(opt,text="Apply this size handling choice to all future mismatches without asking",variable=self.var_apply_mismatch_all).grid(row=0,column=2,sticky="w",padx=6,pady=4)
        ttk.Checkbutton(opt,text="Also replace annotations/form fields on replaced pages",variable=self.var_replace_annots).grid(row=1,column=0,columnspan=2,sticky="w",padx=6,pady=4)
        ttk.Checkbutton(opt,text="Allow same replacement page to be reused inside the same original PDF",variable=self.var_allow_reuse_same).grid(row=1,column=2,sticky="w",padx=6,pady=4)
        ttk.Label(opt,text="Default is visual replacement only: original annotations/form fields stay on the original page.",style="Muted.TLabel").grid(row=2,column=0,columnspan=3,sticky="w",padx=6)

        out = self.lf(o, "6) Output Options")
        out.grid(row=6,column=0,sticky="ew",padx=10,pady=6); [out.columnconfigure(i,weight=1) for i in range(6)]
        self.chk_inplace = ttk.Checkbutton(out,text="Inplace — replace original PDFs",variable=self.var_inplace,command=self.save_settings)
        self.chk_inplace.grid(row=0,column=0,columnspan=2,sticky="w",padx=6,pady=4)
        ttk.Label(out,text="Writes temp first, then replaces original after success.",style="Muted.TLabel").grid(row=0,column=2,columnspan=4,sticky="w",padx=6,pady=4)
        ttk.Label(out,text="Output folder:").grid(row=1,column=0,sticky="w",padx=6,pady=4)
        self.entry_out=ttk.Entry(out,textvariable=self.var_outdir); self.entry_out.grid(row=1,column=1,columnspan=3,sticky="ew",padx=6,pady=4)
        ttk.Button(out,text="Browse...",command=self.browse_outdir).grid(row=1,column=4,sticky="ew",padx=6,pady=4)
        ttk.Label(out,text="Filename suffix:").grid(row=2,column=0,sticky="w",padx=6,pady=4)
        ttk.Entry(out,textvariable=self.var_suffix).grid(row=2,column=1,sticky="ew",padx=6,pady=4)
        ttk.Checkbutton(out,text="Overwrite if output exists",variable=self.var_overwrite).grid(row=2,column=2,sticky="w",padx=6,pady=4)
        ttk.Label(out,text="PDF optimization:").grid(row=3,column=0,sticky="w",padx=6,pady=4)
        ttk.Combobox(out,textvariable=self.var_pdf_optimize,state="readonly",values=PDF_OPTIMIZE_VALUES,width=34).grid(row=3,column=1,columnspan=2,sticky="ew",padx=6,pady=4)

        run = ttk.Frame(o,padding=(10,6),style="Panel.TFrame"); run.grid(row=7,column=0,sticky="ew",padx=10,pady=6); run.columnconfigure(0,weight=1)
        ttk.Button(run,text="Replace selected",command=self.replace_selected).grid(row=0,column=0,sticky="w",padx=4)
        ttk.Button(run,text="Replace all",style="Accent.TButton",command=self.replace_all).grid(row=0,column=1,sticky="w",padx=4)
        self.progress=ttk.Progressbar(run,mode="determinate"); self.progress.grid(row=0,column=2,sticky="ew",padx=(12,8)); run.columnconfigure(2,weight=1)
        self.btn_stop=ttk.Button(run,text="Stop",command=self.stop_job,state=tk.DISABLED); self.btn_stop.grid(row=0,column=3,padx=4)

        logf = self.lf(o, "Log")
        logf.grid(row=8,column=0,sticky="nsew",padx=10,pady=(6,10)); logf.columnconfigure(0,weight=1); logf.rowconfigure(0,weight=1)
        self.log_text = tk.Text(logf,height=10,width=120,wrap=tk.WORD); self.log_text.grid(row=0,column=0,sticky="nsew",padx=6,pady=6); self.tk_widgets.append(self.log_text)
        ttk.Scrollbar(logf,orient=tk.VERTICAL,command=self.log_text.yview).grid(row=0,column=1,sticky="ns")
        self.log_text.configure(yscrollcommand=lambda f,l: None)
        self.log("Ready. Add original PDFs, add replacement PDFs, then enter mapping or use Expand.")

    def make_file_list(self, parent):
        wrap = ttk.Frame(parent, style="Panel.TFrame"); wrap.columnconfigure(0,weight=1); wrap.rowconfigure(0,weight=1)
        t = DARK if self.var_dark.get() else LIGHT
        lb = tk.Listbox(wrap, selectmode=tk.EXTENDED, height=7, width=120, bg=t["entry_bg"], fg=t["entry_fg"], selectbackground=t["selection_bg"], selectforeground=t["selection_fg"], highlightbackground=t["border"], highlightcolor=t["accent"])
        lb.grid(row=0,column=0,sticky="nsew"); self.tk_widgets.append(lb)
        sv = ttk.Scrollbar(wrap,orient=tk.VERTICAL,command=lb.yview); sh=ttk.Scrollbar(wrap,orient=tk.HORIZONTAL,command=lb.xview)
        sv.grid(row=0,column=1,sticky="ns"); sh.grid(row=1,column=0,sticky="ew")
        lb.configure(yscrollcommand=sv.set,xscrollcommand=sh.set)
        return lb, wrap

    def log(self,msg):
        self.log_text.insert(tk.END,"[%s] %s\n"%(time.strftime("%H:%M:%S"),msg)); self.log_text.see(tk.END)
    def qlog(self,msg): self.q.put(msg)
    def poll(self):
        try:
            while True: self.log(self.q.get_nowait())
        except queue.Empty: pass
        self.after(100,self.poll)

    def activate_drag_drop(self, _event=None):
        if getattr(self, "_drop_active", False):
            return
        self._drop_active = hook_native_drag_drop(self, self.on_dropped_files)
        if self._drop_active:
            self.log("Drag-and-drop active: drop PDFs on the Original PDFs list or the Replacement PDF Pool list.")
        else:
            self.log("Drag-and-drop unavailable; use 'Add PDFs...' or 'Add Folder...'.")

    def _drop_target_kind(self, point):
        """Route a drop by cursor position: which input listbox is under it."""
        if point is None:
            return 'orig'
        for lb, kind in ((self.list_orig_files[0], 'orig'), (self.list_repl_files[0], 'repl')):
            try:
                x0, y0 = lb.winfo_rootx(), lb.winfo_rooty()
                if x0 <= point[0] < x0 + max(1, lb.winfo_width()) and y0 <= point[1] < y0 + max(1, lb.winfo_height()):
                    return kind
            except Exception:
                continue
        return 'orig'

    def on_dropped_files(self, pdfs, skipped, point):
        kind = self._drop_target_kind(point)
        target = self.originals if kind == 'orig' else self.replacements
        before = len(target)
        self.add_paths(kind, pdfs)
        added = len(target) - before
        label = "Original PDFs" if kind == 'orig' else "Replacement PDF Pool"
        if added or not skipped:
            self.log("Dropped onto %s: %d PDF(s) added." % (label, added))
        if skipped:
            self.log("%d non-PDF dropped item(s) ignored." % skipped)

    def get_spec_text(self):
        try: return self.txt_spec.get("1.0", tk.END).strip()
        except Exception: return ""
    def set_spec_text(self, txt):
        self.txt_spec.delete("1.0", tk.END); self.txt_spec.insert("1.0", txt or "")


    def add_files(self, kind):
        paths = filedialog.askopenfilenames(title="Select PDFs", filetypes=[("PDF files","*.pdf"),("All files","*")])
        self.add_paths(kind, paths)
    def add_folder(self, kind):
        folder = filedialog.askdirectory(title="Select folder containing PDFs")
        if not folder: return
        paths=[]
        if self.var_recursive.get():
            for root, dirs, names in os.walk(folder):
                for n in names:
                    if n.lower().endswith(".pdf"): paths.append(os.path.join(root,n))
        else:
            paths=[os.path.join(folder,n) for n in os.listdir(folder) if n.lower().endswith(".pdf")]
        self.add_paths(kind, paths)
    def add_paths(self, kind, paths):
        target = self.originals if kind=='orig' else self.replacements
        lb = self.list_orig_files[0] if kind=='orig' else self.list_repl_files[0]
        prefix = 'O' if kind=='orig' else 'R'
        cur=set(target); added=0
        for p in paths:
            p=os.path.abspath(p)
            if p.lower().endswith('.pdf') and os.path.isfile(p) and p not in cur:
                target.append(p); cur.add(p); added+=1
                lb.insert(tk.END, "%s%d | %s" % (prefix, len(target), p))
        self.log("Added %d %s PDF(s)." % (added, "original" if kind=='orig' else "replacement"))
    def remove_selected(self, kind):
        target = self.originals if kind=='orig' else self.replacements
        lb = self.list_orig_files[0] if kind=='orig' else self.list_repl_files[0]
        for i in reversed(lb.curselection()):
            del target[i]
        old=list(target); target[:]=[]; lb.delete(0,tk.END); self.add_paths(kind, old)
    def clear_files(self, kind):
        if kind=='orig': self.originals=[]; self.list_orig_files[0].delete(0,tk.END)
        else: self.replacements=[]; self.list_repl_files[0].delete(0,tk.END)

    def browse_outdir(self):
        d=filedialog.askdirectory(title="Select output folder")
        if d: self.var_outdir.set(d)

    def parse_current_spec(self):
        return parse_replacement_spec(self.get_spec_text(), self.originals, self.replacements, False, self.var_allow_reuse_same.get())

    def validate_spec_popup(self):
        try:
            mapping, warnings = self.parse_current_spec()
            if not self.resolve_size_mismatches(mapping, interactive=True, update_spec=True):
                return
            msg = "Valid replacement setting.\n\nOriginal PDFs: %d\nReplacement PDFs: %d\nMapped originals: %d" % (len(self.originals), len(self.replacements), sum(1 for v in mapping.values() if v))
            if warnings: msg += "\n\nWarnings:\n" + "\n".join(warnings[:20])
            messagebox.showinfo("Validation", msg)
        except Exception as e:
            messagebox.showerror("Validation error", str(e))

    def apply_to_all_mapping(self):
        """Apply the current replacement setting to all originals."""
        if not self.originals:
            messagebox.showinfo("No originals", "No original PDFs loaded.")
            return
        if not self.replacements:
            messagebox.showinfo("No replacements", "No replacement PDFs loaded.")
            return
        try:
            mapping, warnings = self.parse_current_spec()
        except Exception as e:
            messagebox.showerror("Spec error", str(e))
            return
        origs_with_mappings = [oi for oi, mm in mapping.items() if mm]
        if not origs_with_mappings:
            messagebox.showinfo("No mappings", "No replacement settings found. Please add mappings first.")
            return
        if len(origs_with_mappings) == len(self.originals):
            first_mapping = mapping[origs_with_mappings[0]]
            all_same = all(mapping[oi] == first_mapping for oi in origs_with_mappings)
            if all_same:
                if not self.resolve_size_mismatches(mapping, interactive=True, update_spec=True):
                    return
                msg = "All originals already have the same replacement setting.\n\n"
                msg += "Original PDFs: %d\nMapped originals: %d" % (len(self.originals), len(origs_with_mappings))
                if warnings:
                    msg += "\n\nWarnings:\n" + "\n".join(warnings[:20])
                messagebox.showinfo("Already same", msg)
                return
            else:
                messagebox.showerror("Different settings",
                    "Multiple originals have different replacement settings. Cannot apply to all.\n\n"
                    "Please clear individual settings first, or set up one original's mapping and then use this button.")
                return
        if len(origs_with_mappings) == 1:
            oi = origs_with_mappings[0]
            if messagebox.askyesno("Apply to all",
                "Found replacement setting for O%d only.\n\n"
                "Apply this setting to all %d originals?" % (oi+1, len(self.originals))):
                source_mapping = mapping[oi]
                for target_oi in range(len(self.originals)):
                    mapping[target_oi] = dict(source_mapping)
                self.set_spec_text(mapping_to_spec(mapping, False))
                self.log("Applied O%d mapping to all originals." % (oi+1))
                try:
                    mapping2, warnings2 = self.parse_current_spec()
                    self.resolve_size_mismatches(mapping2, interactive=True, update_spec=True)
                    msg = "Applied O%d mapping to all originals.\n\nOriginal PDFs: %d\nMapped originals: %d" % (oi+1, len(self.originals), len(self.originals))
                    if warnings2:
                        msg += "\n\nWarnings:\n" + "\n".join(warnings2[:20])
                    messagebox.showinfo("Applied", msg)
                except Exception as e:
                    messagebox.showerror("Post-apply error", str(e))
            return
        messagebox.showerror("Cannot apply",
            "Multiple originals have different settings. Cannot apply to all.")

    def ask_size_mode_dialog(self, oi, op, rr, osz, rsz, owner=None):
        """Ask how to handle a mismatch and return focus to the calling window."""
        owner = owner if owner is not None and owner.winfo_exists() else self
        win = tk.Toplevel(owner)
        win.title("Page size mismatch")
        t = DARK if self.var_dark.get() else LIGHT
        win.configure(bg=t["bg"])
        win.transient(owner)
        place_window_on_owner(win, owner, 560, 430)
        try: win.grab_set()
        except Exception: pass
        choice = tk.StringVar(value=self.var_size_mode.get() if self.var_size_mode.get() in SIZE_VALUES else SIZE_FIT)
        msg = (
            "Page size mismatch detected.\n\n"
            "Original: O%d page %d = %s\n"
            "Replacement: R%d page %d = %s\n\n"
            "Choose how to handle this replacement."
        ) % (oi+1, op+1, format_size(osz), rr.repl_index+1, rr.page_index+1, format_size(rsz))
        frm = ttk.Frame(win, padding=12, style="Panel.TFrame"); frm.pack(fill=tk.BOTH, expand=True)
        ttk.Label(frm, text=msg, justify=tk.LEFT).pack(anchor="w", pady=(0,8))
        for val in SIZE_VALUES:
            ttk.Radiobutton(frm, text=val, variable=choice, value=val).pack(anchor="w", pady=2)
        out = {"ok": False}
        btns = ttk.Frame(frm, style="Panel.TFrame"); btns.pack(fill=tk.X, pady=(10,0))
        def ok(): out["ok"] = True; win.destroy()
        def cancel(): out["ok"] = False; win.destroy()
        ttk.Button(btns, text="OK", style="Accent.TButton", command=ok).pack(side=tk.RIGHT, padx=4)
        ttk.Button(btns, text="Cancel", command=cancel).pack(side=tk.RIGHT, padx=4)
        win.wait_window()
        # Do not redirect to the main menu. Restore the exact caller, such as
        # Expand replacement setting, after the mismatch dialog closes.
        try:
            if owner.winfo_exists():
                owner.deiconify()
                owner.lift()
                owner.focus_force()
        except Exception:
            pass
        return choice.get() if out.get("ok") else None

    def resolve_size_mismatches(self, mapping, interactive=True, update_spec=True):
        """Check mappings for size mismatch.
        If a mapping lacks a per-page size mode, either assign the global mode
        when Apply-to-all is enabled, or ask the user per mismatched page.
        """
        changed = False
        for oi, mm in mapping.items():
            if oi < 0 or oi >= len(self.originals):
                continue
            for op, rr in sorted(mm.items()):
                osz = get_page_size(self.originals[oi], op)
                rsz = get_page_size(self.replacements[rr.repl_index], rr.page_index)
                mismatch = abs(osz[0]-rsz[0]) > 0.5 or abs(osz[1]-rsz[1]) > 0.5
                if not mismatch:
                    continue
                if rr.size_mode:
                    continue
                if self.var_apply_mismatch_all.get():
                    rr.size_mode = self.var_size_mode.get() if self.var_size_mode.get() in SIZE_VALUES else SIZE_FIT
                    changed = True
                    continue
                if not interactive:
                    return False
                picked = self.ask_size_mode_dialog(oi, op, rr, osz, rsz)
                if not picked:
                    return False
                rr.size_mode = picked
                changed = True
        if changed and update_spec:
            self.set_spec_text(mapping_to_spec(mapping, False))
            self.log("Updated replacement setting with per-page size handling for mismatched pages.")
        return True

    def resolve_single_mapping_size(self, oi, op, rr, owner=None):
        """Called by Expand... immediately after a page is mapped."""
        try:
            osz = get_page_size(self.originals[oi], op)
            rsz = get_page_size(self.replacements[rr.repl_index], rr.page_index)
            mismatch = abs(osz[0]-rsz[0]) > 0.5 or abs(osz[1]-rsz[1]) > 0.5
            if not mismatch:
                return True
            if rr.size_mode:
                return True
            if self.var_apply_mismatch_all.get():
                rr.size_mode = self.var_size_mode.get() if self.var_size_mode.get() in SIZE_VALUES else SIZE_FIT
                return True
            picked = self.ask_size_mode_dialog(oi, op, rr, osz, rsz, owner=owner)
            if not picked:
                return False
            rr.size_mode = picked
            return True
        except Exception as e:
            messagebox.showerror("Size check error", str(e), parent=owner or self)
            return False

    def check_size_mismatches(self, mapping):
        # Compatibility wrapper: all validation now resolves per-page size modes.
        return self.resolve_size_mismatches(mapping, interactive=True, update_spec=True)

    def validate_before_run(self):
        if not self.originals:
            messagebox.showerror("No originals", "Please add at least one original PDF."); return None
        if not self.replacements:
            messagebox.showerror("No replacements", "Please add at least one replacement PDF."); return None
        if not os.path.isdir(self.var_outdir.get()):
            try: os.makedirs(self.var_outdir.get())
            except Exception as e:
                messagebox.showerror("Output folder error", str(e)); return None
        if self.var_inplace.get():
            if not messagebox.askyesno("Confirm inplace replacement", "Inplace mode replaces original PDFs after success. Keep backups. Continue?"):
                return None
        try:
            mapping, warnings = self.parse_current_spec()
        except Exception as e:
            messagebox.showerror("Spec error", str(e)); return None
        if not self.check_size_mismatches(mapping):
            return None
        if self.var_replace_annots.get():
            if not messagebox.askyesno("Annotation/form replacement", "Replacing annotations/form fields is advanced. Exact annotation import is only reliable when using Replace page size; fit/crop modes are visual-only. Continue?"):
                return None
        return mapping

    def output_for_file(self, path):
        if self.var_inplace.get(): return tmp_inplace(path)
        return safe_out(path, self.var_outdir.get(), self.var_suffix.get(), self.var_overwrite.get())

    def replace_selected(self):
        sel = list(self.list_orig_files[0].curselection())
        if not sel:
            messagebox.showerror("No original selected", "Please select one or more original PDFs."); return
        self.run_replace(sel)
    def replace_all(self):
        self.run_replace(list(range(len(self.originals))))

    def validate_mapping_for_run(self, mapping, owner=None):
        parent = owner or self
        if not self.originals:
            messagebox.showerror("No originals", "Please add at least one original PDF.", parent=parent); return False
        if not self.replacements:
            messagebox.showerror("No replacements", "Please add at least one replacement PDF.", parent=parent); return False
        if not os.path.isdir(self.var_outdir.get()):
            try: os.makedirs(self.var_outdir.get())
            except Exception as e:
                messagebox.showerror("Output folder error", str(e), parent=parent); return False
        if self.var_inplace.get() and not messagebox.askyesno("Confirm inplace replacement", "Inplace mode replaces original PDFs after success. Keep backups. Continue?", parent=parent):
            return False
        if not self.check_size_mismatches(mapping): return False
        if self.var_replace_annots.get() and not messagebox.askyesno("Annotation/form replacement", "Replacing annotations/form fields is advanced. Exact annotation import is only reliable when using Replace page size; fit/crop modes are visual-only. Continue?", parent=parent):
            return False
        return True

    def run_replace_with_mapping(self, indices, mapping, owner=None):
        if self.worker and self.worker.is_alive():
            messagebox.showwarning("Busy", "A replacement job is already running.", parent=owner or self); return False
        indices = [i for i in indices if 0 <= i < len(self.originals)]
        if not indices:
            messagebox.showerror("No original selected", "No valid original PDF was selected.", parent=owner or self); return False
        if not self.validate_mapping_for_run(mapping, owner): return False
        self.stop = False
        self.progress.configure(value=0, maximum=max(1, len(indices)))
        self.btn_stop.configure(state=tk.NORMAL)
        def job():
            ok = fail = 0
            for pos, oi in enumerate(indices, 1):
                if self.stop: break
                try:
                    original = self.originals[oi]
                    out = self.output_for_file(original)
                    replace_pdf_visual(original, self.replacements, mapping.get(oi, {}), out, self.var_size_mode.get(), self.var_replace_annots.get(), self.var_pdf_optimize.get(), self.qlog)
                    if self.var_inplace.get(): os.replace(out, original); out = original
                    ok += 1; self.qlog("OK O%d -> %s" % (oi+1, out))
                except Exception as e:
                    fail += 1; self.qlog("FAILED O%d: %s" % (oi+1, e))
                self.after(0, lambda value=pos: self.progress.configure(value=value))
            self.qlog("Finished. Success: %d, Failed: %d." % (ok, fail))
            self.after(0, lambda: self.btn_stop.configure(state=tk.DISABLED))
        self.worker = threading.Thread(target=job); self.worker.daemon = True; self.worker.start()
        return True

    def run_replace(self, indices):
        mapping = self.validate_before_run()
        if mapping is None: return False
        return self.run_replace_with_mapping(indices, mapping, owner=self)

    def stop_job(self):
        self.stop=True; self.log("Stop requested.")

    def open_expand(self):
        if not self.originals or not self.replacements:
            messagebox.showerror("Missing PDFs", "Please add original PDFs and replacement PDFs before using Expand."); return
        try:
            mapping, _ = self.parse_current_spec()
        except Exception:
            mapping = {i:{} for i in range(len(self.originals))}
        win = ExpandWindow(self, mapping)
        try:
            win.lift()
            win.focus_force()
        except Exception:
            pass

    def export_mapping(self):
        p = filedialog.asksaveasfilename(title="Export replacement mapping", defaultextension=".txt", filetypes=[("Text files","*.txt"),("All files","*")])
        if not p: return
        with open(p,"w",encoding="utf-8") as f: f.write(self.get_spec_text())
    def import_mapping(self):
        p = filedialog.askopenfilename(title="Import replacement mapping", filetypes=[("Text files","*.txt"),("All files","*")])
        if not p: return
        with open(p,"r",encoding="utf-8") as f: self.set_spec_text(f.read())

    def on_close(self):
        self.save_settings(); self.destroy()

def main():
    App().mainloop()

if __name__ == "__main__":
    main()
