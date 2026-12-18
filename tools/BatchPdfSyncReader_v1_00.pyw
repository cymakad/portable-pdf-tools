# BatchPdfSyncReader_v1_00.pyw
# Python 3.8+ / Windows, macOS, Linux
# Synchronized multi-PDF reader (read-only, no output):
# - Step 1: drag & drop or file dialog to add PDFs; pick any PDF as source (PS)
# - Step 2: Alignment Method only: Top-Down 1,2,3.. (first page first, default)
#   or Bottom-Up -1,-2,-3.. (last page first). Each PDF starts at shift 0.
# - Step 3: page range on the source (negatives count from the end)
# - Step 4: render window with one graphic box per PDF. Left-click toggles,
#   right-drag selects an area (reference graphic-mode scheme); Up/Down or
#   +/-N nudges the selected boxes' page shifts as whole chunks (totals grow
#   blanks at the end, or at the beginning for Bottom-Up).
# - UI prefs (dark, range, method, shifts, geometry) persist in settings JSON.
#
# Dependencies: pypdfium2 (auto-installed), tkinter (stdlib).

from __future__ import print_function

# --- Release layout: make the sibling workbench/ package importable ---
import os as _os, sys as _sys
_RELEASE_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _RELEASE_ROOT not in _sys.path:
    _sys.path.insert(0, _RELEASE_ROOT)

import os, sys, subprocess, importlib.util, tempfile, traceback, re

def ensure_module(name, package):
    # Check-only: never auto-install. See requirements.txt.
    if importlib.util.find_spec(name) is None:
        raise RuntimeError(
            "Missing Python package: %s. Install with: "
            "pip install -r requirements.txt" % package)

try:
    ensure_module("pypdfium2", "pypdfium2")
except Exception:
    pass
try:
    import pypdfium2 as pdfium
except Exception:
    pdfium = None

import tkinter as tk
from tkinter import ttk, filedialog, messagebox

APP_NAME = "Batch PDF Sync Reader"
APP_VERSION = "ver 2.00 offset graphic"

# =====================================================================
# Shared BatchPdfTool theme v1 - identical block in every tool script.
# =====================================================================
SHARED_LIGHT = {
    "bg": "#eef1f6", "panel": "#ffffff", "panel_alt": "#f7f9fc", "panel2": "#f7f9fc",
    "text": "#101828", "muted": "#475467",
    "accent": "#175cd3", "accent_text": "#ffffff", "accent_hover": "#2970ff", "accent_pressed": "#1043a3",
    "action_bg": "#175cd3", "action_hover": "#2970ff", "action_pressed": "#1043a3", "action_text": "#ffffff",
    "border": "#6f7b8d", "canvas": "#dfe5ee",
    "entry": "#ffffff", "entry_bg": "#ffffff", "entry_fg": "#101828", "entry_focus_bg": "#eaf1ff",
    "button": "#e6eaf0", "button_bg": "#e6eaf0", "button_hover": "#d7dee8", "button_pressed": "#c5cedb", "button_fg": "#101828",
    "check_hover": "#e3e9f2", "disabled_bg": "#edf0f5", "disabled_fg": "#5d6b7e",
    "selection_bg": "#175cd3", "selection_fg": "#ffffff", "inactive_selection_bg": "#47679a", "inactive_selection_fg": "#ffffff",
    "field": "#d92d20", "selected": "#1570ef", "changed": "#b54708",
    "tab": "#e6eaf0", "tab_sel": "#ffffff", "combo": "#ffffff",
    "scroll_trough": "#e3e8ef", "scroll_thumb": "#69737f", "scroll_arrow": "#344054",
    "menu_bg": "#ffffff", "menu_fg": "#101828", "menu_active_bg": "#175cd3", "menu_active_fg": "#ffffff", "menu_disabled_fg": "#98a2b3",
    "danger": "#b42318", "error": "#fee4e2", "warning": "#fef0c7", "mapped": "#d1fadf"}
SHARED_DARK = {
    "bg": "#0c111d", "panel": "#161b26", "panel_alt": "#1d2433", "panel2": "#1d2433",
    "text": "#f2f4f7", "muted": "#cdd3dc",
    "accent": "#84caff", "accent_text": "#0c111d", "accent_hover": "#a5d8ff", "accent_pressed": "#539bf5",
    "action_bg": "#84caff", "action_hover": "#a5d8ff", "action_pressed": "#539bf5", "action_text": "#0c111d",
    "border": "#6b7488", "canvas": "#0c111d",
    "entry": "#0c111d", "entry_bg": "#0c111d", "entry_fg": "#f2f4f7", "entry_focus_bg": "#14243d",
    "button": "#2a3342", "button_bg": "#2a3342", "button_hover": "#364153", "button_pressed": "#1d2433", "button_fg": "#f2f4f7",
    "check_hover": "#232b3a", "disabled_bg": "#12161f", "disabled_fg": "#7d8598",
    "selection_bg": "#1f6feb", "selection_fg": "#ffffff", "inactive_selection_bg": "#14345c", "inactive_selection_fg": "#ffffff",
    "field": "#f97066", "selected": "#84caff", "changed": "#fdb022",
    "tab": "#1d2433", "tab_sel": "#2a3342", "combo": "#0c111d",
    "scroll_trough": "#10151f", "scroll_thumb": "#5b6880", "scroll_arrow": "#d0d5dd",
    "menu_bg": "#161b26", "menu_fg": "#f2f4f7", "menu_active_bg": "#1f6feb", "menu_active_fg": "#ffffff", "menu_disabled_fg": "#707889",
    "danger": "#f97066", "error": "#3f1d20", "warning": "#3f2c10", "mapped": "#10362a"}
LIGHT = dict(SHARED_LIGHT)
DARK = dict(SHARED_DARK)


# --- Phase 2e migration: shared app-dir helper (see header) ---
from workbench.core.app_dir_helpers import app_dir_for
# --- Phase B output-verification guards (2026-12-18) ---
from workbench.core.output_guards import NoOutputError, reject_output_collisions
def app_dir():
    return app_dir_for(__file__)


SETTINGS_FILE = os.path.join(app_dir(), "BatchPdfSyncReader_settings.json")

_DND_CALLBACK_REFS = []


def hook_native_drag_drop(tkwin, on_files):
    """Explorer WM_DROPFILES hook (Windows). on_files(pdfs, skipped, point)."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import wintypes
        user = ctypes.windll.user32
        shell = ctypes.windll.shell32
        is64 = ctypes.sizeof(ctypes.c_void_p) == 8
        LONG_PTR = ctypes.c_ssize_t
        WPARAM = ctypes.c_size_t
        LPARAM = ctypes.c_ssize_t
        HWND = wintypes.HWND
        UINT = wintypes.UINT
        BOOL = wintypes.BOOL
        HANDLE = wintypes.HANDLE
        GetWL = user.GetWindowLongPtrW if is64 else user.GetWindowLongW
        SetWL = user.SetWindowLongPtrW if is64 else user.SetWindowLongW
        GetWL.argtypes = [HWND, ctypes.c_int]
        GetWL.restype = LONG_PTR
        SetWL.argtypes = [HWND, ctypes.c_int, ctypes.c_void_p]
        SetWL.restype = LONG_PTR
        user.CallWindowProcW.argtypes = [LONG_PTR, HWND, UINT, WPARAM, LPARAM]
        user.CallWindowProcW.restype = LONG_PTR
        user.ClientToScreen.argtypes = [HWND, ctypes.c_void_p]
        user.ClientToScreen.restype = BOOL
        shell.DragAcceptFiles.argtypes = [HWND, BOOL]
        shell.DragQueryFileW.argtypes = [HANDLE, UINT, wintypes.LPWSTR, UINT]
        shell.DragQueryFileW.restype = UINT
        shell.DragQueryPoint.argtypes = [HANDLE, ctypes.c_void_p]
        shell.DragQueryPoint.restype = BOOL
        shell.DragFinish.argtypes = [HANDLE]
        proto = ctypes.WINFUNCTYPE(LONG_PTR, HWND, UINT, WPARAM, LPARAM)
        WM_DROPFILES = 0x0233
        GWL_WNDPROC = -4
        pending = []

        def wnd_proc(hwnd, msg, wp, lp):
            try:
                if msg == WM_DROPFILES and wp:
                    try:
                        pt = wintypes.POINT()
                        shell.DragQueryPoint(wp, ctypes.byref(pt))
                        user.ClientToScreen(hwnd, ctypes.byref(pt))
                        count = int(shell.DragQueryFileW(wp, 0xFFFFFFFF, None, 0))
                        buf = ctypes.create_unicode_buffer(2048)
                        names = []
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

        def _restore(_event=None):
            try:
                if old_proc:
                    SetWL(hwnd, GWL_WNDPROC, old_proc)
            except Exception:
                pass
        try:
            tkwin.bind("<Destroy>", _restore, add="+")
        except Exception:
            pass

        def split_batch(names):
            pdfs = []
            skipped = 0
            for item in names:
                p = str(item).strip().strip('"')
                q = os.path.expanduser(p)
                if os.path.isdir(q):
                    try:
                        pdfs.extend(os.path.join(q, x) for x in sorted(os.listdir(q)) if x.lower().endswith(".pdf"))
                    except Exception:
                        skipped += 1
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


# ---------------- Core (GUI-independent, testable) ----------------

def page_count(path):
    if pdfium is None:
        raise RuntimeError("PDFium (pypdfium2) is required.")
    try:
        doc = pdfium.PdfDocument(path)
    except Exception:
        # PDFium refuses to load a valid 0-page PDF at all; pypdf
        # can tell that apart from a corrupt file, so 0-page inputs
        # are reported as empty rather than corrupt.
        try:
            from pypdf import PdfReader
            reader = PdfReader(path)
            try:
                if len(reader.pages) == 0:
                    return 0
            finally:
                try:
                    reader.close()
                except Exception:
                    pass
        except Exception:
            pass
        raise
    try:
        return int(len(doc))
    finally:
        doc.close()


def _page_num_1based(tok, total):
    """1-based page number; negatives count from the end (-1 = last)."""
    t = (tok or "").strip().lower()
    if t == "last":
        return total
    n = int(t)
    if n < 0:
        n = total + n + 1
    return n


def parse_page_filter(spec, total):
    """Parse '1,3,7-9' / '-1,-2' / 'all' / 'odd' / 'even' / 'first' / 'last'.

    Negative numbers count from the end (-1 = last page). Ranges like
    '9-7' count downward. Out-of-range numbers are ignored. Duplicates are
    removed, first occurrence order is kept. Returns 0-based list.
    """
    if total <= 0:
        return []
    s = (spec or "all").strip().lower()
    if s in ("", "all", "*"):
        return list(range(total))
    out = []
    for tok in s.replace(";", ",").split(","):
        tok = tok.strip()
        if not tok:
            continue
        if tok == "first":
            out.append(0)
            continue
        if tok == "last":
            out.append(total - 1)
            continue
        if tok == "odd":
            out.extend(i for i in range(total) if (i + 1) % 2 == 1)
            continue
        if tok == "even":
            out.extend(i for i in range(total) if (i + 1) % 2 == 0)
            continue
        if tok.startswith("-") and tok[1:].strip().isdigit():
            # Single negative page, e.g. '-1' (last). Not a range.
            try:
                n = _page_num_1based(tok, total)
            except ValueError:
                raise ValueError("bad page token '%s'" % tok)
            if 1 <= n <= total:
                out.append(n - 1)
            continue
        if "-" in tok:
            a, b = tok.split("-", 1)
            a = a.strip()
            b = b.strip()
            try:
                av = _page_num_1based(a, total)
                bv = _page_num_1based(b, total)
            except ValueError:
                raise ValueError("bad range token '%s'" % tok)
            # Phase B: intersect with [1, total] BEFORE looping, so a
            # huge endpoint (1-99999999, re-parsed per keystroke)
            # cannot hang the UI.  Results are identical.
            if av <= bv:
                lo, hi = max(av, 1), min(bv, total)
                if lo <= hi:
                    out.extend(range(lo - 1, hi))
            else:
                lo, hi = max(bv, 1), min(av, total)
                if lo <= hi:
                    out.extend(range(hi - 1, lo - 2, -1))
        else:
            try:
                n = _page_num_1based(tok, total)
            except ValueError:
                raise ValueError("bad page token '%s'" % tok)
            if 1 <= n <= total:
                out.append(n - 1)
    seen = set()
    ordered = []
    for i in out:
        if i not in seen:
            seen.add(i)
            ordered.append(i)
    return ordered


def _validate_range_spec(spec, total):
    """Strict range validation for the GUI (Phase B).

    parse_page_filter() itself stays a pure, forgiving parser; the
    GUI layer rejects blank/comma-only ranges (blank does not mean
    'all' - type 'all'), tokens selecting no page, and reports
    clamped/duplicated tokens as warnings instead of dropping them
    silently.  Returns (pages_0based, warnings).
    """
    text = "" if spec is None else str(spec)
    if not text.strip() or not text.replace(";", ",").replace(",", "").strip():
        raise NoOutputError(
            "Page range is blank - enter a range such as '1,3,7-9' "
            "or 'all' (blank does not mean all pages).")
    warnings = []
    if total > 0:
        seen_tokens = []
        for tok in text.lower().replace(";", ",").split(","):
            tok = tok.strip()
            if not tok:
                raise NoOutputError(
                    "Page range %r contains an empty entry (,, or a "
                    "trailing comma)." % text)
            if tok in seen_tokens:
                warnings.append("duplicate entry %r ignored" % tok)
            seen_tokens.append(tok)
            if tok in ("all", "*", "first", "last", "odd", "even"):
                if tok == "even" and total < 2:
                    raise NoOutputError(
                        "Range entry 'even' selects no pages in a "
                        "%d-page document." % total)
                continue
            if tok.startswith("-") and tok[1:].strip().isdigit():
                n = _page_num_1based(tok, total)
                if not (1 <= n <= total):
                    raise NoOutputError(
                        "Range entry %r selects no page in a %d-page "
                        "document." % (tok, total))
                continue
            if "-" in tok:
                a, b = [x.strip() for x in tok.split("-", 1)]
                try:
                    av = _page_num_1based(a, total)
                    bv = _page_num_1based(b, total)
                except ValueError:
                    raise NoOutputError("Bad range entry %r." % tok)
                lo, hi = min(av, bv), max(av, bv)
                if hi < 1 or lo > total:
                    raise NoOutputError(
                        "Range entry %r selects no page in a %d-page "
                        "document." % (tok, total))
                if lo < 1 or hi > total:
                    warnings.append(
                        "entry %r clamped to the %d-page document"
                        % (tok, total))
                continue
            try:
                n = _page_num_1based(tok, total)
            except ValueError:
                raise NoOutputError("Bad page entry %r." % tok)
            if not (1 <= n <= total):
                raise NoOutputError(
                    "Page entry %r selects no page in a %d-page "
                    "document." % (tok, total))
    pages = parse_page_filter(text, total)
    if len(pages) != len(set(pages)):
        warnings.append("duplicate pages shown once")
    return pages, warnings


def _clamp_offset(value, count, main_len):
    """Bound an alignment offset so the step list cannot explode.

    Beyond +/-(count + main_len) every box is blank and the pad
    steps grow without limit; that is never a useful view.
    Returns (clamped_value, was_clamped).
    """
    try:
        value = int(value)
    except Exception:
        return 0, True
    bound = max(0, int(count or 0) + int(main_len or 0))
    clamped = max(-bound, min(bound, value))
    return clamped, clamped != value


def compress_pages(pages_0based):
    """[0,1,2,4,6,7] -> '1-3,5,7-8' (1-based, for display)."""
    s = sorted(set(pages_0based))
    if not s:
        return "-"
    parts = []
    a = b = s[0]
    for n in s[1:] + [None]:
        if n is not None and n == b + 1:
            b = n
            continue
        parts.append(str(a + 1) if a == b else "%d-%d" % (a + 1, b + 1))
        a = b = n if n is not None else 0
    return ",".join(parts)


# ---------------- Offset alignment model ----------------
# Each non-source PDF has one integer offset: shown_page = base_page + offset.
# Source (PS) offset is always 0. nudging a PDF moves its whole chunk, exactly
# like the examples: move up removes the head page, move down appends blanks.
# Totals grow with positive offsets: Top-Down pads blanks at the END,
# Bottom-Up pads blanks at the BEGINNING.

def _off_list(counts, offsets_by_index, src_idx):
    offs = []
    for i in range(len(counts)):
        if i == src_idx:
            offs.append(0)
        else:
            try:
                offs.append(int((offsets_by_index or {}).get(i, 0)))
            except Exception:
                offs.append(0)
    return offs


def _shifted(base, off, count):
    """base 0-based page (or None) shifted by off; None when out of range."""
    if base is None:
        return None
    p = base + off
    return p if 0 <= p < count else None


def build_sequence(counts, main, offsets_by_index, method, src_idx, extend=True):
    """Build synced reading steps from the offset model.

    main: source 0-based pages (range selection). offsets_by_index: pdf->int.
    method: 'top' (Top-Down, pads at end) or 'bottom' (Bottom-Up, pads first).
    extend: True spans every PDF's full chunk (non-aligned pages shown with
    blanks on the other side); False shows only the range steps.
    Returns dict: main, total, head (pad steps before main, bottom-up only),
    offs, page_for(pdf, step) -> 0-based page or None (blank).
    """
    main = list(main or [])
    offs = _off_list(counts, offsets_by_index, src_idx)
    pos = max([0] + [o for o in offs if o > 0])
    if not main:
        head, total = 0, 0

        def page_for(pdf_index, step):
            return None

        return {"main": main, "total": total, "head": head, "offs": offs, "page_for": page_for}
    if (method or "top") == "bottom":
        # Pad at the beginning so every non-source chunk shows from its page 0:
        # first head base + off == 0  =>  head >= main[0] + off.
        head = 0
        if extend:
            head = max([pos] + [main[0] + offs[i]
                                for i in range(len(counts)) if i != src_idx] + [0])
        total = head + len(main)

        def page_for(pdf_index, step):
            if step < 0 or step >= total or not main:
                return None
            if step < head:
                if pdf_index == src_idx:
                    return None
                return _shifted(main[0] - (head - step), offs[pdf_index], counts[pdf_index])
            return _shifted(main[step - head], offs[pdf_index], counts[pdf_index])

        return {"main": main, "total": total, "head": head, "offs": offs, "page_for": page_for}
    # Pad at the end so every non-source chunk shows through its last page:
    # last tail base + off == count - 1  =>  tail >= count - 1 - off - main[-1].
    tail = 0
    if extend:
        tail = max([pos] + [counts[i] - 1 - offs[i] - main[-1]
                            for i in range(len(counts)) if i != src_idx] + [0])
    head, total = 0, len(main) + tail

    def page_for(pdf_index, step):
        if step < 0 or step >= total or not main:
            return None
        if step < len(main):
            base = main[step]
        else:
            if pdf_index == src_idx:
                return None
            base = main[-1] + (step - len(main) + 1)
        return _shifted(base, offs[pdf_index], counts[pdf_index])

    return {"main": main, "total": total, "head": head, "offs": offs, "page_for": page_for}


def natural_key(s):
    """Natural sort key: 'file10.pdf' > 'file2.pdf'. Case-insensitive."""
    parts = re.split(r"(\d+)", str(s))
    key = []
    for p in parts:
        key.append(int(p) if p.isdigit() else p.casefold())
    return key


def sort_pdf_paths(paths):
    """Sort PDF paths by filename (natural, case-insensitive). Returns new list."""
    return sorted(paths, key=lambda p: natural_key(os.path.basename(p)))


def quant_zoom(z):
    """Quantize zoom so cache hits across slider micro-changes."""
    try:
        return round(float(z) * 20.0) / 20.0
    except Exception:
        return 1.0


_BM_CACHE = {}
_BM_ORDER = []
_BM_MAX = 24


class _RenderedPage:
    """A rendered RGB page bitmap: the PDFium stand-in for the pixmap
    the display code consumes (.width/.height/.samples,
    .tobytes("ppm"), .save(path)). Wraps a Pillow image."""

    def __init__(self, image):
        self._image = image
        self.width = int(image.width)
        self.height = int(image.height)
        self.samples = image.tobytes()

    def tobytes(self, fmt="ppm"):
        if fmt == "ppm":
            return b"P6\n%d %d\n255\n" % (self.width, self.height) + self.samples
        if fmt == "png":
            import io
            buf = io.BytesIO()
            self._image.save(buf, "PNG")
            return buf.getvalue()
        raise ValueError("unsupported pixmap format %r" % (fmt,))

    def save(self, path):
        if not path or self.width < 1 or self.height < 1:
            raise NoOutputError(
                "Rendered page is empty (%sx%s) - nothing to save."
                % (self.width, self.height))
        # Temp-verify-rename: a failed save leaves any previous
        # file at path untouched.
        folder = os.path.dirname(os.path.abspath(path))
        fd, tmp = tempfile.mkstemp(prefix=".__syncreader_tmp_",
                                   suffix=".png", dir=folder)
        os.close(fd)
        try:
            self._image.save(tmp)
            if not (os.path.exists(tmp) and os.path.getsize(tmp) > 0):
                raise NoOutputError("Saving the rendered page produced "
                                    "an empty file.")
            os.replace(tmp, path)
        except BaseException:
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except Exception:
                pass
            raise


def _render_bitmap(path, page_index, zoom):
    """Render one page via PDFium at the given zoom (no caching).

    Pixel dimensions match the original renderer exactly: PDFium's
    render() sizes each axis as ceil(page_pt * zoom), the same
    outward rounding the original pixmaps used (verified on every
    fixture page at zooms 0.5-2.0). Form appearances are drawn
    (doc.init_forms), as the original renderer drew them.
    """
    if pdfium is None:
        raise RuntimeError("PDFium (pypdfium2) is required.")
    if not (zoom and float(zoom) > 0) or float(zoom) != float(zoom) \
            or float(zoom) in (float("inf"), float("-inf")):
        raise NoOutputError("Zoom must be a finite number greater "
                            "than zero (got %r)." % (zoom,))
    doc = pdfium.PdfDocument(path)
    try:
        if not (0 <= int(page_index) < len(doc)):
            raise NoOutputError(
                "Page %s does not exist in %s (%d page(s))."
                % (page_index, os.path.basename(str(path)), len(doc)))
        doc.init_forms()
        page = doc[int(page_index)]
        try:
            img = page.render(scale=float(zoom)).to_pil()
        finally:
            page.close()
        if img.mode != "RGB":
            img = img.convert("RGB")
        return _RenderedPage(img)
    finally:
        doc.close()


def _cached_bitmap(path, page_index, zoom):
    """Cached rendered bitmap for repeated display at a zoom.

    Replaces the original's DisplayList cache: PDFium has no
    display-list object, so the cache stores the rendered bitmap,
    keyed by (abspath, page, zoom) with the same LRU behaviour as the
    original cache (touch on hit, evict oldest beyond _BM_MAX = 24).
    The visible output is the same bitmap either way.
    """
    key = (os.path.abspath(path), int(page_index), float(zoom))
    bm = _BM_CACHE.get(key)
    if bm is not None:
        try:
            _BM_ORDER.remove(key)
        except ValueError:
            pass
        _BM_ORDER.append(key)
        return bm
    bm = _render_bitmap(path, page_index, zoom)
    _BM_CACHE[key] = bm
    _BM_ORDER.append(key)
    while len(_BM_ORDER) > _BM_MAX:
        old = _BM_ORDER.pop(0)
        _BM_CACHE.pop(old, None)
    return bm


def _get_pixmap(path, page_index, zoom):
    """Rasterize via the cached bitmap; falls back to direct page render."""
    try:
        return _cached_bitmap(path, page_index, zoom)
    except Exception:
        pass
    return _render_bitmap(path, page_index, zoom)


_SIZE_CACHE = {}


def page_size_pts(path, page_index):
    """Page size in points; cached per file. Cheap (no raster)."""
    key = (os.path.abspath(path), int(page_index))
    if key in _SIZE_CACHE:
        return _SIZE_CACHE[key]
    if pdfium is None:
        raise RuntimeError("PDFium (pypdfium2) is required.")
    doc = pdfium.PdfDocument(path)
    try:
        if not (0 <= int(page_index) < len(doc)):
            raise NoOutputError(
                "Page %s does not exist in %s (%d page(s))."
                % (page_index, os.path.basename(str(path)), len(doc)))
        w, h = doc[int(page_index)].get_size()
        size = (float(w), float(h))
        if not (size[0] > 0 and size[1] > 0):
            raise NoOutputError(
                "Page %s of %s has no size (%s x %s pt)."
                % (page_index, os.path.basename(str(path)),
                   size[0], size[1]))
    finally:
        doc.close()
    if len(_SIZE_CACHE) > 2000:
        _SIZE_CACHE.clear()
    _SIZE_CACHE[key] = size
    return size


def _has_pil():
    try:
        from PIL import Image, ImageTk  # noqa
        return True
    except Exception:
        return False


_HAS_PIL = _has_pil()


def render_photoimage(path, page_index, zoom):
    """Render a page to a Tk PhotoImage.

    Display path (fastest first): PPM bytes straight into PhotoImage
    (~60x PNG, no Pillow needed), then Pillow
    frombytes, then a temp PNG file (caller must delete tmp when done).
    Returns (photo, pil_image_or_None, width, height, tmp_path_or_None).
    The PIL image lets callers composite overlays (e.g. watermark ticks)
    without re-rasterizing.
    """
    import tkinter as _tk
    try:
        pix = _get_pixmap(path, page_index, zoom)
        w, h = int(pix.width), int(pix.height)
        try:
            # Zero-copy-ish: PPM bytes direct, no encoder, no disk, no Pillow.
            return _tk.PhotoImage(data=pix.tobytes("ppm")), _pil_of(pix), w, h, None
        except Exception:
            pass
        if _HAS_PIL:
            try:
                from PIL import Image, ImageTk
                im = Image.frombytes("RGB", (w, h), pix.samples)
                return ImageTk.PhotoImage(im), im, w, h, None
            except Exception:
                pass
        fd, out = tempfile.mkstemp(prefix=".__syncreader_", suffix=".png")
        os.close(fd)
        try:
            pix.save(out)
        except Exception:
            try:
                if os.path.exists(out):
                    os.remove(out)
            except Exception:
                pass
            return None, None, 0, 0, None
        pil = None
        if _HAS_PIL:
            try:
                from PIL import Image
                pil = Image.open(out).convert("RGB")
            except Exception:
                pil = None
        return _tk.PhotoImage(file=out), pil, w, h, out
    except Exception:
        return None, None, 0, 0, None


def _pil_of(pix):
    if not _HAS_PIL:
        return None
    try:
        from PIL import Image
        return Image.frombytes("RGB", (int(pix.width), int(pix.height)), pix.samples)
    except Exception:
        return None


def render_page_png(path, page_index, zoom):
    """Legacy wrapper: render to temp PNG, return path (caller deletes) or None."""
    fd, out = tempfile.mkstemp(prefix=".__syncreader_", suffix=".png")
    os.close(fd)
    try:
        try:
            os.remove(out)
        except Exception:
            pass
        pix = _render_bitmap(path, page_index, zoom)
        pix.save(out)
        if os.path.exists(out) and os.path.getsize(out) > 0:
            return out
    except Exception:
        pass
    try:
        if os.path.exists(out):
            os.remove(out)
    except Exception:
        pass
    return None


# ---------------- GUI ----------------

class ReaderWindow(tk.Toplevel):
    """Render window: one graphic box per PDF at the current step.

    Interaction mirrors the reference graphic mode:
    left-click toggles a box, Ctrl/Shift-click extends, double-left selects
    all, right-drag draws a marquee (Ctrl/Shift adds), right-click deselects,
    double-right / Esc clears. Up/Down (keys or buttons) nudges the selected
    boxes' page offsets; each box's whole chunk moves and totals grow blanks.
    """

    def __init__(self, app, pdfs, counts, main, offsets_by_index, method, src_idx=0,
                 extend=True):
        # Phase B: reject an empty reader before creating any window.
        if not pdfs:
            raise NoOutputError("No PDFs to show in the reader.")
        if len(counts or []) != len(pdfs) or any(
                int(c or 0) < 1 for c in counts):
            raise NoOutputError(
                "Every PDF in the reader must have at least 1 page.")
        if not main:
            raise NoOutputError(
                "The range selects zero pages - nothing to show.")
        if not (0 <= int(src_idx) < len(pdfs)):
            raise NoOutputError("Source PDF index %r is out of range."
                                % (src_idx,))
        if method not in ("top", "bottom"):
            raise NoOutputError(
                "Alignment method must be 'top' or 'bottom' (got %r)."
                % (method,))
        tk.Toplevel.__init__(self, app)
        self.app = app
        self.pdfs = list(pdfs)
        self.counts = list(counts)
        self.src_idx = int(src_idx)
        self.main = list(main or [])
        if not self.pdfs:
            raise NoOutputError("No PDFs to show in the reader.")
        if len(self.counts) != len(self.pdfs) or any(
                int(c or 0) < 1 for c in self.counts):
            raise NoOutputError(
                "Every PDF in the reader must have at least 1 page.")
        if not self.main:
            raise NoOutputError(
                "The range selects zero pages - nothing to show.")
        if not (0 <= self.src_idx < len(self.pdfs)):
            raise NoOutputError("Source PDF index %r is out of range."
                                % (src_idx,))
        if method not in ("top", "bottom"):
            raise NoOutputError(
                "Alignment method must be 'top' or 'bottom' (got %r)."
                % (method,))
        self.method = method
        self.extend = bool(extend)
        self.offs = {}
        self._offset_clamp_note = ""
        for i in range(len(self.pdfs)):
            if i == self.src_idx:
                self.offs[i] = 0
            else:
                value, clamped = _clamp_offset(
                    (offsets_by_index or {}).get(i, 0) or 0,
                    self.counts[i], len(self.main))
                self.offs[i] = value
                if clamped:
                    self._offset_clamp_note = (
                        "offset for P%d clamped to %+d (larger offsets "
                        "show only blanks)" % (i + 1, value))
        self.selected = set()
        self.anchor = None
        self.step = tk.IntVar(value=0)
        # Smaller default zoom when many PDFs are shown at once.
        self.zoom = tk.DoubleVar(value=0.7 if len(self.pdfs) > 6 else 1.0)
        self.columns = tk.IntVar(value=3 if len(self.pdfs) > 9 else 2)
        self.var_nudge = tk.StringVar(value="1")
        self.cells = {}  # pdf_idx -> {box, head, img_label, img, path}
        self._marquee = None  # dict(sx, sy, moved, add, base, box?)
        self._mq_edges = None  # 4 dotted edge strips for the area box
        self._left = None  # dict(pi, mods, anchor_rx, anchor_ry)
        # Render cache + progressive pump (see render_all).
        from collections import OrderedDict as _OD
        self._cache = _OD()  # (abspath, page, qzoom) -> {img, w, h, tmp}
        self._CACHE_MAX = 80
        self._gen = 0  # bumped to cancel a stale pump
        self._queue = []
        self._boxkey = None
        self._sizes = {}  # (abspath, page) -> (w, h) pts
        self._rebuild_seq()
        self.title("Render - %d PDF(s), %d step(s)" % (len(self.pdfs), self.seq["total"]))
        self.configure(bg=self.app.theme["bg"])
        self.geometry("1200x800")
        self._build()
        self._refresh_step_list()
        self.render_all()
        if self._offset_clamp_note:
            try:
                self.sel_info.configure(text=self._offset_clamp_note)
            except Exception:
                pass
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _rebuild_seq(self):
        self.seq = build_sequence(self.counts, self.main, self.offs, self.method,
                                  self.src_idx, self.extend)
        if self.seq["total"] <= 0:
            self.step.set(0)
        else:
            self.step.set(max(0, min(self.step.get(), self.seq["total"] - 1)))

    # -- widgets --
    def _build(self):
        t = self.app.theme
        method_name = "Top-Down (1,2,3..)" if self.method == "top" else "Bottom-Up (-1,-2..)"
        bar = ttk.Frame(self, padding=6, style="Panel.TFrame")
        bar.pack(fill=tk.X)
        ttk.Button(bar, text="\u25c0 Prev", command=lambda: self.move(-1)).pack(side=tk.LEFT, padx=2)
        ttk.Button(bar, text="Next \u25b6", command=lambda: self.move(1)).pack(side=tk.LEFT, padx=2)
        self.step_combo = ttk.Combobox(bar, state="readonly", width=26)
        self.step_combo.pack(side=tk.LEFT, padx=6)
        self.step_combo.bind("<<ComboboxSelected>>", self._on_combo)
        ttk.Label(bar, text="Zoom").pack(side=tk.LEFT, padx=(8, 2))
        self.zoom_slider = ttk.Scale(bar, from_=0.3, to=2.0, variable=self.zoom, orient=tk.HORIZONTAL, length=110)
        self.zoom_slider.pack(side=tk.LEFT, padx=2)
        self.zoom_lbl = ttk.Label(bar, text="100%", width=6)
        self.zoom_lbl.pack(side=tk.LEFT, padx=2)
        self.zoom_slider.bind("<ButtonRelease-1>", lambda e: self.render_all())
        ttk.Label(bar, text="Cols").pack(side=tk.LEFT, padx=(8, 0))
        self.col_spin = ttk.Spinbox(bar, from_=1, to=6, textvariable=self.columns, width=4, command=self._relayout)
        self.col_spin.pack(side=tk.LEFT, padx=2)
        self.col_spin.bind("<Return>", lambda e: self._relayout())
        ttk.Button(bar, text="Reset offsets", command=self.reset_offsets).pack(side=tk.LEFT, padx=6)
        ttk.Label(bar, text=method_name, style="Muted.TLabel").pack(side=tk.LEFT, padx=4)

        # Nudge bar: moves the selected boxes' alignment up/down.
        nudge = ttk.Frame(self, padding=(6, 0), style="Panel.TFrame")
        nudge.pack(fill=tk.X)
        ttk.Button(nudge, text="\u25b2 Up (-1)", command=lambda: self.nudge(-1)).pack(side=tk.LEFT, padx=2)
        ttk.Button(nudge, text="\u25bc Down (+1)", command=lambda: self.nudge(1)).pack(side=tk.LEFT, padx=2)
        ttk.Label(nudge, text="N:").pack(side=tk.LEFT, padx=(8, 2))
        ttk.Entry(nudge, textvariable=self.var_nudge, width=5).pack(side=tk.LEFT, padx=2)
        ttk.Button(nudge, text="+N", command=self.nudge_pos).pack(side=tk.LEFT, padx=2)
        ttk.Button(nudge, text="-N", command=self.nudge_neg).pack(side=tk.LEFT, padx=2)
        ttk.Button(nudge, text="Select all", command=self.select_all).pack(side=tk.LEFT, padx=(8, 2))
        ttk.Button(nudge, text="Clear", command=self.clear_selection).pack(side=tk.LEFT, padx=2)
        self.sel_info = ttk.Label(nudge, text="", style="Muted.TLabel")
        self.sel_info.pack(side=tk.LEFT, padx=10)
        ttk.Label(nudge, text="Left-click adds, right-drag selects area, Up/Down nudges, Ctrl+scroll zooms.",
                  style="Muted.TLabel").pack(side=tk.LEFT, padx=10)

        # One vertical scrollbar for the whole box grid.
        outer = ttk.Frame(self, style="Panel.TFrame")
        outer.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)
        self.canvas = tk.Canvas(outer, bg=self.app.theme["canvas"], highlightthickness=0)
        self.vbar = ttk.Scrollbar(outer, orient=tk.VERTICAL, command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.vbar.set)
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.vbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.grid_frame = ttk.Frame(self.canvas, style="Panel.TFrame")
        self._win = self.canvas.create_window((0, 0), window=self.grid_frame, anchor="nw")
        self.grid_frame.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._win, width=e.width))
        self.canvas.bind_all("<MouseWheel>", self._wheel, add="+")
        self.canvas.bind_all("<Control-MouseWheel>", self._ctrl_wheel, add="+")
        self.canvas.bind_all("<Control-Button-4>", lambda e: self._ctrl_zoom_step(e, 1), add="+")
        self.canvas.bind_all("<Control-Button-5>", lambda e: self._ctrl_zoom_step(e, -1), add="+")
        self.canvas.bind("<ButtonPress-3>", self.right_press)
        self.canvas.bind("<B3-Motion>", self.right_motion)
        self.canvas.bind("<ButtonRelease-3>", self.right_release)
        self.canvas.bind("<Double-Button-3>", lambda e: self.clear_selection())
        self.bind("<Left>", lambda e: self.move(-1))
        self.bind("<Right>", lambda e: self.move(1))
        self.bind("<Prior>", lambda e: self.move(-1))
        self.bind("<Next>", lambda e: self.move(1))
        self.bind("<Home>", lambda e: self.goto(0))
        self.bind("<End>", lambda e: self.goto(self.seq["total"] - 1))
        self.bind("<Up>", lambda e: self._key_nudge(-1))
        self.bind("<Down>", lambda e: self._key_nudge(1))
        self.bind("<Escape>", lambda e: self.clear_selection())

    def _wheel(self, ev):
        # Only scroll this reader for events inside it (not the main window).
        try:
            if ev.widget.winfo_toplevel() is not self:
                return None
        except Exception:
            return None
        try:
            self.canvas.yview_scroll(int(-1 * (ev.delta / 120)) * 3, "units")
        except Exception:
            pass
        return "break"

    def _ctrl_wheel(self, ev):
        # Ctrl+scroll zooms (quantized, so the LRU cache usually hits).
        try:
            if ev.widget.winfo_toplevel() is not self:
                return None
        except Exception:
            return None
        try:
            factor = 1.1 if ev.delta > 0 else 1.0 / 1.1
            self.zoom.set(max(0.3, min(2.0, quant_zoom(self._zoom_value() * factor))))
            self.render_all()
        except Exception:
            pass
        return "break"

    def _ctrl_zoom_step(self, ev, direction):
        try:
            if ev.widget.winfo_toplevel() is not self:
                return None
        except Exception:
            return None
        try:
            factor = 1.1 if direction > 0 else 1.0 / 1.1
            self.zoom.set(max(0.3, min(2.0, quant_zoom(self._zoom_value() * factor))))
            self.render_all()
        except Exception:
            pass
        return "break"

    def _columns_value(self):
        try:
            c = int(self.columns.get())
        except Exception:
            try:
                self.sel_info.configure(
                    text="Columns must be a whole number 1-6.")
            except Exception:
                pass
            c = 2
        c = max(1, min(6, c))
        try:
            self.columns.set(c)
        except Exception:
            pass
        return c

    def _zoom_value(self):
        try:
            z = float(self.zoom.get())
            if z != z or z in (float("inf"), float("-inf")):
                raise ValueError("not finite")
        except Exception:
            try:
                self.sel_info.configure(
                    text="Zoom must be a finite number; reset to 100%.")
            except Exception:
                pass
            z = 1.0
        z = max(0.3, min(2.0, z))
        try:
            self.zoom.set(z)
        except Exception:
            pass
        return z

    def _relayout(self):
        self._columns_value()
        self.render_all()

    # -- navigation --
    def _refresh_step_list(self):
        vals = []
        for s in range(self.seq["total"]):
            if self.seq["head"] <= s < self.seq["head"] + len(self.seq["main"]):
                vals.append("Step %d/%d - SRC p%d" % (s + 1, self.seq["total"],
                                                      self.seq["main"][s - self.seq["head"]] + 1))
            elif s < self.seq["head"]:
                vals.append("Step %d/%d - head blank" % (s + 1, self.seq["total"]))
            else:
                vals.append("Step %d/%d - tail blank" % (s + 1, self.seq["total"]))
        try:
            self.step_combo["values"] = vals
            if vals:
                self.step_combo.current(min(self.step.get(), len(vals) - 1))
        except Exception:
            pass
        try:
            self.title("Render - %d PDF(s), %d step(s)" % (len(self.pdfs), self.seq["total"]))
        except Exception:
            pass

    def move(self, d):
        target = self.step.get() + d
        if self.seq["total"] and not (0 <= target < self.seq["total"]):
            try:
                self.sel_info.configure(
                    text="Already at the %s step."
                    % ("first" if target < 0 else "last"))
            except Exception:
                pass
        self.goto(target)

    def goto(self, s):
        s = max(0, min(self.seq["total"] - 1, s)) if self.seq["total"] else 0
        if s == self.step.get():
            return  # same step: boxes already show it (cache-backed)
        self.step.set(s)
        try:
            self.step_combo.current(s)
        except Exception:
            pass
        self.render_all()

    def _on_combo(self, _e=None):
        self.goto(max(0, self.step_combo.current()))

    # -- selection (reference graphic-mode scheme) --
    def _is_source_box(self, pi):
        return pi == self.src_idx

    def _focus_is_entry(self):
        try:
            w = self.focus_get()
            return w is not None and w.winfo_class() in ("Entry", "TEntry", "TCombobox", "Spinbox", "TSpinbox", "Text")
        except Exception:
            return False

    def select_all(self):
        self.selected = set(i for i in range(len(self.pdfs)) if i != self.src_idx)
        self.anchor = None
        self._paint_selection()
        self._refresh_sel_info()
        if not self.selected:
            try:
                self.sel_info.configure(
                    text="no non-source PDFs to select")
            except Exception:
                pass

    def clear_selection(self):
        if self.selected:
            self.selected = set()
            self.anchor = None
            self._paint_selection()
        self._refresh_sel_info()

    def _refresh_sel_info(self):
        try:
            if not self.selected:
                self.sel_info.configure(text="none selected")
                return
            bits = []
            for pi in sorted(self.selected):
                o = self.offs.get(pi, 0)
                bits.append("P%d(%+d)" % (pi + 1, o))
            self.sel_info.configure(text="%d selected: %s" % (len(self.selected), ", ".join(bits)))
        except Exception:
            pass

    def left_press(self, pi, event):
        self._left = {"pi": pi, "ctrl": bool(event.state & 0x0004),
                      "shift": bool(event.state & 0x0001)}
        try:
            event.widget.focus_set()
        except Exception:
            pass
        return "break"

    def left_release(self, pi, event):
        info = self._left or {}
        self._left = None
        if self._is_source_box(pi):
            return "break"
        if info.get("ctrl"):
            if pi in self.selected:
                self.selected.discard(pi)
            else:
                self.selected.add(pi)
            self.anchor = pi
        elif info.get("shift") and self.anchor is not None:
            a, b = min(self.anchor, pi), max(self.anchor, pi)
            for i in range(a, b + 1):
                if not self._is_source_box(i):
                    self.selected.add(i)
        else:
            # Plain left click ADDS to the selection so gestures continue:
            # marquee-select an area first, then left-click more boxes.
            # (Ctrl+click toggles one box off; right-click deselects.)
            self.selected.add(pi)
            self.anchor = pi
        self._paint_selection()
        self._refresh_sel_info()
        return "break"

    def double_left(self, pi, event):
        self.select_all()
        return "break"

    def _marquee_add_mode(self, event):
        return bool(event.state & (0x0001 | 0x0004))

    def right_press(self, event):
        try:
            x = self.canvas.canvasx(event.x_root - self.canvas.winfo_rootx())
            y = self.canvas.canvasy(event.y_root - self.canvas.winfo_rooty())
        except Exception:
            return "break"
        self._marquee = {"sx": x, "sy": y, "moved": False,
                         "add": self._marquee_add_mode(event),
                         "base": set(self.selected)}
        try:
            self.canvas.configure(cursor="cross")
        except Exception:
            pass
        try:
            event.widget.focus_set()
        except Exception:
            pass
        return "break"

    def box_press(self, pi, event):
        # Right press starting on a box: same marquee, remembers the box.
        self.right_press(event)
        if self._marquee is not None:
            self._marquee["box"] = pi
        return "break"

    def right_motion(self, event):
        mq = self._marquee
        if mq is None:
            return "break"
        try:
            x = self.canvas.canvasx(event.x_root - self.canvas.winfo_rootx())
            y = self.canvas.canvasy(event.y_root - self.canvas.winfo_rooty())
        except Exception:
            return "break"
        if not mq["moved"] and (x - mq["sx"]) ** 2 + (y - mq["sy"]) ** 2 < 36:
            return "break"
        mq["moved"] = True
        r = self._marquee_root_rect(event)
        if r is not None:
            self._draw_marquee_edges(*r)
        hit = self._boxes_in_rect(event)
        sel = set(mq["base"]) | hit if mq["add"] else set(hit)
        sel.discard(self.src_idx)
        if sel != self.selected:
            self.selected = sel
            self._paint_selection()
            self._refresh_sel_info()
        return "break"

    def _marquee_root_rect(self, event):
        """Marquee rect in screen coords, or None. Widgets move with scroll,
        so hit-testing and the overlay both use root coordinates."""
        try:
            x = self.canvas.canvasx(event.x_root - self.canvas.winfo_rootx())
            y = self.canvas.canvasy(event.y_root - self.canvas.winfo_rooty())
        except Exception:
            return None
        mq = self._marquee or {}
        x1, x2 = min(mq.get("sx", x), x), max(mq.get("sx", x), x)
        y1, y2 = min(mq.get("sy", y), y), max(mq.get("sy", y), y)
        try:
            cx0 = self.canvas.winfo_rootx()
            cy0 = self.canvas.winfo_rooty()
            # canvas->root offset of the scrolled origin:
            ox = cx0 - self.canvas.canvasx(0)
            oy = cy0 - self.canvas.canvasy(0)
            return (x1 + ox, y1 + oy, x2 + ox, y2 + oy)
        except Exception:
            return None

    def _boxes_in_rect(self, event):
        r = self._marquee_root_rect(event)
        if r is None:
            return set()
        rx1, ry1, rx2, ry2 = r
        hit = set()
        for pi, cell in self.cells.items():
            try:
                w = cell["box"]
                wx, wy, ww, wh = w.winfo_rootx(), w.winfo_rooty(), w.winfo_width(), w.winfo_height()
                if wx < rx2 and wx + ww > rx1 and wy < ry2 and wy + wh > ry1:
                    hit.add(pi)
            except Exception:
                pass
        return hit

    def _mq_ensure_edges(self):
        # Canvas shapes render UNDER the grid window item, so the dotted area
        # box is drawn as 4 dotted edge strips (widgets) above the boxes.
        if getattr(self, "_mq_edges", None):
            return
        t = self.app.theme
        self._mq_edges = []
        for _ in range(4):
            lb = tk.Label(self.grid_frame, bitmap="gray50", fg="#2f80ed",
                          bg=t["panel"], borderwidth=0, highlightthickness=0)
            lb.bind("<B3-Motion>", self.right_motion)
            lb.bind("<ButtonRelease-3>", self.right_release)
            self._mq_edges.append(lb)

    def _draw_marquee_edges(self, rx1, ry1, rx2, ry2):
        """Place the dotted area box (screen rect) over the grid."""
        try:
            self._mq_ensure_edges()
            gf = self.grid_frame
            gx1, gy1 = rx1 - gf.winfo_rootx(), ry1 - gf.winfo_rooty()
            gx2, gy2 = rx2 - gf.winfo_rootx(), ry2 - gf.winfo_rooty()
            th = 4
            geos = [(gx1, gy1, gx2 - gx1, th), (gx1, gy2 - th, gx2 - gx1, th),
                    (gx1, gy1, th, gy2 - gy1), (gx2 - th, gy1, th, gy2 - gy1)]
            for lb, (x, y, w, h) in zip(self._mq_edges, geos):
                lb.place(x=int(x), y=int(y), width=max(2, int(w)), height=max(2, int(h)))
                lb.lift()
        except Exception:
            pass

    def _hide_marquee_edges(self):
        for lb in getattr(self, "_mq_edges", None) or []:
            try:
                lb.place_forget()
            except Exception:
                pass

    def _end_marquee(self):
        self._marquee = None
        self._hide_marquee_edges()
        try:
            self.canvas.configure(cursor="")
        except Exception:
            pass

    def right_release(self, event):
        mq = self._marquee
        self._end_marquee()
        if mq is not None and mq.get("moved"):
            self.anchor = None
            self._paint_selection()
            self._refresh_sel_info()
            return "break"
        # Plain right-click: deselect box, or clear all on empty space.
        pi = (mq or {}).get("box")
        if pi is None:
            self.clear_selection()
        elif pi in self.selected:
            self.selected.discard(pi)
            self._paint_selection()
            self._refresh_sel_info()
        return "break"

    def _key_nudge(self, delta):
        if self._focus_is_entry():
            return
        self.nudge(delta)

    # -- offset nudging: each selected box's whole chunk moves --
    def _nudge_amount(self):
        raw = str(self.var_nudge.get()).strip()
        try:
            n = int(raw)
        except ValueError:
            n = None
        if n is None or n <= 0:
            try:
                self.sel_info.configure(
                    text="N must be a positive whole number (got %r); "
                    "nothing nudged." % raw)
            except Exception:
                pass
            return None
        return n

    def nudge(self, delta):
        if not self.selected:
            try:
                self.sel_info.configure(text="select PDF box(es) first")
            except Exception:
                pass
            return
        try:
            delta = int(delta)
        except Exception:
            delta = 0
        if delta == 0:
            try:
                self.sel_info.configure(text="nudge amount is zero; "
                                        "nothing moved")
            except Exception:
                pass
            return
        changed = clamped_any = False
        for pi in self.selected:
            if pi == self.src_idx:
                continue
            value, clamped = _clamp_offset(
                int(self.offs.get(pi, 0)) + delta,
                self.counts[pi], len(self.main))
            clamped_any = clamped_any or clamped
            if value != self.offs.get(pi, 0):
                changed = True
            self.offs[pi] = value
        if not changed:
            try:
                self.sel_info.configure(
                    text="offset limit reached; larger offsets show "
                    "only blanks")
            except Exception:
                pass
            return
        self._after_off_change()
        if clamped_any:
            try:
                self.sel_info.configure(
                    text="offset clamped: larger offsets show only "
                    "blanks")
            except Exception:
                pass

    def nudge_pos(self):
        n = self._nudge_amount()
        if n is None:
            return
        self.nudge(n)

    def nudge_neg(self):
        n = self._nudge_amount()
        if n is None:
            return
        self.nudge(-n)

    def reset_offsets(self):
        if all(int(self.offs.get(i, 0) or 0) == 0
               for i in range(len(self.pdfs))):
            try:
                self.sel_info.configure(text="offsets already all zero")
            except Exception:
                pass
            return
        for i in range(len(self.pdfs)):
            self.offs[i] = 0
        self._after_off_change()

    def _after_off_change(self):
        self._rebuild_seq()
        self._refresh_step_list()
        self.render_all()
        self._refresh_sel_info()

    # -- rendering: one graphic box per PDF --
    def _off(self, pi):
        return 0 if pi == self.src_idx else int(self.offs.get(pi, 0))

    def _header(self, pi, page):
        is_src = pi == self.src_idx
        tag = "PS" if is_src else "P%d %+d" % (pi + 1, self._off(pi))
        if page is None:
            return "[%s] %s - (blank)" % (tag, os.path.basename(self.pdfs[pi]))
        s = self.step.get()
        k = s - self.seq["head"]
        if 0 <= k < len(self.seq["main"]):
            return "[%s] %s - p%d (SRC p%d)" % (tag, os.path.basename(self.pdfs[pi]),
                                                page + 1, self.seq["main"][k] + 1)
        if s < self.seq["head"]:
            return "[%s] %s - p%d (head pad)" % (tag, os.path.basename(self.pdfs[pi]), page + 1)
        return "[%s] %s - p%d (tail pad)" % (tag, os.path.basename(self.pdfs[pi]), page + 1)

    def _bind_box(self, widget, pi):
        widget.bind("<ButtonPress-1>", lambda e, _pi=pi: self.left_press(_pi, e))
        widget.bind("<ButtonRelease-1>", lambda e, _pi=pi: self.left_release(_pi, e))
        widget.bind("<Double-Button-1>", lambda e, _pi=pi: self.double_left(_pi, e))
        widget.bind("<ButtonPress-3>", lambda e, _pi=pi: self.box_press(_pi, e))
        widget.bind("<B3-Motion>", self.right_motion)
        widget.bind("<ButtonRelease-3>", self.right_release)
        widget.bind("<Double-Button-3>", lambda e: self.clear_selection())

    def _paint_selection(self):
        t = self.app.theme
        prev = getattr(self, "_painted_sel", set())
        changed = set(self.selected) ^ set(prev)
        for pi, cell in self.cells.items():
            try:
                cell["box"].configure(
                    highlightbackground=t["accent"] if pi in self.selected else t["border"])
            except Exception:
                pass
        # Repaint boxes whose tick state flipped (watermark on/off, no re-raster).
        if changed:
            try:
                z = self._zoom_value()
            except Exception:
                z = 1.0
            for pi in changed:
                if pi in self.cells:
                    try:
                        self._paint_box(pi, z)
                    except Exception:
                        pass
        self._painted_sel = set(self.selected)

    def _watermarked(self, pil_img):
        """A big translucent RED check in the middle of the page (selection tick)."""
        try:
            from PIL import Image, ImageDraw, ImageTk
            base = pil_img.convert("RGBA")
            w, h = base.size
            if w < 10 or h < 10:
                return None
            r, g, b = (239, 68, 68)  # reference red #ef4444
            ov = Image.new("RGBA", base.size, (0, 0, 0, 0))
            dr = ImageDraw.Draw(ov)
            lw = max(4, int(min(w, h) * 0.07))
            try:
                dr.line([(w * 0.28, h * 0.55), (w * 0.45, h * 0.70), (w * 0.74, h * 0.30)],
                        fill=(r, g, b, 120), width=lw, joint="curve")
            except Exception:
                dr.line([(w * 0.28, h * 0.55), (w * 0.45, h * 0.70), (w * 0.74, h * 0.30)],
                        fill=(r, g, b, 120), width=lw)
            return ImageTk.PhotoImage(Image.alpha_composite(base, ov).convert("RGB"))
        except Exception:
            return None

    # -- render cache (LRU; owns fallback temp files) --
    def _cache_get(self, key):
        try:
            e = self._cache.pop(key)
            self._cache[key] = e
            return e
        except KeyError:
            return None

    def _cache_put(self, key, entry):
        try:
            self._cache[key] = entry
            while len(self._cache) > self._CACHE_MAX:
                _k, old = self._cache.popitem(last=False)
                tmp = (old or {}).get("tmp")
                if tmp:
                    try:
                        if os.path.exists(tmp):
                            os.remove(tmp)
                    except Exception:
                        pass
        except Exception:
            pass

    def _cache_clear(self):
        try:
            for _k, e in list(self._cache.items()):
                tmp = (e or {}).get("tmp")
                if tmp:
                    try:
                        if os.path.exists(tmp):
                            os.remove(tmp)
                    except Exception:
                        pass
            self._cache.clear()
        except Exception:
            pass

    def _page_size(self, pi, page):
        key = (os.path.abspath(self.pdfs[pi]), int(page))
        s = self._sizes.get(key)
        if s is None:
            try:
                s = page_size_pts(self.pdfs[pi], page)
            except Exception:
                s = (595.0, 842.0)
            if len(self._sizes) > 2000:
                self._sizes.clear()
            self._sizes[key] = s
        return s

    def _fit_zoom(self, pi, page, z):
        """Cap zoom so wide grids don't raster more pixels than displayed."""
        try:
            cw = self.canvas.winfo_width()
            if cw < 50:
                return max(0.15, float(z))
            ncols = self._columns_value()
            col = max(160.0, float(cw) / ncols - 28.0)
            w, _h = self._page_size(pi, page)
            return max(0.15, min(float(z), col / max(1.0, float(w))))
        except Exception:
            return z

    def render_all(self):
        t = self.app.theme
        z = self._zoom_value()
        try:
            self.zoom_lbl.configure(text="%d%%" % int(round(z * 100)))
        except Exception:
            pass
        self._refresh_step_list()
        self._gen += 1  # cancel any in-flight pump
        ncols = self._columns_value()
        layout_key = (ncols, tuple(self.pdfs))
        if getattr(self, "_boxkey", None) != layout_key:
            # Structure changed (first open / cols / file set): rebuild widgets.
            for w in self.grid_frame.winfo_children():
                w.destroy()
            self.cells = {}
            for k, pi in enumerate(range(len(self.pdfs))):
                box = tk.Frame(self.grid_frame, bg=t["panel"], highlightthickness=3,
                               highlightbackground=t["border"])
                box.grid(row=k // ncols, column=k % ncols, sticky="nsew", padx=4, pady=4)
                self.grid_frame.rowconfigure(k // ncols, weight=1)
                self.grid_frame.columnconfigure(k % ncols, weight=1)
                head = ttk.Label(box, text="", style="Muted.TLabel", wraplength=320)
                head.pack(fill=tk.X, padx=2, pady=(2, 0))
                lab = ttk.Label(box, text="")
                lab.pack(fill=tk.BOTH, expand=True, padx=2, pady=2)
                self.cells[pi] = {"box": box, "head": head, "img_label": lab,
                                  "img": None, "path": None, "page": None}
                self._bind_box(box, pi)
                self._bind_box(head, pi)
                self._bind_box(lab, pi)
            self._boxkey = layout_key
        else:
            # Same layout: re-grid in case column count changed row mapping.
            for k, pi in enumerate(range(len(self.pdfs))):
                try:
                    self.cells[pi]["box"].grid_configure(row=k // ncols, column=k % ncols)
                except Exception:
                    pass
        self.selected = set(i for i in self.selected if 0 <= i < len(self.pdfs))
        for pi, cell in self.cells.items():
            page = self.seq["page_for"](pi, self.step.get())
            cell["page"] = page
            try:
                cell["head"].configure(text=self._header(pi, page))
            except Exception:
                pass
            if page is None:
                try:
                    cell["img_label"].configure(image="", text="( blank )")
                except Exception:
                    pass
                cell["img"] = None
        self._paint_selection()
        self._refresh_sel_info()
        # Progressive fill: keep old images until the pump repaints (no flicker).
        self._queue = [pi for pi in range(len(self.pdfs))
                       if self.cells[pi].get("page") is not None]
        self._pump(self._gen)
        try:
            self.canvas.yview_moveto(0.0)
        except Exception:
            pass

    def _pump(self, gen, per_slice=6):
        if gen != self._gen:
            return
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return
        z = self._zoom_value()
        done = 0
        while self._queue and done < per_slice:
            if gen != self._gen:
                return
            pi = self._queue.pop(0)
            done += 1
            try:
                self._paint_box(pi, z)
            except Exception as exc:
                # Never leave a stale page image under a new header.
                cell = self.cells.get(pi) or {}
                try:
                    cell["img_label"].configure(
                        image="", text="Render failed: %s" % exc)
                    cell["img"] = None
                except Exception:
                    pass
        if self._queue and gen == self._gen:
            try:
                self.after_idle(lambda _g=gen: self._pump(_g))
            except Exception:
                pass

    def _paint_box(self, pi, z):
        cell = self.cells.get(pi)
        if cell is None:
            return
        page = cell.get("page")
        lab = cell["img_label"]
        if page is None:
            return
        ze = quant_zoom(self._fit_zoom(pi, page, z))
        key = (os.path.abspath(self.pdfs[pi]), int(page), ze)
        e = self._cache_get(key)
        if e is None:
            photo, pil, w, h, tmp = render_photoimage(self.pdfs[pi], page, ze)
            if photo is None:
                try:
                    lab.configure(text="Render failed.")
                except Exception:
                    pass
                return
            e = {"img": photo, "pil": pil, "w": w, "h": h, "tmp": tmp}
            self._cache_put(key, e)
        disp = e["img"]  # keep reference below
        if pi in self.selected and e.get("pil") is not None:
            wm = self._watermarked(e["pil"])
            if wm is not None:
                disp = wm
        cell["img"] = disp
        cell["path"] = e.get("tmp")
        try:
            lab.configure(image=disp, text="")
        except Exception:
            pass

    def _on_close(self):
        # Hand offsets back to the main window (keyed by path) and persist.
        try:
            for i, p in enumerate(self.pdfs):
                v = 0 if i == self.src_idx else int(self.offs.get(i, 0) or 0)
                if v:
                    self.app.offsets[p] = v
                elif p in self.app.offsets:
                    del self.app.offsets[p]
            if not self.app._save_settings():
                messagebox.showerror(
                    APP_NAME,
                    "Offsets could not be saved to the settings file; "
                    "the previous settings were left untouched.")
            self.app._refresh_summary()
        except Exception:
            pass
        try:
            self._gen += 1  # stop the pump
            self._queue = []
        except Exception:
            pass
        try:
            self.canvas.unbind_all("<MouseWheel>")
        except Exception:
            pass
        try:
            self.canvas.unbind_all("<Control-MouseWheel>")
        except Exception:
            pass
        self._end_marquee()
        # Temp PNGs (fallback path only) are cache-owned; one central cleanup.
        self._cache_clear()
        self.destroy()


class App(tk.Tk):
    def __init__(self):
        tk.Tk.__init__(self)
        self.theme = LIGHT
        self._dark = tk.BooleanVar(value=False)
        self.pdfs = []
        self.counts = []
        self.offsets = {}  # pdf path -> int page shift (source PS stays 0)
        self._pending_offsets = {}
        self.var_range = tk.StringVar(value="all")
        self.var_method = tk.StringVar(value="top")  # 'top' or 'bottom'
        self.var_extend = tk.BooleanVar(value=True)  # show non-aligned pages too
        self.src_idx = 0  # source PDF position; independent of sort order
        self._settings_geom = None
        self._load_settings()
        self.theme = DARK if self._dark.get() else LIGHT
        self.title("%s %s" % (APP_NAME, APP_VERSION))
        self.configure(bg=self.theme["bg"])
        self.geometry(self._settings_geom or "1020x760")
        self._build()
        self._apply_theme()
        hook_native_drag_drop(self, self._on_drop)
        self._refresh_all()
        self.protocol("WM_DELETE_WINDOW", self._on_app_close)

    # -- offsets keyed by path (immune to sort/move) --
    def _offs_by_index(self):
        self._clamp_src()
        out = {}
        for i, p in enumerate(self.pdfs):
            if i == self.src_idx:
                continue
            count = self.counts[i] if i < len(self.counts) else 0
            value, _clamped = _clamp_offset(
                self.offsets.get(p, 0) or 0, count, self._src_total())
            out[i] = value
        return out

    def _drop_missing_offsets(self):
        keep = set(self.pdfs)
        for p in [k for k in self.offsets if k not in keep]:
            try:
                del self.offsets[p]
            except Exception:
                pass

    # -- settings (JSON, UI prefs only; never PDF contents) --
    def _load_settings(self):
        try:
            if not os.path.isfile(SETTINGS_FILE):
                return
            with open(SETTINGS_FILE, "r", encoding="utf-8") as fh:
                d = fh.read().strip()
            if not d:
                return
            import json as _json
            s = _json.loads(d)
            if not isinstance(s, dict):
                return
            if isinstance(s.get("dark"), bool):
                self._dark.set(s["dark"])
            if isinstance(s.get("range"), str):
                self.var_range.set(s["range"][:64])
            if s.get("method") in ("top", "bottom"):
                self.var_method.set(s["method"])
            if isinstance(s.get("extend"), bool):
                self.var_extend.set(s["extend"])
            if isinstance(s.get("offsets"), dict):
                self._pending_offsets = {}
                for k, v in s["offsets"].items():
                    try:
                        self._pending_offsets[str(k)] = int(v)
                    except Exception:
                        pass
            if isinstance(s.get("geometry"), str) and re.match(r"^\d+x\d+", s["geometry"]):
                self._settings_geom = s["geometry"][:32]
        except Exception:
            pass

    def _restore_offsets_by_name(self):
        """Re-apply saved offsets matched by filename (best effort)."""
        pending = getattr(self, "_pending_offsets", None)
        if not pending:
            return
        base_to_off = {}
        for k, v in pending.items():
            base_to_off.setdefault(os.path.basename(k), v)
        for i, p in enumerate(self.pdfs):
            v = base_to_off.get(os.path.basename(p))
            if v:
                count = self.counts[i] if i < len(self.counts) else 0
                value, clamped = _clamp_offset(v, count,
                                               self._src_total())
                if value:
                    self.offsets[p] = value
                if clamped:
                    self._offset_clamp_note = (
                        "saved offset for %s clamped to %+d"
                        % (os.path.basename(p), value))

    def _save_settings(self):
        """Persist UI prefs atomically; return True on success.

        This is the reader's only persistent write (there is no
        export/save-as operation).  Temp-verify-rename means a
        failed save leaves the previous settings untouched, and
        callers that matter (reader/app close) report the failure
        instead of silently losing offsets.
        """
        try:
            import json as _json
            # The settings file must never overwrite a queued PDF.
            reject_output_collisions([SETTINGS_FILE], self.pdfs)
            try:
                geom = self.geometry()
            except Exception:
                geom = self._settings_geom or "1020x760"
            method = self.var_method.get()
            if method not in ("top", "bottom"):
                raise NoOutputError(
                    "Alignment method %r is not valid; settings not "
                    "saved." % (method,))
            s = {"dark": bool(self._dark.get()),
                 "range": self.var_range.get(), "method": method,
                 "extend": bool(self.var_extend.get()),
                 "offsets": {os.path.basename(k): int(v)
                             for k, v in self.offsets.items() if v},
                 "geometry": geom}
            text = _json.dumps(s, indent=2)
            if not text.strip() or not isinstance(_json.loads(text), dict):
                raise NoOutputError("Settings serialised to nothing; "
                                    "previous settings kept.")
            folder = os.path.dirname(os.path.abspath(SETTINGS_FILE))
            fd, tmp = tempfile.mkstemp(prefix=".__syncreader_settings_",
                                       suffix=".json", dir=folder)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(text)
                with open(tmp, "r", encoding="utf-8") as fh:
                    _json.loads(fh.read())
                os.replace(tmp, SETTINGS_FILE)
            except BaseException:
                try:
                    if os.path.exists(tmp):
                        os.remove(tmp)
                except Exception:
                    pass
                raise
            return True
        except Exception:
            return False

    def _on_app_close(self):
        if not self._save_settings():
            messagebox.showerror(
                APP_NAME,
                "Settings could not be saved; the previous settings "
                "file was left untouched.")
        try:
            self.destroy()
        except Exception:
            pass

    # -- theme --
    def _apply_theme(self):
        t = DARK if self._dark.get() else LIGHT
        self.theme = t
        try:
            self.configure(bg=t["bg"])
            try:
                self.main_canvas.configure(bg=t["panel"])
            except Exception:
                pass
            s = ttk.Style(self)
            try:
                s.theme_use("clam")
            except Exception:
                pass
            # Base surfaces
            s.configure("TFrame", background=t["panel"])
            s.configure("Panel.TFrame", background=t["panel"])
            s.configure("TLabel", background=t["panel"], foreground=t["text"])
            s.configure("Muted.TLabel", background=t["panel"], foreground=t["muted"])
            s.configure("TLabelframe", background=t["panel"], foreground=t["text"],
                        bordercolor=t["border"])
            s.configure("TLabelframe.Label", background=t["panel"], foreground=t["text"])
            # Buttons with visible hover / pressed states in both modes
            s.configure("TButton", background=t["button_bg"], foreground=t["button_fg"],
                        bordercolor=t["border"], focusthickness=1, focuscolor=t["accent"])
            s.map("TButton",
                  background=[("active", t["button_hover"]), ("pressed", t["button_pressed"])],
                  foreground=[("disabled", t["disabled_fg"])],
                  bordercolor=[("focus", t["accent"])])
            s.configure("Accent.TButton", background=t["action_bg"], foreground=t["action_text"],
                        bordercolor=t["accent"])
            s.map("Accent.TButton",
                  background=[("active", t["action_hover"]), ("pressed", t["action_pressed"])],
                  foreground=[("disabled", t["disabled_fg"])])
            s.configure("TCheckbutton", background=t["panel"], foreground=t["text"])
            s.map("TCheckbutton", background=[("active", t["check_hover"])])
            s.configure("TRadiobutton", background=t["panel"], foreground=t["text"])
            s.configure("TEntry", fieldbackground=t["entry_bg"], foreground=t["entry_fg"],
                        bordercolor=t["border"], insertcolor=t["text"])
            s.configure("TCombobox", fieldbackground=t["entry_bg"], foreground=t["entry_fg"],
                        background=t["combo"], bordercolor=t["border"], arrowcolor=t["text"])
            # Readonly comboboxes (Edit PDF, step selector, target-list chooser):
            # clam otherwise renders unreadable field/selection colors.
            s.map("TCombobox",
                  fieldbackground=[("readonly", "disabled", t["disabled_bg"]),
                                   ("readonly", "focus", t["entry_focus_bg"]),
                                   ("readonly", t["entry_bg"])],
                  foreground=[("readonly", "disabled", t["disabled_fg"]),
                              ("readonly", t["entry_fg"])],
                  selectbackground=[("readonly", "focus", t["selection_bg"]),
                                    ("readonly", t["selection_bg"])],
                  selectforeground=[("readonly", t["selection_fg"])],
                  background=[("readonly", "pressed", t["button_pressed"]),
                              ("readonly", "active", t["button_hover"]),
                              ("readonly", t["combo"])],
                  arrowcolor=[("readonly", "disabled", t["disabled_fg"]),
                              ("readonly", t["text"])])
            s.configure("TSpinbox", fieldbackground=t["entry_bg"], foreground=t["entry_fg"],
                        background=t["entry_bg"], bordercolor=t["border"], arrowcolor=t["text"])
            # Treeview: readable rows, headings and selection in both modes
            s.configure("Treeview", background=t["entry_bg"], foreground=t["entry_fg"],
                        fieldbackground=t["entry_bg"], bordercolor=t["border"], rowheight=22)
            s.configure("Treeview.Heading", background=t["tab"], foreground=t["text"])
            s.map("Treeview",
                  background=[("selected", t["selection_bg"])],
                  foreground=[("selected", t["selection_fg"])])
            s.map("Treeview.Heading", background=[("active", t["tab_sel"])])
            # Scrollbars / scale matched to the mode
            s.configure("Vertical.TScrollbar", background=t["scroll_thumb"],
                        troughcolor=t["scroll_trough"], bordercolor=t["scroll_trough"],
                        arrowcolor=t["scroll_arrow"])
            s.configure("Horizontal.TScrollbar", background=t["scroll_thumb"],
                        troughcolor=t["scroll_trough"], bordercolor=t["scroll_trough"],
                        arrowcolor=t["scroll_arrow"])
            s.configure("Horizontal.TScale", background=t["panel"], troughcolor=t["scroll_trough"])
            # Plain-tk listboxes
            for lb in (getattr(self, "pdf_list", None),):
                if lb is None:
                    continue
                try:
                    lb.configure(bg=t["entry_bg"], fg=t["entry_fg"],
                                 selectbackground=t["selection_bg"],
                                 selectforeground=t["selection_fg"],
                                 highlightbackground=t["border"], highlightcolor=t["accent"],
                                 activestyle="none")
                except Exception:
                    pass
            # Dropdown listboxes / menus that ttk does not skin
            try:
                self.option_add("*TCombobox*Listbox.background", t["entry_bg"])
                self.option_add("*TCombobox*Listbox.foreground", t["entry_fg"])
                self.option_add("*TCombobox*Listbox.selectBackground", t["selection_bg"])
                self.option_add("*TCombobox*Listbox.selectForeground", t["selection_fg"])
                self.option_add("*Listbox*Background", t["entry_bg"])
                self.option_add("*Listbox*Foreground", t["entry_fg"])
                self.option_add("*Listbox*selectBackground", t["selection_bg"])
                self.option_add("*Listbox*selectForeground", t["selection_fg"])
                self.option_add("*Menu*Background", t["menu_bg"])
                self.option_add("*Menu*Foreground", t["menu_fg"])
                self.option_add("*Menu*activeBackground", t["menu_active_bg"])
                self.option_add("*Menu*activeForeground", t["menu_active_fg"])
            except Exception:
                pass
        except Exception:
            pass

    # -- layout --
    def _build(self):
        top = ttk.Frame(self, padding=8, style="Panel.TFrame")
        top.pack(fill=tk.X, padx=8, pady=(8, 0))
        ttk.Label(top, text=APP_NAME, font=("TkDefaultFont", 13, "bold")).pack(side=tk.LEFT)
        ttk.Label(top, text=APP_VERSION, style="Muted.TLabel").pack(side=tk.LEFT, padx=8)
        ttk.Checkbutton(top, text="Dark", variable=self._dark, command=self._on_theme).pack(side=tk.RIGHT)

        hint = ttk.Label(self, text="Step 1: add PDFs, pick source (PS)  >  Step 2: alignment method  >  Step 3: page range  >  Step 4: render.  Nudge alignment per PDF inside the render window.",
                         style="Muted.TLabel", padding=(8, 4))
        hint.pack(fill=tk.X, padx=8)

        # Scrollable body so small screens can reach every step.
        # The top action bar stays fixed; only the steps scroll.
        body = ttk.Frame(self, style="Panel.TFrame")
        body.pack(fill=tk.BOTH, expand=True)
        t0 = self.theme
        self.main_canvas = tk.Canvas(body, bg=t0["panel"], highlightthickness=0)
        self.main_vbar = ttk.Scrollbar(body, orient=tk.VERTICAL, command=self.main_canvas.yview)
        self.main_canvas.configure(yscrollcommand=self.main_vbar.set)
        self.main_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.main_vbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.main_inner = ttk.Frame(self.main_canvas, style="Panel.TFrame")
        self._main_win = self.main_canvas.create_window((0, 0), window=self.main_inner, anchor="nw")
        self.main_inner.bind("<Configure>", self._main_scroll_update)
        self.main_canvas.bind("<Configure>", self._main_scroll_update)
        self.bind_all("<MouseWheel>", self._main_wheel, add="+")
        try:
            self.minsize(560, 400)
        except Exception:
            pass
        host = self.main_inner

        # Step 1
        f1 = ttk.LabelFrame(host, text="Step 1 - PDFs (drag & drop files/folders anywhere, or use Add)", padding=6)
        f1.pack(fill=tk.X, padx=8, pady=4)
        btns = ttk.Frame(f1, style="Panel.TFrame")
        btns.pack(fill=tk.X)
        for txt, cmd in [("Add PDFs...", self.add_pdfs), ("Remove", self.remove_sel),
                         ("Clear", self.clear_all), ("Up", lambda: self._move_sel(-1)),
                         ("Down", lambda: self._move_sel(1)),
                         ("Sort A-Z", self.sort_by_filename),
                         ("Set as Source", self.set_as_source)]:
            ttk.Button(btns, text=txt, command=cmd).pack(side=tk.LEFT, padx=2)
        self.pdf_list = tk.Listbox(f1, height=6, selectmode=tk.EXTENDED)
        self.pdf_list.pack(fill=tk.X, pady=(6, 0))
        self.pdf_list.bind("<<ListboxSelect>>", lambda e: self._refresh_all(keep_link_sel=True))
        self.pdf_info = ttk.Label(f1, text="", style="Muted.TLabel")
        self.pdf_info.pack(fill=tk.X)

        # Step 2: alignment method only. Fine alignment happens per-PDF
        # graphic box inside the render window (select + move up/down).
        f2 = ttk.LabelFrame(host, text="Step 2 - Alignment Method", padding=6)
        f2.pack(fill=tk.X, padx=8, pady=4)
        ttk.Radiobutton(f2, text="Top-Down: 1,2,3,4,5... (align the first page first)",
                        variable=self.var_method, value="top",
                        command=self._on_method).pack(anchor="w", padx=4, pady=2)
        ttk.Radiobutton(f2, text="Bottom-Up: -1,-2,-3,-4,-5... (align the last page first)",
                        variable=self.var_method, value="bottom",
                        command=self._on_method).pack(anchor="w", padx=4, pady=2)
        ttk.Label(f2, text="Default is Top-Down. Each PDF starts at shift 0; adjust shifts in the render window.",
                  style="Muted.TLabel").pack(anchor="w", padx=4)

        # Step 3
        f3 = ttk.LabelFrame(host, text="Step 3 - Page range on SOURCE (PS)", padding=6)
        f3.pack(fill=tk.X, padx=8, pady=4)
        ttk.Label(f3, text="Range (e.g. 1,3,7-9, -1 for last):").pack(side=tk.LEFT)
        self.range_entry = ttk.Entry(f3, textvariable=self.var_range, width=26)
        self.range_entry.pack(side=tk.LEFT, padx=6)
        self.range_entry.bind("<KeyRelease>", lambda e: self._refresh_summary())
        ttk.Checkbutton(f3, text="Show non-aligned pages too", variable=self.var_extend,
                        command=self._on_extend).pack(side=tk.LEFT, padx=6)
        self.range_info = ttk.Label(f3, text="", style="Muted.TLabel")
        self.range_info.pack(side=tk.LEFT, padx=10)

        # Step 4
        f4 = ttk.Frame(host, padding=6, style="Panel.TFrame")
        f4.pack(fill=tk.X, padx=8, pady=(0, 8))
        ttk.Button(f4, text="Step 4: Open render window", style="Accent.TButton",
                   command=self.open_reader).pack(side=tk.LEFT, padx=2)
        ttk.Label(f4, text="Read-only. In the render window, click boxes to select and nudge alignment up/down.",
                  style="Muted.TLabel").pack(side=tk.LEFT, padx=10)

    def _main_scroll_update(self, _e=None):
        """Sync inner width, scroll region, and scrollbar visibility."""
        try:
            self.main_canvas.itemconfigure(self._main_win, width=max(1, self.main_canvas.winfo_width()))
            self.main_canvas.configure(scrollregion=self.main_canvas.bbox("all"))
            need = self.main_inner.winfo_reqheight() > max(1, self.main_canvas.winfo_height())
            if need:
                self.main_vbar.pack(side=tk.RIGHT, fill=tk.Y)
            else:
                self.main_vbar.pack_forget()
                self.main_canvas.yview_moveto(0.0)
        except Exception:
            pass

    def _main_wheel(self, ev):
        # Only scroll the main window for events inside it (not reader popups).
        try:
            if ev.widget.winfo_toplevel() is not self:
                return None
            y0 = self.main_canvas.winfo_rooty()
            if not (y0 <= ev.y_root <= y0 + max(1, self.main_canvas.winfo_height())):
                return None
            if self.main_vbar.winfo_ismapped():
                self.main_canvas.yview_scroll(int(-1 * (ev.delta / 120)) * 3, "units")
                return "break"
        except Exception:
            pass
        return None

    def _on_theme(self):
        self._apply_theme()
        self._refresh_all()
        self._save_settings()

    # -- pdf list ops --
    def _on_drop(self, pdfs, skipped, _point=None):
        self.add_paths(pdfs)
        if skipped:
            messagebox.showinfo(APP_NAME, "%d non-PDF item(s) skipped." % skipped)

    def add_pdfs(self):
        paths = filedialog.askopenfilenames(title="Select PDFs", filetypes=[("PDF", "*.pdf")])
        self.add_paths(paths)

    def add_paths(self, paths):
        """Add PDFs, reporting every rejection distinctly (Phase B):
        duplicates, missing/non-PDF, corrupt and 0-page files are
        counted and named, never silently skipped.  Returns a
        counts dict.  An empty path list is a dialog cancel: no-op.
        """
        counts = {"added": 0, "duplicate": 0, "missing": 0,
                  "non_pdf": 0, "corrupt": 0, "zero_page": 0}
        if not paths:
            return counts
        fresh = []
        seen = set(os.path.normcase(os.path.abspath(p)) for p in self.pdfs)
        problems = []
        for p in paths:
            key = os.path.normcase(os.path.abspath(str(p)))
            if key in seen:
                counts["duplicate"] += 1
                problems.append("duplicate: %s" % os.path.basename(str(p)))
            elif not os.path.isfile(p):
                counts["missing"] += 1
                problems.append("not found: %s" % p)
            elif not str(p).lower().endswith(".pdf"):
                counts["non_pdf"] += 1
                problems.append("not a PDF: %s" % os.path.basename(str(p)))
            else:
                seen.add(key)
                fresh.append(p)
        if fresh:
            page_counts = self._count_many(fresh)
            for p, c in zip(fresh, page_counts):
                if c is None:
                    counts["corrupt"] += 1
                    problems.append("cannot read: %s"
                                    % os.path.basename(str(p)))
                    continue
                if c <= 0:
                    counts["zero_page"] += 1
                    problems.append("0 pages: %s"
                                    % os.path.basename(str(p)))
                    continue
                self.pdfs.append(p)
                counts["added"] += 1
            self.counts = [self._safe_count(p) for p in self.pdfs]
            self._clamp_src()
            self._restore_offsets_by_name()
        self._refresh_all()
        if problems:
            messagebox.showwarning(
                APP_NAME,
                "Added %d PDF(s). Not added:\n- %s"
                % (counts["added"], "\n- ".join(problems)))
        return counts

    def _count_many(self, paths):
        """page_count per file, threaded; returns list of int|None aligned with paths."""
        if len(paths) <= 4:
            out = []
            for p in paths:
                try:
                    out.append(page_count(p))
                except Exception:
                    out.append(None)
            return out
        try:
            from concurrent.futures import ThreadPoolExecutor
        except Exception:
            return [self._safe_count(p) or None for p in paths]

        def one(p):
            try:
                return page_count(p)
            except Exception:
                return None

        with ThreadPoolExecutor(max_workers=min(8, len(paths))) as ex:
            return list(ex.map(one, paths))

    def _safe_count(self, p):
        try:
            return page_count(p)
        except Exception:
            return 0

    def _clamp_src(self):
        if not self.pdfs:
            self.src_idx = 0
        else:
            self.src_idx = max(0, min(int(self.src_idx), len(self.pdfs) - 1))

    def remove_sel(self):
        sel = sorted(self.pdf_list.curselection(), reverse=True)
        if not sel:
            self.pdf_info.configure(
                text="Nothing removed: select PDF(s) in the list first.")
            return
        old = list(self.pdfs)
        src_path = old[self.src_idx] if 0 <= self.src_idx < len(old) else None
        for i in sel:
            del self.pdfs[i]
        self.counts = [self._safe_count(p) for p in self.pdfs]
        self._drop_missing_offsets()
        if not self.pdfs:
            self.src_idx = 0
        elif src_path in self.pdfs:
            self.src_idx = self.pdfs.index(src_path)
        else:
            # Source file removed: fall back to first PDF.
            self.src_idx = 0
            messagebox.showinfo(APP_NAME, "Source was removed.\nSource is now %s."
                               % os.path.basename(self.pdfs[0]))
        self._refresh_all()

    def clear_all(self):
        if not self.pdfs:
            self.pdf_info.configure(text="List already empty.")
            return
        self.pdfs = []
        self.counts = []
        self.offsets = {}
        self.src_idx = 0
        self._refresh_all()

    def sort_by_filename(self):
        if len(self.pdfs) < 2:
            self.pdf_info.configure(
                text="Nothing to sort: add at least two PDFs.")
            return
        old = list(self.pdfs)
        src_path = old[self.src_idx] if 0 <= self.src_idx < len(old) else old[0]
        new = sort_pdf_paths(old)
        if new == old:
            return
        self.pdfs = new
        self.counts = [self._safe_count(p) for p in self.pdfs]
        # Sorting never changes the source file: it just moves with the sort.
        # Offsets are keyed by path, so nothing else moves.
        self.src_idx = new.index(src_path)
        self._refresh_all()

    def set_as_source(self):
        sel = list(self.pdf_list.curselection())
        if len(sel) != 1:
            messagebox.showinfo(APP_NAME, "Select exactly one PDF to set as source (PS).")
            return
        i = sel[0]
        if i == self.src_idx:
            messagebox.showinfo(APP_NAME, "That PDF is already the source (PS).")
            return
        self.src_idx = i
        # New source => old shifts referenced old source pages: reset.
        self.offsets = {}
        messagebox.showinfo(APP_NAME, "Source (PS) is now P%d | %s.\nOffsets were reset to 0."
                           % (i + 1, os.path.basename(self.pdfs[i])))
        self._refresh_all()

    def _move_sel(self, d):
        sel = list(self.pdf_list.curselection())
        if len(sel) != 1:
            self.pdf_info.configure(
                text="Select exactly one PDF to move.")
            return
        i = sel[0]
        j = i + d
        if not (0 <= j < len(self.pdfs)):
            self.pdf_info.configure(
                text="Already at the %s of the list."
                % ("top" if j < 0 else "bottom"))
        if 0 <= j < len(self.pdfs):
            old = list(self.pdfs)
            src_path = old[self.src_idx] if 0 <= self.src_idx < len(old) else None
            self.pdfs[i], self.pdfs[j] = self.pdfs[j], self.pdfs[i]
            self.counts = [self._safe_count(p) for p in self.pdfs]
            # Up/Down never changes which file is source; it only moves position.
            # Offsets are keyed by path, so they follow automatically.
            if src_path in self.pdfs:
                self.src_idx = self.pdfs.index(src_path)
            self._refresh_all()
            try:
                self.pdf_list.selection_set(j)
            except Exception:
                pass

    # -- refresh --
    def _refresh_all(self, keep_link_sel=False):
        t = self.theme
        self._clamp_src()
        try:
            self.pdf_list.configure(bg=t["entry_bg"], fg=t["entry_fg"],
                                    selectbackground=t["selection_bg"], selectforeground=t["selection_fg"])
        except Exception:
            pass
        sel = set(self.pdf_list.curselection())
        self.pdf_list.delete(0, tk.END)
        for i, p in enumerate(self.pdfs):
            n = self.counts[i] if i < len(self.counts) else "?"
            tag = " [PS]" if i == self.src_idx else ""
            self.pdf_list.insert(tk.END, "P%d%s | %d pages | %s" % (i + 1, tag, n, os.path.basename(p)))
        for i in sel:
            if i < self.pdf_list.size():
                self.pdf_list.selection_set(i)
        if self.pdfs:
            self.pdf_info.configure(text="%d PDF(s). Source PS = P%d; shifts: %s."
                                    % (len(self.pdfs), self.src_idx + 1, self._offs_brief()))
        else:
            self.pdf_info.configure(text="No PDFs yet - Add PDFs or drag & drop files/folders onto this window.")
        self._refresh_summary()

    def _offs_brief(self):
        bits = []
        for i, p in enumerate(self.pdfs):
            v = self.offsets.get(p, 0)
            if i != self.src_idx and v:
                bits.append("P%d%+d" % (i + 1, v))
        return ", ".join(bits) if bits else "all 0"

    def _on_method(self):
        self._save_settings()
        self._refresh_summary()

    def _src_total(self):
        if self.counts and 0 <= self.src_idx < len(self.counts):
            return self.counts[self.src_idx]
        return 0

    def _parsed_filter(self):
        try:
            pages, warnings = _validate_range_spec(
                self.var_range.get(), self._src_total())
            self._range_warnings = warnings
            return pages, None
        except Exception as ex:
            self._range_warnings = []
            return None, str(ex)

    def _on_extend(self):
        self._save_settings()
        self._refresh_summary()

    def _refresh_summary(self):
        filt, err = self._parsed_filter()
        if err:
            self.range_info.configure(text="Range error: %s" % err)
            return
        if not self.pdfs:
            self.range_info.configure(text="Add PDFs first.")
            return
        if not filt:
            self.range_info.configure(
                text="Range selects zero pages - Open will be refused. "
                "Enter a range such as '1,3,7-9' or 'all'.")
            return
        seq = build_sequence(self.counts, filt, self._offs_by_index(),
                             self.var_method.get(), self.src_idx, self.var_extend.get())
        pad = seq["head"] if self.var_method.get() == "bottom" else seq["total"] - len(seq["main"])
        text = ("SRC %s -> %d step(s) + %d pad = total %d" %
                (compress_pages(filt), len(seq["main"]), pad, seq["total"]))
        warnings = getattr(self, "_range_warnings", [])
        if warnings:
            text += "  Warning: " + "; ".join(warnings)
        self.range_info.configure(text=text)

    # -- open reader --
    def open_reader(self):
        if pdfium is None:
            messagebox.showerror(APP_NAME, "PDFium (pypdfium2) is required.")
            return
        if len(self.pdfs) < 1:
            messagebox.showerror(
                APP_NAME, "No PDFs in the list - add at least one PDF "
                "first; nothing to show.")
            return
        if self.var_method.get() not in ("top", "bottom"):
            messagebox.showerror(
                APP_NAME, "Alignment method %r is not valid."
                % (self.var_method.get(),))
            return
        # Re-count fresh: a file deleted/changed since add must be
        # reported here, not shown as blank boxes on stale counts.
        fresh_counts = []
        problems = []
        for p in self.pdfs:
            if not os.path.isfile(p):
                problems.append("not found: %s" % p)
                fresh_counts.append(0)
                continue
            try:
                c = page_count(p)
            except Exception as exc:
                problems.append("cannot read %s (%s)"
                                % (os.path.basename(p), exc))
                fresh_counts.append(0)
                continue
            if c < 1:
                problems.append("0 pages: %s" % os.path.basename(p))
            fresh_counts.append(c)
        if problems:
            self.counts = fresh_counts
            self._refresh_all()
            messagebox.showerror(
                APP_NAME,
                "Reader not opened - fix or remove:\n- %s"
                % "\n- ".join(problems))
            return
        self.counts = fresh_counts
        filt, err = self._parsed_filter()
        if err:
            messagebox.showerror(APP_NAME, "Page range error: %s" % err)
            return
        if not filt:
            # Zero-page range guard (kept, suite model): distinct
            # total-failure dialog, no empty reader window.
            messagebox.showerror(
                APP_NAME,
                "The range selects zero pages - nothing to show. "
                "Enter a range such as '1,3,7-9' or 'all'.")
            return
        seq = build_sequence(self.counts, filt, self._offs_by_index(),
                             self.var_method.get(), self.src_idx, self.var_extend.get())
        if seq["total"] <= 0:
            messagebox.showerror(APP_NAME, "Nothing to show.")
            return
        ReaderWindow(self, self.pdfs, self.counts, filt, self._offs_by_index(),
                     self.var_method.get(), self.src_idx, self.var_extend.get())


def main():
    if pdfium is None:
        try:
            r = tk.Tk()
            r.withdraw()
            messagebox.showerror(APP_NAME, "PDFium (pypdfium2) is required.\nInstall it with: pip install pypdfium2")
            r.destroy()
        except Exception:
            pass
        return
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
