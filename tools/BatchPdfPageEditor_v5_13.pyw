# BatchPdfPageOrganizer_Dark_GS_Visual.pyw
# Python 3.6+ / Windows, macOS, Linux
# PDF page organiser with:
# - dark GUI and scrollbars
# - built-in PDFium page rendering (no external renderer needed)
# - renderer-enhanced blank-page detection
# - list advanced editor + graphical thumbnail editor
# - right-click selection, drag reorder, double-right-click page view

from __future__ import print_function

# --- Release layout: make the sibling workbench/ package importable ---
import os as _os, sys as _sys
_RELEASE_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _RELEASE_ROOT not in _sys.path:
    _sys.path.insert(0, _RELEASE_ROOT)

import os, sys, json, glob, shutil, queue, threading, subprocess, tempfile, traceback, importlib.util, time, copy, re
try:
    from concurrent.futures import ThreadPoolExecutor
except Exception:
    ThreadPoolExecutor = None

# ---------------- Dependencies ----------------
def _pdf_pkg():
    return "PyPDF2<3" if sys.version_info < (3, 8) else "pypdf"

def ensure_pdf_lib():
    if importlib.util.find_spec("pypdf") is None and importlib.util.find_spec("PyPDF2") is None:
        raise RuntimeError(
            "Missing Python package: pypdf. Install with: "
            "pip install -r requirements.txt")
try:
    ensure_pdf_lib()
except Exception:
    try:
        import tkinter as tk
        from tkinter import messagebox
        r=tk.Tk(); r.withdraw(); messagebox.showerror("Dependency error", traceback.format_exc()); r.destroy()
    except Exception:
        pass
    raise
try:
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import NameObject, BooleanObject, ArrayObject, TextStringObject, DictionaryObject
except Exception:
    from PyPDF2 import PdfReader, PdfWriter
    from PyPDF2.generic import NameObject, BooleanObject, ArrayObject, TextStringObject, DictionaryObject

import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, filedialog, messagebox


# ---------------- Optional advanced PDF backends ----------------
def _ensure_optional_pdf_backends():
    """Note optional engines used by v3.5 when present.
    PDFium (pypdfium2) is used for fast thumbnails and blank-page
    detection; Pillow backs its bitmap conversion. pdfrw is used to rebuild AcroForm
    parent/Kids relationships so repeated widgets on different pages remain one
    logical field after page deletion/reorder. PyPDFForm is imported opportunistically.
    """
    # Check-only: optional backends are used when present, never
    # auto-installed. pypdfium2/Pillow come from requirements.txt;
    # pdfrw/PyPDFForm are optional extras (see README).
    packages = [("pypdfium2", "pypdfium2"), ("PIL", "Pillow"), ("pdfrw", "pdfrw"), ("PyPDFForm", "PyPDFForm")]
    for module_name, package_name in packages:
        importlib.util.find_spec(module_name)
try:
    _ensure_optional_pdf_backends()
except Exception:
    pass
try:
    import pypdfium2 as pdfium
except Exception:
    pdfium = None
try:
    import pdfrw
except Exception:
    pdfrw = None
try:
    import PyPDFForm  # noqa: F401
except Exception:
    PyPDFForm = None

APP_NAME="Batch PDF Pages Editor"
APP_VERSION="ver 5.13 resource-pruned output"

def app_dir():
    try:
        return os.path.dirname(os.path.abspath(sys.executable if getattr(sys,"frozen",False) else __file__))
    except Exception:
        return os.getcwd()
SETTINGS_FILE=os.path.join(app_dir(),"batch_pdf_page_editor_settings.json")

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

LIGHT={"bg":"#f3f4f6","panel":"#ffffff","panel_alt":"#f8fafc","text":"#000000","muted":"#111827","accent":"#003ea8","accent_hover":"#0057d9","accent_pressed":"#002f7a","accent_text":"#ffffff","border":"#374151","entry_bg":"#ffffff","entry_fg":"#000000","button_bg":"#e5e7eb","button_fg":"#000000","disabled_bg":"#e5e7eb","disabled_fg":"#6b7280","canvas":"#e5e7eb"}
DARK={"bg":"#000000","panel":"#111827","panel_alt":"#1f2937","text":"#ffffff","muted":"#f9fafb","accent":"#1d4ed8","accent_hover":"#2563eb","accent_pressed":"#1e40af","accent_text":"#ffffff","border":"#d1d5db","entry_bg":"#111827","entry_fg":"#ffffff","button_bg":"#374151","button_fg":"#ffffff","disabled_bg":"#05070a","disabled_fg":"#6b7280","canvas":"#030712"}
LIGHT.update(SHARED_LIGHT);DARK.update(SHARED_DARK)



# ---------------- Native drag-and-drop for PDF files (Windows) ----------------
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


# ---------------- Scrollable GUI helpers ----------------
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
        self.vbar.set(*self.canvas.yview())
        self.hbar.set(*self.canvas.xview())

    def _on_canvas_configure(self, event=None):
        req_width = self.inner.winfo_reqwidth()
        canvas_width = self.canvas.winfo_width()
        self.canvas.itemconfigure(self.window_id, width=max(req_width, canvas_width))
        self._update_scroll_region()

    def _bind_wheel(self, event=None):
        self.canvas.bind_all("<MouseWheel>", self._on_mousewheel)
        self.canvas.bind_all("<Shift-MouseWheel>", self._on_shift_mousewheel)
        self.canvas.bind_all("<Button-4>", self._on_mousewheel)
        self.canvas.bind_all("<Button-5>", self._on_mousewheel)

    def _unbind_wheel(self, event=None):
        self.canvas.unbind_all("<MouseWheel>")
        self.canvas.unbind_all("<Shift-MouseWheel>")
        self.canvas.unbind_all("<Button-4>")
        self.canvas.unbind_all("<Button-5>")

    def _on_mousewheel(self, event):
        if getattr(event, "num", None) == 4:
            self.canvas.yview_scroll(-3, "units")
        elif getattr(event, "num", None) == 5:
            self.canvas.yview_scroll(3, "units")
        else:
            delta = int(-1 * (event.delta / 120)) if getattr(event, "delta", 0) else 0
            self.canvas.yview_scroll(delta * 3, "units")

    def _on_shift_mousewheel(self, event):
        delta = int(-1 * (event.delta / 120)) if getattr(event, "delta", 0) else 0
        self.canvas.xview_scroll(delta * 3, "units")


# ---------------- PDFium rendering helpers ----------------
# --- Phase 2d migration: shared shell helper (see header) ---
from workbench.core.shell_helpers import is_executable
from workbench.core.output_guards import (
    NoOutputError, reject_output_collisions, require_nonblank_text,
    require_nonempty, require_positive, write_pdf_atomically)
def _render_page_pil(pdf,page_index,scale):
    """Render one page with PDFium at `scale`; return a PIL RGB image
    or None. Widget appearances are initialised before rendering, as
    the original renderers drew them."""
    if pdfium is None: return None
    doc=pdfium.PdfDocument(pdf)
    try:
        try: doc.init_forms()
        except Exception: pass
        return doc[page_index].render(scale=float(scale)).to_pil().convert("RGB")
    finally:
        doc.close()
def _render_page_pil_at(pdf,page_index,dpi):
    """Render one page with PDFium at `dpi`, sized round-half-up per
    axis - the pixel dimensions the original external renderer
    produced (its own render() rounds up instead, which would add a
    pixel row/column). Return a PIL RGB image or None."""
    if pdfium is None: return None
    import math
    from pypdfium2 import raw as pdfium_c
    doc=pdfium.PdfDocument(pdf)
    try:
        try: doc.init_forms()
        except Exception: pass
        page=doc[page_index]
        pw,ph=page.get_size()
        scale=float(dpi)/72.0
        width=int(math.floor(pw*scale+0.5)); height=int(math.floor(ph*scale+0.5))
        bitmap=pdfium.PdfBitmap.new_native(width,height,format=pdfium_c.FPDFBitmap_BGR,rev_byteorder=True)
        try:
            bitmap.fill_rect((255,255,255,255),0,0,width,height)
            flags=pdfium_c.FPDF_ANNOT
            pdfium_c.FPDF_RenderPageBitmap(bitmap,page,0,0,width,height,0,flags)
            if page.formenv:
                pdfium_c.FPDF_FFLDraw(page.formenv,bitmap,page,0,0,width,height,0,flags)
            img=bitmap.to_pil()
        finally:
            bitmap.close()
        if img.mode!="RGB": img=img.convert("RGB")
        return img
    finally:
        doc.close()
def render_page_photo(pdf,page_index,dpi=60,color=True):
    fd,tmp=tempfile.mkstemp(prefix=".__pdf_view_",suffix=".ppm" if color else ".pgm"); os.close(fd)
    try:
        try: os.remove(tmp)
        except Exception: pass
        img=_render_page_pil_at(pdf,page_index,dpi)
        if img is None: raise RuntimeError("PDFium render unavailable")
        if not color: img=img.convert("L")
        img.save(tmp)
        photo=tk.PhotoImage(file=tmp)
        return photo,tmp
    except Exception:
        try:
            if os.path.exists(tmp): os.remove(tmp)
        except Exception: pass
        return None,None



def render_thumbnail_file(pdf, page_index, dpi=28):
    """Render one PDF page to a temporary PPM file and return the file path."""
    fd, tmp = tempfile.mkstemp(prefix=".__pdf_thumb_", suffix=".ppm")
    os.close(fd)
    try:
        try:
            os.remove(tmp)
        except Exception:
            pass
        img = _render_page_pil_at(pdf, page_index, dpi)
        if img is None:
            raise RuntimeError("PDFium render unavailable")
        img.save(tmp)
        if os.path.exists(tmp) and os.path.getsize(tmp) > 0:
            return tmp
    except Exception:
        pass
    try:
        if os.path.exists(tmp):
            os.remove(tmp)
    except Exception:
        pass
    return None



def render_page_png_pdfium(pdf, page_index, zoom=0.32):
    """Render a page to PNG using PDFium. Returns temp PNG path or None."""
    if pdfium is None:
        return None
    fd, out = tempfile.mkstemp(prefix=".__pdf_thumb_pdfium_", suffix=".png")
    os.close(fd)
    try:
        try: os.remove(out)
        except Exception: pass
        img = _render_page_pil(pdf, page_index, float(zoom))
        if img is None:
            raise RuntimeError("PDFium render unavailable")
        img.save(out)
        if os.path.exists(out) and os.path.getsize(out) > 0:
            return out
    except Exception:
        pass
    try:
        if os.path.exists(out): os.remove(out)
    except Exception:
        pass
    return None


def render_page_png_for_box(pdf, page_index, box_w, box_h):
    """Render page close to the actual displayed pixel box.
    Graphic mode now sizes thumbnails from pages-per-row, so rendering follows
    the target image size instead of a separate fixed thumbnail box size.
    """
    try:
        w, h = page_size(PdfReader(pdf).pages[page_index])
        zoom = max(0.08, min(4.0, min(float(box_w) / max(1.0, float(w)), float(box_h) / max(1.0, float(h)))))
    except Exception:
        zoom = 0.32
    p = render_page_png_pdfium(pdf, page_index, zoom=zoom)
    if p:
        return p
    try:
        dpi = max(18, min(300, int(72 * zoom)))
        return render_thumbnail_file(pdf, page_index, dpi=dpi)
    except Exception:
        return None

def rendered_white(pdf,page_index,threshold=250,tolerance=0.0005):
    try:
        img=_render_page_pil_at(pdf,page_index,24)
    except Exception:
        return None
    if img is None: return None
    pix=img.convert("L").tobytes()
    non=sum(1 for b in bytearray(pix) if b<threshold); total=max(1,len(pix))
    return float(non)/float(total) <= tolerance


# ---------------- PDF helpers ----------------
def page_count(path): return len(PdfReader(path).pages)
def page_size(page):
    b=page.mediabox
    try: return round(float(b.width),2), round(float(b.height),2)
    except Exception: return round(float(b.getWidth()),2), round(float(b.getHeight()),2)
def collect_page_sizes(paths):
    d={}
    for p in paths:
        r=PdfReader(p)
        for pg in r.pages:
            s=page_size(pg); d[s]=d.get(s,0)+1
    return d
def contents(page):
    try: return page.get_contents()
    except Exception:
        try: return page.getContents()
        except Exception: return None
def content_data(obj):
    if obj is None: return b""
    try: return obj.get_data() or b""
    except Exception: pass
    try:
        if isinstance(obj,list): return b"".join([x.get_data() for x in obj])
    except Exception: pass
    return b"nonempty"
def structurally_blank(page): return len(content_data(contents(page)).replace(b"\x00",b"").strip())==0
def is_blank_page(page,pdf=None,index=None):
    if structurally_blank(page): return True
    if pdf is not None and index is not None:
        try:
            v=rendered_white(pdf,index)
            if v is not None: return bool(v)
        except Exception: pass
    return False
def parse_spec(spec,total):
    """Parse a page range into 0-based page indices.

    [Phase A output guards] Blank means blank: an empty range is an
    error, not "all pages" (explicit "all" still works).  A 0-page
    input, an invalid token, and a range that matches no page of
    this document all raise NoOutputError naming the cause, instead
    of silently yielding an empty (or, for Remove, complement-empty)
    result.  Range iteration is clamped to the document, so a huge
    endpoint cannot hang the UI; the returned indices for every
    previously-valid spec are identical, descending ranges included.
    """
    try:
        total=int(total)
    except Exception:
        total=0
    if total<=0:
        raise NoOutputError("Input PDF has 0 pages - there is nothing to output.")
    spec=require_nonblank_text(spec,"Page range").lower()
    if spec=="all": return list(range(total))
    out=[]
    for tok in spec.replace(";",",").split(","):
        tok=tok.strip()
        if not tok: continue
        if tok=="first": out.append(0); continue
        if tok=="last": out.append(total-1); continue
        if tok=="odd": out += [i for i in range(total) if (i+1)%2==1]; continue
        if tok=="even": out += [i for i in range(total) if (i+1)%2==0]; continue
        if "-" in tok:
            a,b=tok.split("-",1)
            try:
                av=total if a.strip()=="last" else int(a)
                bv=total if b.strip()=="last" else int(b)
            except ValueError:
                raise NoOutputError("Invalid page range token %r. Use e.g. all, first, last, odd, even, 1-3,5,last." % tok)
            if bv>=av:
                out += [n-1 for n in range(max(av,1),min(bv,total)+1)]
            else:
                out += [n-1 for n in range(min(av,total),max(bv,1)-1,-1)]
        else:
            try:
                n=total if tok=="last" else int(tok)
            except ValueError:
                raise NoOutputError("Invalid page range token %r. Use e.g. all, first, last, odd, even, 1-3,5,last." % tok)
            if 1<=n<=total: out.append(n-1)
    if not out:
        raise NoOutputError("Page range %r matches no page of this %d-page PDF - the output would be empty." % (spec,total))
    return out

def _validate_range_syntax(spec):
    """[Phase A] Instruction-level range check for pre-flight.

    Validates grammar only (blank / invalid token), without a page
    count, so a defect that is wrong for every file rejects the
    whole run before any write, while a range that merely matches
    nothing in one particular file stays a per-item skip.
    """
    spec=require_nonblank_text(spec,"Page range").lower()
    if spec=="all": return spec
    seen=False
    for tok in spec.replace(";",",").split(","):
        tok=tok.strip()
        if not tok: continue
        seen=True
        if tok in ("first","last","odd","even"): continue
        parts=tok.split("-",1) if "-" in tok else [tok]
        for part in parts:
            if part.strip()=="last": continue
            try:
                int(part)
            except ValueError:
                raise NoOutputError("Invalid page range token %r. Use e.g. all, first, last, odd, even, 1-3,5,last." % tok)
    if not seen:
        raise NoOutputError("Page range is blank. Enter a range such as 'all' or '1-3' (blank does not mean 'all').")
    return spec
def writer_add_blank(wr,w,h):
    try: wr.add_blank_page(width=w,height=h)
    except Exception: wr.addBlankPage(width=w,height=h)

def rotate_page_clockwise(page, degrees):
    """Rotate a pypdf/PyPDF2 page clockwise by 90, 180, or 270 degrees.
    Kept as a helper for Python 3.6+ and both pypdf/PyPDF2 APIs.
    """
    try:
        deg = int(degrees or 0) % 360
    except Exception:
        deg = 0
    if deg == 0:
        return page
    if deg not in (90, 180, 270):
        raise ValueError("Rotation must be 90, 180, or 270 degrees")
    try:
        return page.rotate(deg)  # pypdf newer API: clockwise positive degrees
    except Exception:
        pass
    try:
        return page.rotate_clockwise(deg)  # pypdf older/newer compatibility
    except Exception:
        pass
    try:
        return page.rotateClockwise(deg)  # PyPDF2 legacy API
    except Exception:
        pass
    # Last-resort low-level update preserving current /Rotate if API names differ.
    try:
        current = int(page.get('/Rotate', 0) or 0)
        page[NameObject('/Rotate')] = (current + deg) % 360
    except Exception:
        raise
    return page
def _resolve_pdf_obj(obj):
    try:
        return obj.get_object()
    except Exception:
        return obj


def _clone_for_writer(obj, wr):
    try:
        if hasattr(obj, "clone"):
            return obj.clone(wr)
    except Exception:
        pass
    try:
        return wr._add_object(obj)
    except Exception:
        return obj


def _writer_widget_refs(wr):
    refs=[]
    for page in wr.pages:
        try:
            annots=_resolve_pdf_obj(page.get("/Annots"))
            if not annots:
                continue
            for ref in annots:
                obj=_resolve_pdf_obj(ref)
                if obj and obj.get("/Subtype")=="/Widget":
                    refs.append(ref)
        except Exception:
            pass
    return refs


def _preserve_forms_adobe_repeat_names(wr, readers):
    """Basic AcroForm preservation before the pdfrw repair pass.

    Important v5.0 change:
    - Do NOT rename duplicate field names to Field#1, Field#2.
    - Repeated widgets must keep their effective original field name so the
      pdfrw repair pass can group them back under one parent field with /Kids.

    This function only performs a conservative first-pass AcroForm copy for
    pypdf output.  The authoritative linked repeated-field tree is rebuilt by
    pdfrw_rebuild_page_scoped_field_relationships() after the file is written.
    """
    root_src = None
    for path, r in readers:
        try:
            rt = r.trailer["/Root"]
            if root_src is None:
                root_src = rt
            if "/AcroForm" in rt:
                root_src = rt
                break
        except Exception:
            pass

    widgets = _writer_widget_refs(wr)
    acro = DictionaryObject()
    if root_src is not None:
        try:
            src_acro = _resolve_pdf_obj(root_src.get("/AcroForm"))
            if src_acro:
                for k, v in src_acro.items():
                    # /Fields is rebuilt from the kept output-page widgets.
                    if k != "/Fields":
                        try:
                            acro[NameObject(k)] = _clone_for_writer(v, wr)
                        except Exception:
                            pass
        except Exception:
            pass

    # Keep all widget references as a temporary field list only.  Do not rename
    # duplicates.  The pdfrw repair pass replaces this with parent fields for
    # repeated names.
    acro[NameObject("/Fields")] = ArrayObject(widgets)
    acro[NameObject("/NeedAppearances")] = BooleanObject(True)
    try:
        wr._root_object.update({NameObject("/AcroForm"): wr._add_object(acro)})
    except Exception:
        pass

    if root_src is not None:
        for key in ["/Names", "/OpenAction", "/AA", "/PageMode", "/ViewerPreferences"]:
            try:
                if key in root_src:
                    wr._root_object.update({NameObject(key): _clone_for_writer(root_src[key], wr)})
            except Exception:
                pass


def _pdfrw_text(obj):
    """Decode a pdfrw PDF string/name to plain text as safely as possible."""
    if obj is None:
        return None
    try:
        return pdfrw.objects.pdfstring.PdfString.decode(obj)
    except Exception:
        pass
    s = str(obj)
    if len(s) >= 2 and s[0] == '(' and s[-1] == ')':
        s = s[1:-1]
    return s


def _pdfrw_copy_parent_field_template(template, field_name, kids):
    """Create an Acrobat-safe indirect parent field for linked repeated widgets.

    v5.1 change:
    - The parent field is explicitly indirect.  Acrobat is much happier when
      /AcroForm /Fields contains indirect parent field objects and page widgets
      point to those parents via /Parent.
    - Page-level widget keys stay on the widgets, not the parent.
    """
    parent = pdfrw.PdfDict()
    parent.indirect = True
    skip = set(['/Kids', '/Parent', '/P', '/Rect', '/Subtype', '/Type', '/AP', '/MK', '/F', '/BS', '/Border'])
    if template is not None:
        try:
            for k, v in template.items():
                if str(k) not in skip:
                    parent[k] = v
        except Exception:
            pass
    parent.T = pdfrw.objects.pdfstring.PdfString.encode(field_name)
    if not getattr(parent, 'FT', None):
        parent.FT = pdfrw.PdfName.Tx
    parent.Kids = pdfrw.PdfArray(kids)
    for kid in kids:
        kid.Parent = parent
        try:
            if getattr(kid, 'T', None) is not None:
                del kid.T
        except Exception:
            pass
    return parent


def _pdfrw_effective_widget_name(annot):
    """Return the effective field name for a pdfrw widget annotation."""
    parent = getattr(annot, 'Parent', None)
    parent_name = _pdfrw_text(getattr(parent, 'T', None)) if parent is not None else None
    direct_name = _pdfrw_text(getattr(annot, 'T', None))
    return parent_name or direct_name


def _pdfrw_effective_field_type(annot):
    """Return /FT using parent first, then widget."""
    parent = getattr(annot, 'Parent', None)
    try:
        ft = getattr(parent, 'FT', None) if parent is not None else None
        if ft is not None:
            return str(ft)
    except Exception:
        pass
    try:
        ft = getattr(annot, 'FT', None)
        return str(ft) if ft is not None else None
    except Exception:
        return None


def _pdfrw_action_dict_has_content(action_obj):
    try:
        if action_obj is None:
            return False
        # /AA may be an empty dict in some broken pypdf outputs.
        return bool(list(action_obj.keys()))
    except Exception:
        return action_obj is not None


def _pdfrw_copy_if_present(dst, src, attrs, overwrite_empty_action=True):
    """Copy selected pdfrw attributes/dictionary keys from src to dst.

    Used to restore field JavaScript/action dictionaries and common field
    settings from the original source widget/field template.  Page-specific
    keys are intentionally not copied here.
    """
    if dst is None or src is None:
        return
    for attr in attrs:
        try:
            val = getattr(src, attr, None)
            if val is None:
                continue
            cur = getattr(dst, attr, None)
            if cur is None:
                setattr(dst, attr, val)
            elif attr in ('AA', 'A') and overwrite_empty_action and not _pdfrw_action_dict_has_content(cur):
                setattr(dst, attr, val)
        except Exception:
            try:
                key = pdfrw.PdfName(attr)
                val = src.get(key, None)
                if val is not None and dst.get(key, None) is None:
                    dst[key] = val
            except Exception:
                pass


def _pdfrw_copy_widget_template_to_output_widget(out_widget, src_widget):
    """Restore non-page-specific widget/field data from source widget.

    This helps long or custom calculation scripts stored in /AA /C survive the
    pypdf page-copy phase.  We do not copy /P, /Parent, /Rect, /AP, /MK, /BS,
    /Border because those are page/widget placement and appearance objects from
    the output page.
    """
    _pdfrw_copy_if_present(out_widget, src_widget, ['AA', 'A', 'DA', 'Q', 'Ff', 'MaxLen', 'FT', 'V', 'DV', 'TU', 'TM'])


def _source_widget_infos_for_items(items):
    """Return one list per output page describing source widgets in annotation order.

    Each output widget is later matched by output page index + widget ordinal.
    This recovers the original effective field name and any original action
    dictionaries/calculation scripts.
    """
    if pdfrw is None:
        return []
    cache = {}
    out = []
    for it in items:
        if it[0] == "__blank__":
            out.append([])
            continue
        src, page_index = it[0], it[1]
        try:
            if src not in cache:
                cache[src] = pdfrw.PdfReader(src)
            page = cache[src].pages[page_index]
            annots = getattr(page, 'Annots', None)
            infos = []
            if annots:
                for annot in annots:
                    if str(getattr(annot, 'Subtype', None)) != '/Widget':
                        continue
                    parent = getattr(annot, 'Parent', None)
                    name = _pdfrw_effective_widget_name(annot)
                    parent_template = parent if parent is not None else annot
                    infos.append({
                        'name': name,
                        'template': parent_template,
                        'widget_template': annot,
                        'had_parent': parent is not None,
                        'field_type': _pdfrw_effective_field_type(annot),
                    })
            out.append(infos)
        except Exception:
            out.append([])
    return out


def _pdfrw_first_source_pdf_and_acro(items):
    """Return the first source PDF/root AcroForm found in the kept items."""
    if pdfrw is None:
        return None, None
    seen = set()
    for it in items or []:
        try:
            if not it or it[0] == "__blank__":
                continue
            path = it[0]
            if path in seen:
                continue
            seen.add(path)
            pdf = pdfrw.PdfReader(path)
            acro = getattr(pdf.Root, 'AcroForm', None)
            if acro is not None:
                return pdf, acro
        except Exception:
            pass
    return None, None


def _pdfrw_copy_acro_non_fields(dst_acro, src_acro):
    """Copy important AcroForm-level settings except /Fields.

    /CO is not copied directly here because source /CO can reference source
    field objects that are not in the output.  We rebuild /CO against output
    fields later.
    """
    if src_acro is None:
        return
    for attr in ['DA', 'DR', 'Q', 'SigFlags', 'XFA']:
        try:
            v = getattr(src_acro, attr, None)
            if v is not None:
                setattr(dst_acro, attr, v)
        except Exception:
            pass


def _pdfrw_copy_root_js_and_actions(dst_pdf, src_pdf):
    """Copy safe document-level JavaScript/resources from the source root.

    v5.2.1 change:
    - Do NOT copy source /OpenAction or root /AA. They can contain explicit
      destinations/actions that point to source page objects. If page 1 is
      removed, Acrobat may report: "page tree contains an invalid node".
    - Preserve /Names because long document JavaScript functions are usually
      stored there and can be called by field calculation scripts.
    """
    if dst_pdf is None:
        return
    # Remove unsafe output entries first if pypdf copied them from the source.
    for attr in ['OpenAction', 'AA']:
        try:
            if getattr(dst_pdf.Root, attr, None) is not None:
                delattr(dst_pdf.Root, attr)
        except Exception:
            try:
                del dst_pdf.Root[pdfrw.PdfName(attr)]
            except Exception:
                pass
    if src_pdf is None:
        return
    for attr in ['Names', 'PageMode', 'ViewerPreferences']:
        try:
            v = getattr(src_pdf.Root, attr, None)
            if v is not None:
                setattr(dst_pdf.Root, attr, v)
        except Exception:
            pass


def _pdfrw_clean_widget_as_kid(widget):
    """Convert a terminal widget into a kid of a parent field."""
    for attr in ['T', 'TU', 'TM']:
        try:
            if getattr(widget, attr, None) is not None:
                delattr(widget, attr)
        except Exception:
            try:
                del widget[pdfrw.PdfName(attr)]
            except Exception:
                pass


def _pdfrw_delete_attr_or_key(obj, attr):
    """Delete a pdfrw attribute/name key without raising."""
    if obj is None:
        return
    try:
        if getattr(obj, attr, None) is not None:
            delattr(obj, attr)
            return
    except Exception:
        pass
    try:
        del obj[pdfrw.PdfName(attr)]
    except Exception:
        pass


def _pdfrw_terminalize_single_widget_calculated_field(widget, parent_template, field_name, field_type=None):
    """Make a single-widget calculated parent field behave like a terminal widget field.

    Long LOT / Long EXP originally store /AA /C on a non-widget parent with only
    one visible child widget. After rewrite, Acrobat may not recalculate that
    parent reliably. This converts such fields into terminal widget fields by
    moving parent field data and /AA /C onto the visible widget itself.
    """
    if widget is None:
        return None
    _pdfrw_delete_attr_or_key(widget, 'Parent')
    _pdfrw_delete_attr_or_key(widget, 'Kids')
    try:
        widget.T = pdfrw.objects.pdfstring.PdfString.encode(field_name)
    except Exception:
        try:
            widget.T = field_name
        except Exception:
            pass
    _pdfrw_copy_if_present(
        widget, parent_template,
        ['AA', 'A', 'DA', 'Q', 'Ff', 'MaxLen', 'FT', 'V', 'DV', 'TU', 'TM'],
        overwrite_empty_action=True,
    )
    if getattr(widget, 'FT', None) is None and field_type:
        try:
            widget.FT = pdfrw.PdfName(str(field_type).lstrip('/'))
        except Exception:
            pass
    if getattr(widget, 'FT', None) is None:
        try:
            widget.FT = pdfrw.PdfName.Tx
        except Exception:
            pass
    widget.indirect = True
    return widget


def _pdfrw_has_calc_action(field):
    """Return True if a field/widget or its kids have /AA /C."""
    try:
        aa = getattr(field, 'AA', None)
        if aa is not None and getattr(aa, 'C', None) is not None:
            return True
    except Exception:
        pass
    try:
        for kid in getattr(field, 'Kids', []) or []:
            aa = getattr(kid, 'AA', None)
            if aa is not None and getattr(aa, 'C', None) is not None:
                return True
    except Exception:
        pass
    return False


def _pdfrw_source_calculation_order_names(src_acro):
    """Get field names from source /CO calculation order."""
    names = []
    if src_acro is None:
        return names
    try:
        for obj in getattr(src_acro, 'CO', []) or []:
            name = _pdfrw_text(getattr(obj, 'T', None)) or _pdfrw_effective_widget_name(obj)
            if name and name not in names:
                names.append(name)
    except Exception:
        pass
    return names


def _pdfrw_field_tree_templates(src_acro):
    """Collect source field templates by fully effective field name."""
    templates = {}
    if src_acro is None:
        return templates

    def walk(field, prefix=""):
        try:
            t = _pdfrw_text(getattr(field, 'T', None))
            name = (prefix + '.' + t) if (prefix and t) else (t or prefix)
            kids = getattr(field, 'Kids', None)
            if name:
                templates.setdefault(name, field)
            if kids:
                for kid in kids:
                    walk(kid, name)
        except Exception:
            pass

    try:
        for f in getattr(src_acro, 'Fields', []) or []:
            walk(f, "")
    except Exception:
        pass
    return templates


def _pdfrw_js_text_from_action(action):
    """Extract JavaScript text from an action/action dictionary, best effort."""
    out = []
    try:
        if action is None:
            return out
        js = getattr(action, 'JS', None)
        if js is not None:
            out.append(str(js))
        try:
            items = list(action.items())
        except Exception:
            items = []
        for _k, v in items:
            try:
                if v is not js:
                    out.extend(_pdfrw_js_text_from_action(v))
            except Exception:
                pass
    except Exception:
        pass
    return out


def _extract_getfield_names_from_js(js_text):
    """Extract this.getField('name') / getField("name") without regex."""
    names = set()
    if not js_text:
        return names
    s = str(js_text)
    needle = 'getField'
    pos = 0
    while True:
        i = s.find(needle, pos)
        if i < 0:
            break
        j = s.find('(', i + len(needle))
        if j < 0:
            break
        k = j + 1
        while k < len(s) and s[k].isspace():
            k += 1
        if k < len(s) and s[k] in ('"', "'"):
            q = s[k]
            e = s.find(q, k + 1)
            if e > k:
                name = s[k + 1:e]
                if name:
                    names.add(name)
                pos = e + 1
                continue
        pos = j + 1
    return names


def _pdfrw_referenced_field_names_from_template(template):
    """Find getField(...) references in field JavaScript."""
    names = set()
    if template is None:
        return names
    scripts = []
    try:
        scripts.extend(_pdfrw_js_text_from_action(getattr(template, 'AA', None)))
        scripts.extend(_pdfrw_js_text_from_action(getattr(template, 'A', None)))
    except Exception:
        pass
    for script in scripts:
        names.update(_extract_getfield_names_from_js(script))
    return names


def _pdfrw_source_dependency_field_names(src_acro):
    """Names that should survive even if their page widget was removed.

    Includes source /CO calculation fields and fields referenced by JS getField().
    """
    names = set(_pdfrw_source_calculation_order_names(src_acro))
    templates = _pdfrw_field_tree_templates(src_acro)
    for tmpl in list(templates.values()):
        names.update(_pdfrw_referenced_field_names_from_template(tmpl))
        try:
            for kid in getattr(tmpl, 'Kids', []) or []:
                names.update(_pdfrw_referenced_field_names_from_template(kid))
        except Exception:
            pass
    return names


def _pdfrw_make_hidden_dependency_field(name, template):
    """Create a non-page field for a removed-page dependency.

    If the source template was a parent field, parent-level data such as /AA /C
    is kept while page-widget keys and /Kids are removed. The field remains
    addressable by JavaScript/calculation order but is not a page annotation.
    """
    f = pdfrw.PdfDict()
    f.indirect = True
    skip = set(['/Kids', '/Parent', '/P', '/Rect', '/Subtype', '/Type', '/AP', '/MK', '/F', '/BS', '/Border'])
    if template is not None:
        try:
            for k, v in template.items():
                if str(k) not in skip:
                    f[k] = v
        except Exception:
            pass
    f.T = pdfrw.objects.pdfstring.PdfString.encode(name)
    if getattr(f, 'FT', None) is None:
        f.FT = pdfrw.PdfName.Tx
    return f


def _pdfrw_add_hidden_dependency_fields(fields, existing_names, src_acro):
    """Append hidden non-page fields required by remaining calculations."""
    templates = _pdfrw_field_tree_templates(src_acro)
    needed = _pdfrw_source_dependency_field_names(src_acro)
    added = []
    for name in sorted(needed):
        if not name or name in existing_names:
            continue
        tmpl = templates.get(name)
        if tmpl is None:
            continue
        hidden = _pdfrw_make_hidden_dependency_field(name, tmpl)
        fields.append(hidden)
        existing_names.add(name)
        added.append(name)
    return added


def _pdfrw_field_js_scripts(field):
    """Return JavaScript snippets found on a field and its kids."""
    scripts = []
    try:
        scripts.extend(_pdfrw_js_text_from_action(getattr(field, 'AA', None)))
        scripts.extend(_pdfrw_js_text_from_action(getattr(field, 'A', None)))
    except Exception:
        pass
    try:
        for kid in getattr(field, 'Kids', []) or []:
            scripts.extend(_pdfrw_js_text_from_action(getattr(kid, 'AA', None)))
            scripts.extend(_pdfrw_js_text_from_action(getattr(kid, 'A', None)))
    except Exception:
        pass
    return [s for s in scripts if s]


def _pdfrw_field_has_calculation_or_linkage(field):
    """True if a field should be in /AcroForm /CO."""
    try:
        if _pdfrw_has_calc_action(field):
            return True
    except Exception:
        pass
    try:
        for js in _pdfrw_field_js_scripts(field):
            if js:
                return True
    except Exception:
        pass
    return False


def _pdfrw_is_plain_duplicated_field(field):
    """True for linked repeated fields without scripts, e.g. Text1."""
    try:
        kids = getattr(field, 'Kids', []) or []
        if len(kids) > 1 and not _pdfrw_field_has_calculation_or_linkage(field):
            return True
    except Exception:
        pass
    return False


def _pdfrw_field_co_key(field):
    """Stable key for preventing duplicate entries in /CO."""
    try:
        name = _pdfrw_text(getattr(field, 'T', None))
        if name:
            return 'name:' + name
    except Exception:
        pass
    try:
        return 'id:' + str(id(field))
    except Exception:
        return None


def _pdfrw_rebuild_calculation_order(acro, fields, src_acro):
    """Rebuild /CO using output field objects, not source field references.

    v5.8 clean page-scoped rule:
    - Preserve source /CO order when those calculated fields exist in output.
    - Append remaining fields that contain calculation/linkage JavaScript.
    - Do NOT add ordinary non-calculated fields to /CO.
    - Do NOT add plain duplicated linked fields such as Text1 unless they have
      their own script.
    """
    ordered = []
    ordered_keys = set()
    by_name = {}

    def should_include(f):
        try:
            if _pdfrw_is_plain_duplicated_field(f):
                return False
            return _pdfrw_field_has_calculation_or_linkage(f)
        except Exception:
            return False

    def add_field(f):
        if f is None or not should_include(f):
            return
        key = _pdfrw_field_co_key(f)
        if key and key in ordered_keys:
            return
        ordered.append(f)
        if key:
            ordered_keys.add(key)

    for f in fields:
        try:
            name = _pdfrw_text(getattr(f, 'T', None))
            if name:
                by_name[name] = f
        except Exception:
            pass
    for name in _pdfrw_source_calculation_order_names(src_acro):
        add_field(by_name.get(name))
    for f in fields:
        add_field(f)
    try:
        if ordered:
            acro.CO = pdfrw.PdfArray(ordered)
        elif getattr(acro, 'CO', None) is not None:
            # pdfrw does not support `del acro.CO` (AttributeError), and its
            # PdfDict.pop() takes no default argument.  Stale /CO entries used
            # to survive, pointing at widgets on deleted pages and, through
            # their /P, at every source page with its images.
            try:
                acro.pop('/CO')
            except Exception:
                try:
                    del acro['/CO']
                except Exception:
                    pass
    except Exception:
        pass



def _pdfrw_field_has_remaining_widget(field):
    """True if field itself or any descendant Kid is a page widget.

    Important page-editor rule:
    - Long LOT / Long EXP may be parent fields with only one Kid widget.
    - Do not delete those parent fields just because the parent itself is not a
      /Widget.
    - Delete only when there is no /Widget anywhere and no useful /Kids tree.
    """
    if field is None:
        return False
    try:
        if str(getattr(field, 'Subtype', None)) == '/Widget':
            return True
    except Exception:
        pass
    try:
        for kid in getattr(field, 'Kids', []) or []:
            if _pdfrw_field_has_remaining_widget(kid):
                return True
    except Exception:
        pass
    return False


def _pdfrw_filter_fields_with_widgets_only(fields):
    """Remove hidden/non-page dependency fields that have no remaining widget.

    This keeps the page editor page-scoped: deleting a page deletes the widgets
    on that page; if a field has no remaining widget and no Kids containing a
    widget, the field is removed from /AcroForm /Fields and later from /CO.
    """
    out = pdfrw.PdfArray()
    try:
        iterable = list(fields or [])
    except Exception:
        iterable = []
    for f in iterable:
        try:
            if _pdfrw_field_has_remaining_widget(f):
                out.append(f)
        except Exception:
            # Conservative: if inspection fails, keep the object rather than
            # risk deleting a valid page widget.
            out.append(f)
    return out


def _pdfrw_field_name(field):
    try:
        name = _pdfrw_text(getattr(field, 'T', None))
        if name:
            return name
    except Exception:
        pass
    try:
        parent = getattr(field, 'Parent', None)
        return _pdfrw_text(getattr(parent, 'T', None)) if parent is not None else None
    except Exception:
        return None


def _pdfrw_referenced_names_from_field_scripts(field):
    names = set()
    try:
        for js in _pdfrw_field_js_scripts(field):
            names.update(_extract_getfield_names_from_js(js))
    except Exception:
        pass
    return names


def _pdfrw_make_calculate_now_action():
    try:
        js = pdfrw.objects.pdfstring.PdfString.encode('this.calculateNow();')
    except Exception:
        js = '(this.calculateNow();)' 
    return pdfrw.PdfDict(S=pdfrw.PdfName.JavaScript, JS=js)


def _pdfrw_add_recalculate_trigger_to_surviving_sources(fields):
    """Add this.calculateNow() to existing referenced source fields.

    This does not restore deleted fields.  It only helps Acrobat recalculate
    when the user edits a source field that still has at least one remaining
    widget, e.g. Text1 after deleting original page 1.
    """
    try:
        field_list = list(fields or [])
    except Exception:
        return []

    by_name = {}
    referenced = set()
    for f in field_list:
        n = _pdfrw_field_name(f)
        if n:
            by_name[n] = f
        referenced.update(_pdfrw_referenced_names_from_field_scripts(f))

    added = []
    for name in sorted(referenced):
        src = by_name.get(name)
        if src is None:
            continue
        # Never add triggers to vanished fields; this function only operates on
        # fields that survived page-scope filtering and still have widgets.
        if not _pdfrw_field_has_remaining_widget(src):
            continue
        try:
            aa = getattr(src, 'AA', None)
            if aa is None:
                aa = pdfrw.PdfDict()
                src.AA = aa
            # Do not overwrite an existing validate action.  If a source PDF
            # already had /AA /V, leave it untouched.
            if getattr(aa, 'V', None) is None:
                aa.V = _pdfrw_make_calculate_now_action()
                added.append(name)
        except Exception:
            pass
    return added


def _pdfrw_make_direct_fields_indirect(fields):
    """Ensure parent field objects in /Fields are indirect where possible."""
    for f in fields:
        try:
            if getattr(f, 'Subtype', None) != '/Widget':
                f.indirect = True
        except Exception:
            pass


def pdfrw_rebuild_page_scoped_field_relationships(pdf_path, items=None):
    """Rebuild linked repeated fields after page edit/merge.

    v5.6 form-tree-safe strategy:
    - Match output widgets by page + annotation order to original widgets.
    - Repeated groups become one INDIRECT parent field with /Kids.
    - Single-widget calculated parent fields are terminalized: parent /AA /C and
      field-level data are copied onto the visible widget. This makes Long LOT
      and Long EXP behave like Short LOT and Short EXP.
    - Plain single-widget parent fields and repeated fields keep safe parent/Kids
      structure.
    - AcroForm resources and document JavaScript are copied from the source.
    - /CO is rebuilt for calculated/script-linked fields only.
    """
    if pdfrw is None:
        return False
    try:
        pdf = pdfrw.PdfReader(pdf_path)
        output_acro_before = getattr(pdf.Root, 'AcroForm', None)
        src_pdf, src_acro = _pdfrw_first_source_pdf_and_acro(items or [])
        source_infos_by_page = _source_widget_infos_for_items(items or [])

        grouped = {}
        unnamed_widgets = []
        pages = getattr(pdf, 'pages', []) or []

        for out_page_index, page in enumerate(pages):
            source_infos = source_infos_by_page[out_page_index] if out_page_index < len(source_infos_by_page) else []
            annots = getattr(page, 'Annots', None)
            if not annots:
                continue
            widget_ordinal = 0
            for annot in annots:
                if str(getattr(annot, 'Subtype', None)) != '/Widget':
                    continue

                src_info = source_infos[widget_ordinal] if widget_ordinal < len(source_infos) else {}
                widget_ordinal += 1

                src_widget = src_info.get('widget_template')
                if src_widget is not None:
                    _pdfrw_copy_widget_template_to_output_widget(annot, src_widget)

                parent = getattr(annot, 'Parent', None)
                name = src_info.get('name') or _pdfrw_effective_widget_name(annot)
                template = src_info.get('template') or parent or annot
                field_type = src_info.get('field_type') or _pdfrw_effective_field_type(annot)

                if not name:
                    unnamed_widgets.append(annot)
                    continue

                if name not in grouped:
                    grouped[name] = {
                        'kids': [],
                        'template': template,
                        'widget_template': src_widget,
                        'field_type': field_type,
                        'had_parent': bool(src_info.get('had_parent') or (parent is not None)),
                    }
                grouped[name]['kids'].append(annot)
                if src_info.get('had_parent') or (parent is not None):
                    grouped[name]['had_parent'] = True
                if grouped[name].get('template') is None and template is not None:
                    grouped[name]['template'] = template
                if grouped[name].get('widget_template') is None and src_widget is not None:
                    grouped[name]['widget_template'] = src_widget
                if grouped[name].get('field_type') is None and field_type is not None:
                    grouped[name]['field_type'] = field_type

        fields = pdfrw.PdfArray()
        for name, info in grouped.items():
            kids = info.get('kids') or []
            if not kids:
                continue
            template = info.get('template') or kids[0]
            widget_template = info.get('widget_template')

            is_single_widget_calculated_parent = bool(
                len(kids) == 1 and info.get('had_parent') and _pdfrw_has_calc_action(template)
            )
            preserve_parent = bool(info.get('had_parent') or len(kids) > 1)

            if is_single_widget_calculated_parent:
                # Critical v5.6 fix: make Long LOT/Long EXP structurally like
                # Short LOT/Short EXP, because Acrobat recalculates terminal
                # widget fields more reliably after page rewrite.
                widget = _pdfrw_terminalize_single_widget_calculated_field(
                    kids[0], template, name, info.get('field_type')
                )
                _pdfrw_copy_if_present(widget, widget_template, ['AP', 'MK', 'F', 'BS', 'Border'], overwrite_empty_action=False)
                fields.append(widget)
            elif preserve_parent:
                parent = _pdfrw_copy_parent_field_template(template, name, kids)
                parent.indirect = True
                # If the source parent template did not contain actions but the first
                # source widget did, preserve those scripts on the parent field too.
                # This also protects unusual parent fields.
                _pdfrw_copy_if_present(parent, widget_template, ['AA', 'A', 'DA', 'Q', 'Ff', 'MaxLen', 'FT', 'V', 'DV'])
                if getattr(parent, 'FT', None) is None and info.get('field_type'):
                    try:
                        parent.FT = pdfrw.PdfName(str(info['field_type']).lstrip('/'))
                    except Exception:
                        pass
                for kid in kids:
                    _pdfrw_clean_widget_as_kid(kid)
                    kid.Parent = parent
                parent.Kids = pdfrw.PdfArray(kids)
                fields.append(parent)
            else:
                widget = kids[0]
                try:
                    widget.T = pdfrw.objects.pdfstring.PdfString.encode(name)
                except Exception:
                    widget.T = name
                if getattr(widget, 'FT', None) is None and info.get('field_type'):
                    try:
                        widget.FT = pdfrw.PdfName(str(info['field_type']).lstrip('/'))
                    except Exception:
                        pass
                _pdfrw_copy_if_present(widget, widget_template, ['AA', 'A', 'DA', 'Q', 'Ff', 'MaxLen', 'FT', 'V', 'DV'])
                fields.append(widget)

        for w in unnamed_widgets:
            fields.append(w)

        if not getattr(pdf.Root, 'AcroForm', None):
            pdf.Root.AcroForm = pdfrw.PdfDict()
        acro = pdf.Root.AcroForm

        # Prefer original source AcroForm resources.  Fallback to output's
        # existing AcroForm if no source data is available.
        _pdfrw_copy_acro_non_fields(acro, src_acro or output_acro_before)
        _pdfrw_copy_root_js_and_actions(pdf, src_pdf)

        existing_names = set()
        for f in fields:
            try:
                n = _pdfrw_text(getattr(f, 'T', None))
                if n:
                    existing_names.add(n)
            except Exception:
                pass
        # v5.8 page-scoped rule:
        # Do NOT restore fields whose widgets were on deleted pages.
        # A field is kept only when at least one remaining output widget exists
        # either directly or under /Kids.  Existing calculation scripts are kept
        # even if they reference a now-deleted source field.
        fields = _pdfrw_filter_fields_with_widgets_only(fields)
        _pdfrw_add_recalculate_trigger_to_surviving_sources(fields)
        _pdfrw_make_direct_fields_indirect(fields)

        acro.Fields = fields
        acro.NeedAppearances = pdfrw.PdfObject('true')
        _pdfrw_rebuild_calculation_order(acro, fields, src_acro)

        tmp_path = pdf_path + ".__formfix__.pdf"
        try:
            if os.path.exists(tmp_path): os.remove(tmp_path)
        except Exception:
            pass
        pdfrw.PdfWriter().write(tmp_path, pdf)
        if os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 0:
            os.replace(tmp_path, pdf_path)
        else:
            raise RuntimeError("pdfrw produced no output for form repair")
        return True
    except Exception:
        try:
            if 'tmp_path' in dir() and os.path.exists(tmp_path): os.remove(tmp_path)
        except Exception:
            pass
        return False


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








def _pypdf_stream_bytes(obj):
    try:
        return obj.get_data() or b""
    except Exception:
        return b""


def _pypdf_is_stream(obj):
    from pypdf.generic import StreamObject
    return isinstance(obj, StreamObject)


def _pypdf_appearance_names(annot):
    """Mirror of _appearance_drawn_names for one pypdf annotation:
    names drawn by AP/N, AP/R, AP/D streams that carry no /Resources
    of their own."""
    from pypdf.generic import NullObject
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
    from pypdf.generic import NullObject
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
    from pypdf.generic import IndirectObject
    return (obj.idnum, obj.generation) if isinstance(
        obj, IndirectObject) else None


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
            xo_raw = res_obj.raw_get("/XObject") \
                if hasattr(res_obj, "raw_get") else None
            info["xo_raw"] = xo_raw
            k2 = _pypdf_refkey(xo_raw)
            if k2 is not None:
                xobject_count[k2] = xobject_count.get(k2, 0) + 1
        page_info.append(info)
    return resource_count, xobject_count, page_info


def prune_unused_page_objects(writer, page, include_annots=True, counts=None):
    """Drop /XObject entries that nothing on this page actually draws.

    PDFs produced by repeated flattening keep image objects in page /Resources
    long after their content stopped drawing them. Copying such a page carries
    the dead images into the output, where garbage collection cannot drop them
    because the page dictionary still references them.

    Only resource dictionaries are rewritten, in place; page content,
    annotations and appearance streams are never touched. Shared dictionaries
    are left alone. Removed objects become unreachable and are collected on
    save. Returns the number of removed entries.

    pypdf port (Phase 3 licensing swap): the drawn-names analysis is the
    same core logic the original version used; only the object plumbing
    is pypdf. `writer` is the PdfWriter holding the page; `counts` is
    the _pypdf_resource_counts triple for the writer's pages.
    """
    from pypdf.generic import NameObject
    if counts is None:
        counts = _pypdf_resource_counts([page])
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
    """Trim unused image resources on every page (pypdf writer)."""
    pages = list(writer.pages)
    counts = _pypdf_resource_counts(pages)
    removed = 0
    for page in pages:
        removed += prune_unused_page_objects(writer, page, True, counts)
    return removed


PDF_OPTIMIZE_NONE = "None - maximum compatibility"
PDF_OPTIMIZE_SAFE = "Safe compression - recommended"
PDF_OPTIMIZE_CLEAN = "Clean compression - smallest, removes unused images"
PDF_OPTIMIZE_CLEAN_LEGACY = "Clean compression - smallest, test in Acrobat"
PDF_OPTIMIZE_VALUES = [PDF_OPTIMIZE_NONE, PDF_OPTIMIZE_SAFE, PDF_OPTIMIZE_CLEAN]


def optimize_pdf_after_write(pdf_path, mode=PDF_OPTIMIZE_NONE):
    """Optionally rewrite final PDF with pypdf compression."""
    mode = mode or PDF_OPTIMIZE_NONE
    if mode == PDF_OPTIMIZE_NONE:
        return False, "PDF optimization skipped."
    try:
        src_size = os.path.getsize(pdf_path)
    except Exception:
        src_size = 0
    tmp = pdf_path + ".__optimized__.pdf"
    try:
        try:
            if os.path.exists(tmp): os.remove(tmp)
        except Exception:
            pass
        writer = PdfWriter(clone_from=pdf_path)
        # For large files the full orphan/duplicate-removal pass is very
        # slow and can exhaust memory, which looks like a crash.
        # Use a light deflate-only recompress for big outputs and keep
        # the expensive removal only for small/medium files.
        try:
            npages = len(writer.pages)
        except Exception:
            npages = 0
        heavy = src_size <= 50 * 1024 * 1024 and npages <= 500
        if heavy:
            # Remove image resources no page content draws.  This is what
            # the old clean=True pass achieved, but without rewriting page
            # content, which could leave files Adobe Reader renders
            # without images.
            try:
                prune_document_unused_objects(writer)
            except Exception:
                pass
            try:
                # pypdf's writer writes every cloned object unless the
                # orphan-removal step runs; this step (orphan removal +
                # duplicate merging) is the garbage=4 analogue, measured
                # equivalent to the original in bench_optimise.
                writer.compress_identical_objects(
                    remove_duplicates=True, remove_unreferenced=True)
            except Exception:
                pass
        for page in writer.pages:
            try:
                # HAZARD (found by bench_optimise): pypdf's
                # compress_content_streams() re-serialises the parsed
                # content stream and, when /Contents is an ARRAY of
                # streams, can silently drop operations from later
                # streams (a drawn image vanished). Only compress
                # single-stream pages; array-content pages keep their
                # original streams untouched.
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
            return False, "PDF optimization skipped: optimized file was not smaller."
        os.replace(tmp, pdf_path)
        return True, "PDF optimized: %d -> %d bytes." % (src_size, new_size)
    except Exception as e:
        try:
            if os.path.exists(tmp): os.remove(tmp)
        except Exception:
            pass
        return False, "PDF optimization failed: %s" % e


def _sources_have_forms(readers):
    """True only when at least one source PDF actually contains an AcroForm.

    The pdfrw form-repair pass must NOT run on ordinary PDFs: pdfrw rewrites
    the whole file and can truncate/corrupt PDFs whose streams it does not
    fully preserve, which is what made the tool crash / produce dead files.
    """
    for path, r in readers:
        try:
            if "/AcroForm" in r.trailer["/Root"]:
                return True
        except Exception:
            pass
    return False

def _write_items_to_path(items,out,optimize_mode=PDF_OPTIMIZE_NONE):
    # Original write body, unchanged; write_items() below guards it.
    require_nonempty(items,"write the output: the page selection")
    wr=PdfWriter(); cache={}; readers=[]
    for it in items:
        if it[0]=="__blank__": writer_add_blank(wr,it[2],it[3])
        else:
            path,idx=it[0],it[1]
            if path not in cache:
                cache[path]=PdfReader(path)
                readers.append((path,cache[path]))
            rotation = 0
            try:
                if len(it) >= 3:
                    rotation = int(it[2] or 0)
            except Exception:
                rotation = 0
            page_obj = cache[path].pages[idx]
            if rotation:
                # Work on a copy so repeated reads / form repair source pages are not mutated.
                page_obj = copy.deepcopy(page_obj)
                rotate_page_clockwise(page_obj, rotation)
            wr.add_page(page_obj)
    has_forms = _sources_have_forms(readers)
    if has_forms:
        # Form repair can fail on exotic PDFs; never let it block saving the
        # basic (form-less) pypdf output.
        try: _preserve_forms_adobe_repeat_names(wr, readers)
        except Exception: pass
    with open(out,"wb") as f: wr.write(f)
    try:
        out_size = os.path.getsize(out)
    except Exception:
        out_size = 0
    # For very large outputs the pdfrw form-repair pass can exhaust memory and
    # crash. Skip it for big files; the base pypdf output is still valid and the
    # optional optimise step is handled separately with its own size guard.
    big = out_size > 100 * 1024 * 1024 or len(items) > 1500
    if has_forms and not big:
        try: pdfrw_rebuild_page_scoped_field_relationships(out, items)
        except Exception: pass
    try: optimize_pdf_after_write(out, optimize_mode)
    except Exception: pass
def write_items(items,out,optimize_mode=PDF_OPTIMIZE_NONE):
    """[Phase A] Guarded write: reject an empty page selection
    before any file is touched, then write to a temp file in the
    output folder, verify its page count equals len(items), and
    os.replace it over `out` (which may be the input itself, for
    inplace).  On failure the previous output is untouched."""
    items=list(require_nonempty(items,"write the output: the page selection"))
    for it in items:
        if it[0]=="__blank__":
            require_positive(it[2],"Blank page width")
            require_positive(it[3],"Blank page height")
    return write_pdf_atomically(
        out, lambda tmp: _write_items_to_path(items,tmp,optimize_mode),
        expected_pages=len(items))

def safe_out(path,outdir,suffix,overwrite):
    base=os.path.splitext(os.path.basename(path))[0]; suffix=suffix or "_organized"; out=os.path.join(outdir,base+suffix+".pdf")
    if overwrite or not os.path.exists(out): return out
    n=2
    while True:
        c=os.path.join(outdir,"%s%s_%d.pdf"%(base,suffix,n))
        if not os.path.exists(c): return c
        n+=1
def tmp_inplace(path):
    fd,p=tempfile.mkstemp(prefix=".__pdf_page_tmp_",suffix=".pdf",dir=os.path.dirname(os.path.abspath(path)) or os.getcwd()); os.close(fd)
    try: os.remove(p)
    except Exception: pass
    return p

def open_file_default(path):
    try:
        if os.name=="nt": os.startfile(path)
        elif sys.platform=="darwin": subprocess.Popen(["open",path])
        else: subprocess.Popen(["xdg-open",path])
    except Exception: pass

def place_window_on_owner(win, owner, width=None, height=None):
    try:
        owner.update_idletasks(); win.update_idletasks()
        w=int(width or win.winfo_reqwidth() or 640); h=int(height or win.winfo_reqheight() or 480)
        x=owner.winfo_rootx()+max(0,(owner.winfo_width()-w)//2); y=owner.winfo_rooty()+max(0,(owner.winfo_height()-h)//2)
        vx,vy=win.winfo_vrootx(),win.winfo_vrooty(); vw,vh=win.winfo_vrootwidth(),win.winfo_vrootheight()
        x=min(max(x,vx),vx+max(0,vw-w)); y=min(max(y,vy),vy+max(0,vh-h))
        win.geometry("%dx%d%+d%+d"%(w,h,x,y))
    except Exception: pass

# ---------------- Advanced editor ----------------
class VisualEditor(tk.Toplevel):
    """Advanced PDF page editor.
    v3.5 rewrite: Graphic mode is a pure canvas renderer with stable per-page bbox
    data. Selection overlays are drawn over thumbnails and never alter or hide the
    underlying page item. Rendering is PDFium-first and asynchronous.
    """
    def __init__(self, app, title, items, source_paths, single_source=None):
        tk.Toplevel.__init__(self, app)
        self.app = app
        self.items = list(items)
        self.source_paths = source_paths
        self.single_source = single_source
        self.theme = DARK if app.var_dark.get() else LIGHT
        self.selected = set()
        self.page_sizes = {}
        self.graphic_boxes = []  # list of (x1,y1,x2,y2,page_index)
        self.images = {}         # key -> PhotoImage
        self.image_paths = {}    # key -> temp file path
        self.rendering = set()
        self.render_queue = queue.Queue()
        self.left_press_index = None
        self.left_dragging = False
        self.left_moved = False
        self.left_drag_anchor = (0, 0)
        self.left_drag_anchor_xy = None
        self.anchor_index = None
        self.right_start_index = None
        self.right_dragging = False
        self._marquee_start_raw = None
        self._marquee_start_canvas = None
        self._marquee_mode = None
        self._marquee_add = False
        self._marquee_base = set()
        self._marquee_item = None
        self._marquee_overlay = None
        self._marquee_cv = None
        self._marquee_rect = None
        self._suppress_release = False
        self._last_graph_w = 0
        self.graph_ready = False
        self.drop_index = None
        self.drag_feedback_items = []
        self.pages_per_row = tk.IntVar(value=4)
        self.graphic_gap_px = 18  # fixed gap between thumbnails in Graphic mode
        self.undo_stack = []
        self.redo_stack = []
        self.tooltip_win = None
        self.tooltip_after_id = None
        self.tooltip_index = None
        self.list_drop_indicator = None
        self.list_drop_target = None
        self._last_feedback_time = 0.0
        self._resize_after_id = None
        threads = 4
        try:
            threads = max(1, min(8, int(getattr(app, 'var_threads', tk.IntVar(value=4)).get())))
        except Exception:
            pass
        self.executor = ThreadPoolExecutor(max_workers=threads) if ThreadPoolExecutor else None
        _readers = {}
        for it in self.items:
            if it[0] != "__blank__":
                key = (it[0], it[1])
                if key not in self.page_sizes:
                    try:
                        rd = _readers.get(it[0])
                        if rd is None:
                            rd = PdfReader(it[0]); _readers[it[0]] = rd
                        self.page_sizes[key] = page_size(rd.pages[it[1]])
                    except Exception:
                        self.page_sizes[key] = (595.28, 841.89)
        self.title(title)
        # NOTE: a transient (owned) Toplevel cannot be maximized on this Tk
        # build, so we avoid transient() and use grab_set() instead to keep the
        # window modal/above while still allowing maximize.
        self.grab_set()
        place_window_on_owner(self, app, 1180, 820)
        self.configure(bg=self.theme["bg"])
        self.resizable(True, True)
        self.minsize(520, 380)
        self.bind("<Configure>", self._on_resize)
        self.create_widgets()
        self.refresh_list()
        self.after(80, self.poll_render_queue)

    # ---------- UI ----------
    def create_widgets(self):
        root = ttk.Frame(self, padding=8)
        root.pack(fill=tk.BOTH, expand=True)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        self.nb = ttk.Notebook(root)
        self.nb.grid(row=0, column=0, sticky="nsew")
        # Put Save on the same horizontal tab/header row as "List mode" and
        # "Graphic mode": tabs stay at the left edge, empty space expands in
        # the middle, and Save is anchored to the right edge of the same area.
        # Do not put it in column=1, otherwise it becomes a separate right page/panel.
        self.btn_header_max = ttk.Button(root, text="\u26F6", width=3, style="Thin.TButton", command=self.toggle_maximize)
        self.btn_header_max.place(relx=1.0, y=0, x=0, anchor="ne")
        self.btn_header_save = ttk.Button(root, text="Save", width=8, style="ThinAccent.TButton", command=self.save)
        self.btn_header_save.place(relx=1.0, y=0, x=-76, anchor="ne")
        self.list_frame = ttk.Frame(self.nb, padding=8)
        self.graph_frame = ttk.Frame(self.nb, padding=8)
        self.nb.add(self.list_frame, text="List mode")
        self.nb.add(self.graph_frame, text="Graphic mode")
        self.nb.bind("<<NotebookTabChanged>>", self.on_tab_change)

        self.list_frame.columnconfigure(0, weight=1)
        self.list_frame.rowconfigure(0, weight=1)
        self.lb = tk.Listbox(self.list_frame, selectmode=tk.EXTENDED, width=120, height=30,
                             bg=self.theme["entry_bg"], fg=self.theme["entry_fg"],
                             selectbackground=self.theme["accent"], selectforeground=self.theme["accent_text"],
                             highlightbackground=self.theme["border"], highlightcolor=self.theme["accent"])
        self.lb.grid(row=0, column=0, sticky="nsew")
        sv = ttk.Scrollbar(self.list_frame, orient=tk.VERTICAL, command=self.lb.yview)
        sh = ttk.Scrollbar(self.list_frame, orient=tk.HORIZONTAL, command=self.lb.xview)
        sv.grid(row=0, column=1, sticky="ns")
        sh.grid(row=1, column=0, sticky="ew")
        self.lb.configure(yscrollcommand=sv.set, xscrollcommand=sh.set)
        side = ttk.Frame(self.list_frame)
        side.grid(row=0, column=2, sticky="ns", padx=8)
        side_buttons = [("View", self.view_selected), ("Undo", self.undo), ("Redo", self.redo),
                        ("Unselect All", self.unselect_all), ("Remove selected", self.remove_selected)]
        if self.single_source is None:
            side_buttons.append(("Select same PDF", self.select_same_pdf))
        side_buttons += [("Move up", lambda:self.move_selected(-1)), ("Move down", lambda:self.move_selected(1)),
                         ("Add blank before", lambda:self.add_blank(False)), ("Add blank after", lambda:self.add_blank(True)),
                         ("Refresh graphic", self.refresh_graphic)]
        for txt, cmd in side_buttons:
            ttk.Button(side, text=txt, command=cmd, style="TButton").pack(fill=tk.X, pady=(12 if txt in ("Add blank before",) else 2, 2))
        self.list_drop_indicator = tk.Canvas(self.list_frame, height=5, bg=self.theme["entry_bg"], highlightthickness=0, bd=0)
        self.list_drop_indicator.create_line(0, 2, 4000, 2, fill="#ef4444", width=3, dash=(4, 4))
        self.list_drop_indicator.place_forget()
        ttk.Label(self.list_frame, text="Left-click toggles a page in/out of the selection (click several to multi-select) • left-drag moves pages (dotted insertion line shows drop spot) • right-drag draws a marquee: any pages inside the area get selected • Ctrl/Shift + right-drag adds to the selection • right-click deselects • left double-click selects all • right double-click clears all • Esc clears. Keyboard Up/Down moves, Del removes, Ctrl+Z/Y undo. Use the Maximize button or title-bar double-click to enlarge.", style="Muted.TLabel").grid(row=2, column=0, columnspan=3, sticky="w", pady=(6,0))

        self.graph_frame.columnconfigure(0, weight=1)
        self.graph_frame.rowconfigure(0, weight=1)
        self.gcanvas = tk.Canvas(self.graph_frame, bg=self.theme["canvas"], highlightthickness=0, cursor="fleur")
        self.gcanvas.grid(row=0, column=0, sticky="nsew")
        # No visible scrollbars in Graphic mode. Mouse wheel still scrolls the canvas.
        control_bar = ttk.Frame(self.graph_frame)
        control_bar.grid(row=1, column=0, sticky="ew", pady=(6,0))
        ttk.Label(control_bar, text="Pages per row:").pack(side=tk.LEFT, padx=(0,6))
        self.pages_row_spin = tk.Spinbox(control_bar, from_=1, to=12, width=5, textvariable=self.pages_per_row, command=self.set_pages_per_row_from_spin)
        self.pages_row_spin.pack(side=tk.LEFT)
        self.pages_row_spin.bind("<Return>", self.set_pages_per_row_from_spin)
        self.pages_row_spin.bind("<FocusOut>", self.set_pages_per_row_from_spin)
        ttk.Label(control_bar, text="  Fixed gap: %d px" % self.graphic_gap_px, style="Muted.TLabel").pack(side=tk.LEFT, padx=(12,0))
        ttk.Label(self.graph_frame, text="Graphic mode: page size is fitted by pages-per-row. Ctrl+ / Ctrl− or Ctrl+mouse-wheel changes pages per row. Mouse wheel scrolls without scrollbars.", style="Muted.TLabel").grid(row=2, column=0, sticky="w", pady=(6,0))

        for w in (self.lb, self.gcanvas):
            w.bind("<ButtonPress-1>", self.left_press)
            w.bind("<B1-Motion>", self.left_motion)
            w.bind("<ButtonRelease-1>", self.left_release)
            w.bind("<Double-Button-1>", self.double_left)
            w.bind("<ButtonPress-3>", self.right_press)
            w.bind("<B3-Motion>", self.right_motion)
            w.bind("<ButtonRelease-3>", self.right_release)
            w.bind("<Double-Button-3>", self.double_right)
            w.bind("<Up>", lambda e:self.move_selected(-1))
            w.bind("<Down>", lambda e:self.move_selected(1))
            w.bind("<Control-Up>", lambda e:self.extend_selection(-1))
            w.bind("<Control-Down>", lambda e:self.extend_selection(1))
            w.bind("<Delete>", lambda e:self.remove_selected())
            w.bind("<Escape>", lambda e:self.unselect_all())
            w.bind("<Control-z>", lambda e:self.undo())
            w.bind("<Control-y>", lambda e:self.redo())
            w.bind("<Control-Z>", lambda e:self.undo())
            w.bind("<Control-Y>", lambda e:self.redo())
            w.bind("<Control-s>", lambda e:self.save())
            w.bind("<Control-S>", lambda e:self.save())
            w.bind("<Return>", lambda e:self.view_selected())
        self.gcanvas.bind("<MouseWheel>", self.normal_mousewheel)
        self.gcanvas.bind("<Button-4>", self.normal_mousewheel)
        self.gcanvas.bind("<Button-5>", self.normal_mousewheel)
        self.gcanvas.bind("<Motion>", self.graphic_motion)
        self.gcanvas.bind("<Leave>", self.graphic_leave)
        self.gcanvas.bind("<Control-MouseWheel>", self.ctrl_mousewheel)
        self.gcanvas.bind("<Control-Button-4>", self.ctrl_mousewheel)
        self.gcanvas.bind("<Control-Button-5>", self.ctrl_mousewheel)
        self.bind("<Control-plus>", lambda e:self.change_pages_per_row(-1))
        self.bind("<Control-equal>", lambda e:self.change_pages_per_row(-1))
        self.bind("<Control-minus>", lambda e:self.change_pages_per_row(1))
        self.bind("<Control-s>", lambda e:self.save())
        self.bind("<Control-S>", lambda e:self.save())
        self.lb.focus_set()

    def on_tab_change(self, event=None):
        if self.nb.index(self.nb.select()) == 1 and not self.graph_ready:
            self.refresh_graphic()

    def _on_resize(self, event=None):
        # Reflow the graphic grid when the window is resized / maximized so the
        # thumbnails actually fill the new width (otherwise maximizing leaves
        # empty space and feels like the window did not maximize).
        if event is not None and event.widget is not self:
            return
        try:
            w = self.winfo_width()
        except Exception:
            return
        if not self.graph_ready:
            self._last_graph_w = w
            return
        if w == self._last_graph_w:
            return
        self._last_graph_w = w
        if self._resize_after_id is not None:
            try:
                self.after_cancel(self._resize_after_id)
            except Exception:
                pass
        self._resize_after_id = self.after(30, self._do_resize_refresh)

    def _do_resize_refresh(self):
        self._resize_after_id = None
        if self.graph_ready:
            self.clear_render_cache()
            self.refresh_graphic()

    def toggle_maximize(self):
        # The window is intentionally non-transient so it can be maximized;
        # this button gives a discoverable toggle in addition to the title bar.
        try:
            self.wm_state("normal" if self.wm_state() == "zoomed" else "zoomed")
        except Exception:
            pass

    def clear_render_cache(self):
        for p in list(self.image_paths.values()):
            try:
                if p and os.path.exists(p): os.remove(p)
            except Exception:
                pass
        self.images = {}
        self.image_paths = {}
        self.rendering = set()

    def set_pages_per_row_from_spin(self, event=None):
        try: n = int(self.pages_per_row.get())
        except Exception: n = 4
        n = max(1, min(12, n))
        self.pages_per_row.set(n)
        self.clear_render_cache()
        if self.graph_ready:
            self.refresh_graphic()
        return "break"

    def change_pages_per_row(self, delta):
        # delta +1 means more pages per row -> smaller thumbnails.
        n = max(1, min(12, int(self.pages_per_row.get()) + int(delta)))
        self.pages_per_row.set(n)
        self.clear_render_cache()
        if self.graph_ready:
            self.refresh_graphic()
        return "break"

    def normal_mousewheel(self, event):
        # Keep mouse shortcut: wheel scrolls the canvas even though scrollbars are hidden.
        if getattr(event, "state", 0) & 0x0004:
            return self.ctrl_mousewheel(event)
        direction = -1 if (getattr(event, "num", None) == 4 or getattr(event, "delta", 0) > 0) else 1
        self.gcanvas.yview_scroll(direction * 3, "units")
        if self.graph_ready:
            self.after_idle(self.refresh_graphic)
        return "break"

    def ctrl_mousewheel(self, event):
        # Ctrl+wheel follows common zoom behavior: wheel up shows fewer/larger pages,
        # wheel down shows more/smaller pages.
        if getattr(event, "num", None) == 4 or getattr(event, "delta", 0) > 0:
            return self.change_pages_per_row(-1)
        return self.change_pages_per_row(1)

    # ---------- data text ----------
    def plain(self, i, it):
        if it[0] == "__blank__":
            return "BLANK %.2f x %.2f pt" % (it[2], it[3])
        return "%s | page %d" % (os.path.basename(it[0]), it[1] + 1)
    def item_text(self, i, it):
        return ("☑" if i in self.selected else "☐") + " %04d | %s" % (i+1, self.plain(i, it))
    def refresh_list(self, keep_view=True, trace=False):
        # Keep the current list viewport stable, like Windows Explorer.
        # Only trace/scroll when explicitly requested by a move or when selection leaves view.
        try: yview = self.lb.yview()
        except Exception: yview = None
        self.lb.delete(0, tk.END)
        for i, it in enumerate(self.items):
            self.lb.insert(tk.END, self.item_text(i, it))
        self.lb.selection_clear(0, tk.END)
        for i in self.selected:
            if 0 <= i < len(self.items):
                self.lb.selection_set(i)
        if keep_view and yview:
            try: self.lb.yview_moveto(yview[0])
            except Exception: pass
        if trace:
            self.ensure_list_selection_visible()

    def ensure_list_selection_visible(self):
        sel = self.selected_sorted()
        if not sel:
            return
        target = sel[0]
        try:
            first = self.lb.nearest(0)
            last = self.lb.nearest(max(0, self.lb.winfo_height()-1))
            if target < first or target > last:
                self.lb.see(target)
        except Exception:
            try: self.lb.see(target)
            except Exception: pass

    def snapshot(self):
        return (list(self.items), set(self.selected))

    def restore_snapshot(self, snap):
        self.items = list(snap[0])
        self.selected = set(snap[1])
        self.refresh_all(trace=True)

    def push_undo(self):
        self.undo_stack.append(self.snapshot())
        if len(self.undo_stack) > 80:
            self.undo_stack.pop(0)
        self.redo_stack = []

    def undo(self):
        if not self.undo_stack:
            return "break"
        self.redo_stack.append(self.snapshot())
        self.restore_snapshot(self.undo_stack.pop())
        return "break"

    def redo(self):
        if not self.redo_stack:
            return "break"
        self.undo_stack.append(self.snapshot())
        self.restore_snapshot(self.redo_stack.pop())
        return "break"

    def unselect_all(self):
        # Clear the internal selection and redraw both List and Graphic modes so
        # any selection marks/ticks disappear immediately.
        self.selected = set()
        self.left_press_index = None
        self.left_dragging = False
        self.left_moved = False
        self.anchor_index = None
        self.right_start_index = None
        self.right_dragging = False
        self._suppress_release = False
        try: self.lb.selection_clear(0, tk.END)
        except Exception: pass
        self.hide_list_drop_indicator()
        self.clear_drag_feedback()
        self.refresh_all(trace=False)
        return "break"

    # ---------- graphic rendering ----------
    def page_aspect(self, it):
        if it[0] == "__blank__":
            w, h = it[2], it[3]
        else:
            w, h = self.page_sizes.get((it[0], it[1]), (595.28, 841.89))
        return float(w), float(h)

    def compute_layout(self):
        cols = max(1, min(12, int(self.pages_per_row.get())))
        canvas_w = max(420, int(self.gcanvas.winfo_width()))
        margin = max(24, int(canvas_w * 0.025))
        usable_w = max(200, canvas_w - margin * 2)
        gap = int(self.graphic_gap_px)
        cell_w = max(35, int((usable_w - gap * (cols - 1)) / float(cols)))
        boxes = []
        y = margin
        i = 0
        while i < len(self.items):
            row = list(range(i, min(i + cols, len(self.items))))
            row_sizes = []
            row_h = 0
            for idx in row:
                w, h = self.page_aspect(self.items[idx])
                bh = max(45, int(cell_w * h / max(1.0, w)))
                row_sizes.append((cell_w, bh))
                row_h = max(row_h, bh)
            x = margin
            for idx, (bw, bh) in zip(row, row_sizes):
                # Top-align pages in a row. This makes the row clean even with mixed page sizes.
                boxes.append((x, y, x + bw, y + bh, idx))
                x += cell_w + gap
            y += row_h + max(18, int(gap * 1.15))
            i += cols
        totalh = y + margin
        return boxes, canvas_w, totalh

    def graphic_caption(self, i, it):
        if it[0] == "__blank__":
            return "%04d | BLANK" % (i+1) if self.single_source is None else "BLANK"
        if self.single_source is not None:
            return "Page %d" % (it[1] + 1)
        return "%04d" % (i + 1)

    def tooltip_text(self, i):
        if i is None or i < 0 or i >= len(self.items):
            return ""
        return "%04d | %s" % (i+1, self.plain(i, self.items[i]))

    def hide_tooltip(self):
        if self.tooltip_after_id:
            try: self.after_cancel(self.tooltip_after_id)
            except Exception: pass
            self.tooltip_after_id = None
        if self.tooltip_win:
            try: self.tooltip_win.destroy()
            except Exception: pass
            self.tooltip_win = None

    def show_tooltip(self, index, x_root, y_root):
        self.hide_tooltip()
        text = self.tooltip_text(index)
        if not text:
            return
        win = tk.Toplevel(self)
        win.wm_overrideredirect(True)
        win.wm_geometry("+%d+%d" % (x_root+14, y_root+18))
        lbl = tk.Label(win, text=text, bg="#111827", fg="#ffffff", padx=8, pady=4, relief=tk.SOLID, bd=1)
        lbl.pack()
        self.tooltip_win = win

    def graphic_motion(self, event):
        idx = self.index_at(event)
        if idx != self.tooltip_index:
            self.hide_tooltip()
            self.tooltip_index = idx
            if idx is not None:
                self.tooltip_after_id = self.after(3000, lambda i=idx, x=event.x_root, y=event.y_root: self.show_tooltip(i, x, y))
        return None

    def graphic_leave(self, event=None):
        self.tooltip_index = None
        self.hide_tooltip()

    def refresh_graphic(self):
        self.graph_ready = True
        self.gcanvas.delete("all")
        self.graphic_boxes, totalw, totalh = self.compute_layout()
        t = self.theme
        for x1, y1, x2, y2, i in self.graphic_boxes:
            it = self.items[i]
            tag = "page%d" % i
            bw = x2 - x1; bh = y2 - y1
            selected = i in self.selected
            # Always draw the page and image exactly the same; selection overlay is separate.
            self.gcanvas.create_rectangle(x1-14, y1-14, x2+14, y2+48, fill=t["panel_alt"], outline=(t["accent"] if selected else t["border"]), width=(2 if selected else 1), tags=("page", tag))
            self.gcanvas.create_rectangle(x1, y1, x2, y2, fill="white", outline="#777777", tags=("page", tag))
            if it[0] == "__blank__":
                self.gcanvas.create_text((x1+x2)/2, (y1+y2)/2, text="BLANK", fill="#333333", tags=("page", tag))
            else:
                key = (it[0], it[1])
                img = self.images.get(key)
                if img:
                    self.gcanvas.create_image((x1+x2)/2, (y1+y2)/2, image=img, anchor="center", tags=("page", tag))
                else:
                    self.gcanvas.create_text((x1+x2)/2, (y1+y2)/2, text="Rendering...", fill="#333333", tags=("page", tag))
                    if self.is_graphic_box_visible(y1, y2):
                        self.queue_render(key, bw, bh)
            if selected:
                self.draw_red_tick(x1, y1, x2, y2, tag)
            self.gcanvas.create_text((x1+x2)/2, y2+24, text=self.graphic_caption(i, it), fill=t["text"], width=max(80, bw + 20), tags=("page", tag))
        self.gcanvas.configure(scrollregion=(0, 0, totalw, totalh))
    def is_graphic_box_visible(self, y1, y2):
        try:
            top = self.gcanvas.canvasy(0) - 350
            bottom = self.gcanvas.canvasy(self.gcanvas.winfo_height()) + 350
            return y2 >= top and y1 <= bottom
        except Exception:
            return True

    def draw_red_tick(self, x1, y1, x2, y2, tag):
        bw = x2 - x1; bh = y2 - y1
        cx = (x1 + x2) / 2.0; cy = (y1 + y2) / 2.0
        tw = max(44, min(110, int(bw * 0.58)))
        th = max(36, min(95, int(bh * 0.42)))
        p1 = (cx - tw * 0.46, cy + th * 0.02)
        p2 = (cx - tw * 0.12, cy + th * 0.40)
        p3 = (cx + tw * 0.50, cy - th * 0.42)
        self.gcanvas.create_line(p1[0], p1[1], p2[0], p2[1], p3[0], p3[1], fill="#ff0000", width=max(9, int(min(bw,bh)*0.075)), capstyle=tk.ROUND, joinstyle=tk.ROUND, stipple="gray50", tags=("page", tag, "selection_overlay"))
    def queue_render(self, key, bw, bh):
        if key in self.images or key in self.rendering:
            return
        self.rendering.add(key)
        def task():
            return key, render_page_png_for_box(key[0], key[1], bw, bh), bw, bh
        if self.executor:
            self.executor.submit(task).add_done_callback(lambda f:self.render_queue.put(f))
        else:
            self.render_queue.put(task())
    def poll_render_queue(self):
        changed = False
        try:
            while True:
                payload = self.render_queue.get_nowait()
                try:
                    key, path, bw, bh = payload.result() if hasattr(payload, 'result') else payload
                    if path and os.path.exists(path):
                        img = tk.PhotoImage(file=path)
                        # Final safety shrink. PDFium already renders close to size.
                        ss = max(1, int(max(float(img.width()) / max(1, bw-4), float(img.height()) / max(1, bh-4))))
                        if ss > 1:
                            img = img.subsample(ss, ss)
                        self.images[key] = img
                        old = self.image_paths.get(key)
                        if old and old != path:
                            try: os.remove(old)
                            except Exception: pass
                        self.image_paths[key] = path
                        changed = True
                    self.rendering.discard(key)
                except Exception:
                    pass
        except queue.Empty:
            pass
        if changed and self.graph_ready:
            self.refresh_graphic()
        self.after(100, self.poll_render_queue)

    # ---------- hit testing and selection ----------
    def refresh_all(self, trace=False):
        self.refresh_list(keep_view=True, trace=trace)
        if self.graph_ready:
            self.refresh_graphic()
    def index_at(self, event):
        if event.widget is self.lb:
            try:
                if event.y < 0 or event.y > self.lb.winfo_height(): return None
                idx = self.lb.nearest(event.y)
                return idx if 0 <= idx < len(self.items) else None
            except Exception:
                return None
        x = self.gcanvas.canvasx(event.x); y = self.gcanvas.canvasy(event.y)
        for x1,y1,x2,y2,i in self.graphic_boxes:
            if x1-14 <= x <= x2+14 and y1-14 <= y <= y2+48:
                return i
        return None

    def drop_index_at(self, event):
        """Insertion index based on dotted lines between pages.
        0 = before first page; len(items) = after last page.
        """
        if not self.items:
            return 0
        if event.widget is self.lb:
            h = self.lb.winfo_height()
            if event.y < 0:
                try: return max(0, self.lb.nearest(0))
                except Exception: return 0
            if event.y > h:
                try: return min(len(self.items), self.lb.nearest(h-1) + 1)
                except Exception: return len(self.items)
            try:
                idx = self.lb.nearest(event.y)
                bbox = self.lb.bbox(idx)
                if bbox:
                    return idx if event.y < bbox[1] + bbox[3]/2.0 else idx + 1
                return idx
            except Exception:
                return len(self.items)
        x = self.gcanvas.canvasx(event.x); y = self.gcanvas.canvasy(event.y)
        if not self.graphic_boxes:
            return len(self.items)
        best_i = None; best_d = 1e18; best_after = False
        for x1,y1,x2,y2,i in self.graphic_boxes:
            cx = (x1+x2)/2.0; cy = (y1+y2)/2.0
            d = abs(y-cy)*1.5 + abs(x-cx)
            if d < best_d:
                best_d = d; best_i = i; best_after = (x > cx or y > y2+20)
        if best_i is None:
            return len(self.items)
        return max(0, min(len(self.items), best_i + (1 if best_after else 0)))

    # ---------- mouse / keyboard ----------
    # Control scheme (direct, conventional):
    #   Left click        -> select one (plain) ; Ctrl/Shift click multi-selects
    #   Left drag         -> grab and MOVE the current selection (live insertion line)
    #   Right click       -> deselect (item) ; right click on empty space clears all
    #   Left double click -> select all
    #   Right double click-> clear all selection
    # Keyboard/buttons remain available for accessibility (Up/Down, Del, Ctrl+Z/Y).
    def left_press(self, event):
        idx = self.index_at(event)
        self.left_press_index = idx
        self.left_dragging = False
        self.left_moved = False
        self.left_drag_anchor = (event.x_root, event.y_root)
        self._mod_ctrl = bool(event.state & 0x0004)
        self._mod_shift = bool(event.state & 0x0001)
        if idx is None:
            # Clicked empty space: clear selection on release (plain click).
            pass
        else:
            if self._mod_ctrl:
                if idx in self.selected: self.selected.discard(idx)
                else: self.selected.add(idx)
                self.anchor_index = idx
                self.refresh_all()
            elif self._mod_shift and self.anchor_index is not None:
                a, b = min(self.anchor_index, idx), max(self.anchor_index, idx)
                self.selected = set(range(a, b + 1))
                self.refresh_all()
            else:
                # Plain press: selection finalized on release (single) unless a drag starts.
                self.anchor_index = idx
        event.widget.focus_set()
        return "break"

    def list_auto_scroll_if_needed(self, event):
        if event.widget is self.lb:
            h = self.lb.winfo_height()
            center = h / 2.0
            max_speed = 6
            dead_zone = 40
            max_speed_at = 0.85
            dist_from_center = abs(event.y - center)
            half = center
            if dist_from_center <= dead_zone:
                return
            t = (dist_from_center - dead_zone) / max(1, half - dead_zone)
            t = min(1.0, t)
            if t >= max_speed_at:
                speed = max_speed
            else:
                ease_t = t / max_speed_at
                speed = max(1, int(max_speed * (ease_t ** 3)))
            if event.y < center:
                self.lb.yview_scroll(-speed, "units")
            else:
                self.lb.yview_scroll(speed, "units")

    def graphic_auto_scroll_if_needed(self, event):
        """Auto-scroll using horizontal bars near the edges as reference zones.

        Two invisible horizontal bars sit near the top and bottom of the canvas.
        The area between the bars is a scroll-free safe zone.  Scrolling only
        starts once the cursor crosses past a bar, and speed scales gently with
        how far beyond it the cursor travels.

        Max speed adapts to pages-per-row: fewer rows = more rows per page =
        faster scrolling allowed; many rows = slower scrolling.
        """
        if event.widget is not self.gcanvas:
            return
        h = self.gcanvas.winfo_height()
        if h < 1:
            return
        bar_offset = max(60, int(h * 0.08))
        top_bar = bar_offset
        bottom_bar = h - bar_offset
        ppr = max(1, int(self.pages_per_row.get()))
        max_speed = max(1.5, 6.0 / ppr)
        ramp_px = 120
        if event.y <= top_bar:
            past = top_bar - event.y
            t = min(1.0, past / max(1, ramp_px))
            speed = 0.9 + (max_speed - 0.9) * t * t
            self.gcanvas.yview_scroll(-max(1, int(speed)), "units")
        elif event.y >= bottom_bar:
            past = event.y - bottom_bar
            t = min(1.0, past / max(1, ramp_px))
            speed = 0.9 + (max_speed - 0.9) * t * t
            self.gcanvas.yview_scroll(max(1, int(speed)), "units")
        else:
            return
        if self.graph_ready:
            self.after_idle(self.refresh_graphic)

    def left_motion(self, event):
        if self.left_press_index is None:
            return "break"
        if not self.left_dragging:
            dx = event.x_root - self.left_drag_anchor[0]
            dy = event.y_root - self.left_drag_anchor[1]
            if dx * dx + dy * dy < 100:  # ~10px threshold before a move begins
                return "break"
            # Begin a move: ensure the grabbed page is part of the selection.
            self.left_dragging = True
            self.left_moved = True
            if self.left_press_index not in self.selected and not (self._mod_ctrl or self._mod_shift):
                self.selected = set([self.left_press_index])
                self.anchor_index = self.left_press_index
                self.refresh_all()
        self.list_auto_scroll_if_needed(event)
        self.graphic_auto_scroll_if_needed(event)
        now = time.monotonic()
        new_drop = self.drop_index_at(event)
        if new_drop != self.drop_index or (now - self._last_feedback_time) > 0.05:
            self.drop_index = new_drop
            self.draw_drag_feedback(event, self.drop_index)
            self._last_feedback_time = now
        return "break"

    def left_release(self, event):
        if self.left_dragging:
            self.move_to(self.drop_index_at(event))
            self.clear_drag_feedback()
            self.hide_list_drop_indicator()
        elif getattr(self, "_suppress_release", False):
            # Second release of a left double-click; the double handler already
            # selected everything, so do not fall back to single-select.
            self._suppress_release = False
        else:
            idx = self.left_press_index
            if idx is not None and not (getattr(self, "_mod_ctrl", False) or getattr(self, "_mod_shift", False)):
                # Plain left click toggles membership so several pages can be
                # selected by clicking them one by one (right-click / Esc clears).
                if idx in self.selected:
                    self.selected.discard(idx)
                else:
                    self.selected.add(idx)
                self.anchor_index = idx
                self.refresh_all()
        self.left_press_index = None
        self.left_dragging = False
        self.left_moved = False
        return "break"

    def double_left(self, event):
        self.selected = set(range(len(self.items)))
        self._suppress_release = True
        self.refresh_all()
        return "break"

    def right_press(self, event):
        # Right-button press starts a potential marquee (rubber-band) selection.
        # If the button is released without dragging, it acts as a click deselect.
        idx = self.index_at(event)
        self.right_start_index = idx
        self.right_dragging = False
        self._marquee_start_raw = (event.x, event.y)
        self._marquee_add = bool(event.state & (0x0001 | 0x0004))
        self._marquee_base = set(self.selected) if self._marquee_add else set()
        self._marquee_mode = "graphic" if event.widget is self.gcanvas else "list"
        self._marquee_item = None
        self._marquee_rect = None
        if self._marquee_mode == "graphic":
            self._marquee_start_canvas = (self.gcanvas.canvasx(event.x), self.gcanvas.canvasy(event.y))
            try: self.gcanvas.configure(cursor="cross")
            except Exception: pass
        else:
            self._marquee_start_canvas = (event.x, event.y)
            self._start_list_marquee()
        event.widget.focus_set()
        return "break"
    def hide_list_drop_indicator(self):
        self.list_drop_target = None
        try:
            if self.list_drop_indicator:
                self.list_drop_indicator.place_forget()
        except Exception:
            pass

    def draw_list_drop_indicator(self, drop):
        if self.list_drop_indicator is None:
            return
        drop = max(0, min(len(self.items), int(drop)))
        self.list_drop_target = drop
        y = None
        try:
            if drop < len(self.items):
                bbox = self.lb.bbox(drop)
                if bbox: y = bbox[1] - 2
            if y is None and drop > 0:
                bbox = self.lb.bbox(drop-1)
                if bbox: y = bbox[1] + bbox[3] - 2
            if y is None:
                y = 1 if drop == 0 else max(1, self.lb.winfo_height() - 4)
            y = max(0, min(self.lb.winfo_height()-4, int(y)))
            self.list_drop_indicator.place(in_=self.lb, x=0, y=y, relwidth=1.0, height=5)
            self.list_drop_indicator.lift()
        except Exception:
            pass

    def clear_drag_feedback(self):
        for item in self.drag_feedback_items:
            try: self.gcanvas.delete(item)
            except Exception: pass
        self.drag_feedback_items = []
        try: self.lb.configure(cursor="")
        except Exception: pass

    def draw_drag_feedback(self, event, drop):
        self.clear_drag_feedback()
        if event.widget is self.lb:
            self.draw_list_drop_indicator(drop if drop is not None else 0)
            try: self.lb.configure(cursor="exchange")
            except Exception: pass
            return
        self.hide_list_drop_indicator()
        if drop is None:
            return
        x = self.gcanvas.canvasx(event.x)
        y = self.gcanvas.canvasy(event.y)
        if self.graphic_boxes:
            if drop >= len(self.items):
                x1,y1,x2,y2,i = self.graphic_boxes[-1]
                line_x = x2 + 14
                icon_x = line_x + 8
            else:
                match = [b for b in self.graphic_boxes if b[4] == drop]
                x1,y1,x2,y2,i = match[0] if match else self.graphic_boxes[max(0, min(drop, len(self.graphic_boxes)-1))]
                line_x = x1 - 14
                icon_x = line_x - 66
            icon = self.gcanvas.create_rectangle(icon_x, y+10, icon_x+44, y+64, fill="#ffffff", outline="#ef4444", width=2, tags=("drag_feedback",))
            fold = self.gcanvas.create_polygon(icon_x+31, y+10, icon_x+44, y+23, icon_x+31, y+23, fill="#fee2e2", outline="#ef4444", tags=("drag_feedback",))
            txt = self.gcanvas.create_text(icon_x+22, y+42, text="PDF", fill="#b91c1c", font=(self.app.font(), 9, "bold"), tags=("drag_feedback",))
            self.drag_feedback_items.extend([icon, fold, txt])
            line = self.gcanvas.create_line(line_x, y1-24, line_x, y2+58, fill="#ef4444", width=4, dash=(6,6), tags=("drag_feedback",))
            self.drag_feedback_items.append(line)
        else:
            icon = self.gcanvas.create_rectangle(x+14, y+10, x+58, y+64, fill="#ffffff", outline="#ef4444", width=2, tags=("drag_feedback",))
            fold = self.gcanvas.create_polygon(x+45, y+10, x+58, y+23, x+45, y+23, fill="#fee2e2", outline="#ef4444", tags=("drag_feedback",))
            txt = self.gcanvas.create_text(x+36, y+42, text="PDF", fill="#b91c1c", font=(self.app.font(), 9, "bold"), tags=("drag_feedback",))
            self.drag_feedback_items.extend([icon, fold, txt])

    def right_motion(self, event):
        if self._marquee_start_raw is None:
            return "break"
        sx, sy = self._marquee_start_raw
        moved = (event.x - sx) ** 2 + (event.y - sy) ** 2
        if not self.right_dragging and moved < 36:  # 6px threshold
            return "break"
        self.right_dragging = True
        if self._marquee_mode == "graphic":
            x1, y1 = self._marquee_start_canvas
            x2, y2 = self.gcanvas.canvasx(event.x), self.gcanvas.canvasy(event.y)
            cv = self.gcanvas
        else:
            x1, y1 = self._marquee_start_canvas
            x2, y2 = event.x, event.y
            cv = self._marquee_cv
        x1, x2 = min(x1, x2), max(x1, x2)
        y1, y2 = min(y1, y2), max(y1, y2)
        self._marquee_rect = (x1, y1, x2, y2)
        if cv is not None:
            if self._marquee_item is None:
                self._marquee_item = cv.create_rectangle(
                    x1, y1, x2, y2, outline=self.theme["accent"], width=2, dash=(4, 3))
            else:
                cv.coords(self._marquee_item, x1, y1, x2, y2)
        sel = self._marquee_selection(self._marquee_rect)
        if sel != self.selected:
            self.selected = sel
            self.refresh_list()
        return "break"
    def right_release(self, event):
        if self.right_dragging and self._marquee_rect is not None:
            self.selected = self._marquee_selection(self._marquee_rect)
            self.refresh_all()
        else:
            # Treated as a right-click (no drag): deselect gesture.
            idx = self.right_start_index
            if idx is None:
                if self.selected:
                    self.selected = set()
                    self.refresh_all()
            else:
                if idx in self.selected:
                    self.selected.discard(idx)
                    self.refresh_all()
        self._end_marquee()
        self.right_start_index = None
        self.right_dragging = False
        self._marquee_start_raw = None
        self._marquee_rect = None
        return "break"
    def double_right(self, event):
        self.unselect_all()
        return "break"
    # ---------- marquee (rubber-band) selection ----------
    def _start_list_marquee(self):
        # A transparent overlay toplevel is the only reliable way to draw a
        # rectangle over a Listbox on Tk. It is created on right-press and
        # destroyed on release.
        try:
            x = self.lb.winfo_rootx(); y = self.lb.winfo_rooty()
            w = self.lb.winfo_width(); h = self.lb.winfo_height()
            tl = tk.Toplevel(self)
            tl.overrideredirect(True)
            try:
                tl.attributes("-transparentcolor", "magenta")
            except Exception:
                pass
            tl.geometry("%dx%d+%d+%d" % (max(1, w), max(1, h), x, y))
            tl.lift()
            cv = tk.Canvas(tl, bg="magenta", highlightthickness=0, cursor="cross")
            cv.pack(fill=tk.BOTH, expand=True)
            cv.bind("<B3-Motion>", self.right_motion)
            cv.bind("<ButtonRelease-3>", self.right_release)
            self._marquee_overlay = tl
            self._marquee_cv = cv
        except Exception:
            self._marquee_overlay = None
            self._marquee_cv = None
    def _end_marquee(self):
        if self._marquee_item is not None:
            try: self.gcanvas.delete(self._marquee_item)
            except Exception: pass
            self._marquee_item = None
        if self._marquee_overlay is not None:
            try: self._marquee_overlay.destroy()
            except Exception: pass
            self._marquee_overlay = None
            self._marquee_cv = None
        try: self.gcanvas.configure(cursor="fleur")
        except Exception: pass
    def _marquee_selection(self, rect):
        x1, y1, x2, y2 = rect
        hit = set()
        if self._marquee_mode == "graphic":
            for (bx1, by1, bx2, by2, i) in self.graphic_boxes:
                if not (bx1 > x2 or bx2 < x1 or by1 > y2 or by2 < y1):
                    hit.add(i)
        else:
            try:
                top = self.lb.nearest(0)
                bottom = self.lb.nearest(self.lb.winfo_height())
            except Exception:
                top = 0; bottom = self.lb.size() - 1
            for i in range(max(0, top - 1), min(len(self.items), bottom + 2)):
                b = self.lb.bbox(i)
                if not b:
                    continue
                bx, by, bw, bh = b
                if not (bx > x2 or bx + bw < x1 or by > y2 or by + bh < y1):
                    hit.add(i)
        if self._marquee_add:
            return self._marquee_base | hit
        return hit
    def selected_sorted(self): return sorted(i for i in self.selected if 0 <= i < len(self.items))
    def extend_selection(self, delta):
        if not self.items: return "break"
        if not self.selected: self.selected = set([0])
        base = max(self.selected) if delta > 0 else min(self.selected)
        self.selected.add(max(0, min(len(self.items)-1, base+delta)))
        self.refresh_all()
        return "break"
    def move_selected(self, delta):
        # Keyboard/button Move Up/Down behaves like Microsoft/Explorer list reorder:
        # every selected page moves by one row if possible, while non-contiguous
        # selections keep their spacing. Example: 0005 + 0010 -> 0004 + 0009.
        sel = self.selected_sorted()
        if not sel:
            return "break"
        selected = set(sel)
        new_sel = set(sel)
        moved = False
        self.push_undo()
        if delta < 0:
            for i in sel:
                if i <= 0:
                    continue
                if (i - 1) in selected:
                    continue
                self.items[i-1], self.items[i] = self.items[i], self.items[i-1]
                new_sel.remove(i); new_sel.add(i-1)
                selected.remove(i); selected.add(i-1)
                moved = True
        elif delta > 0:
            for i in reversed(sel):
                if i >= len(self.items) - 1:
                    continue
                if (i + 1) in selected:
                    continue
                self.items[i+1], self.items[i] = self.items[i], self.items[i+1]
                new_sel.remove(i); new_sel.add(i+1)
                selected.remove(i); selected.add(i+1)
                moved = True
        if not moved:
            try: self.undo_stack.pop()
            except Exception: pass
            return "break"
        self.selected = new_sel
        self.refresh_all(trace=True)
        return "break"

    def move_to(self, drop):
        if drop is None: return
        sel = self.selected_sorted()
        if not sel: return
        self.push_undo()
        s = set(sel)
        moving = [self.items[i] for i in sel]
        remain = [it for i,it in enumerate(self.items) if i not in s]
        before = sum(1 for i in sel if i < drop)
        pos = max(0, min(len(remain), drop - before))
        self.items = remain[:pos] + moving + remain[pos:]
        self.selected = set(range(pos, pos+len(moving)))
        self.refresh_all(trace=True)
    def remove_selected(self):
        s = set(self.selected_sorted())
        if not s: return "break"
        if len(s) >= len(self.items):
            # [Phase A] Removing all pages would save a 0-page PDF
            # (inplace: irreversible data loss).  Refuse, keep items.
            messagebox.showerror("Cannot remove all pages",
                "Removing the selected page(s) would leave an empty PDF with no pages. "
                "Keep at least one page, or close the editor without saving.", parent=self)
            return "break"
        self.push_undo()
        self.items = [it for i,it in enumerate(self.items) if i not in s]
        self.selected = set()
        self.refresh_all(trace=True)
        return "break"
    def add_blank(self, after=True):
        try:
            w,h = self.app.choose_blank_size(self.source_paths)
            require_positive(w,"Blank page width")
            require_positive(h,"Blank page height")
        except Exception as e:
            messagebox.showerror("Cannot add blank page", str(e), parent=self)
            return
        sel = self.selected_sorted(); pos = len(self.items)
        if sel: pos = max(sel)+1 if after else min(sel)
        self.push_undo()
        self.items.insert(pos, ("__blank__", None, w, h))
        self.selected = set([pos])
        self.refresh_all(trace=True)
    def select_same_pdf(self):
        sel = self.selected_sorted()
        if not sel:
            return "break"
        current = self.items[sel[0]]
        if current[0] == "__blank__":
            return "break"
        path = current[0]
        self.selected = set(i for i, it in enumerate(self.items) if it[0] == path)
        self.refresh_all(trace=True)
        return "break"

    def view_selected(self):
        sel = self.selected_sorted()
        if not sel: return
        it = self.items[sel[0]]
        if it[0] == "__blank__":
            messagebox.showinfo("Blank page", "This is a blank page %.2f x %.2f pt." % (it[2], it[3])); return
        self.open_page_view(it[0], it[1])
    def open_page_view(self, pdf, page_index):
        win = tk.Toplevel(self); win.title("View: %s page %d" % (os.path.basename(pdf), page_index+1)); win.transient(self); place_window_on_owner(win, self, 900, 900); win.configure(bg=self.theme["bg"])
        c = tk.Canvas(win, bg=self.theme["canvas"], highlightthickness=0); c.pack(fill=tk.BOTH, expand=True)
        # Use PDFium first for preview too.
        img = None; path = render_page_png_pdfium(pdf, page_index, zoom=1.2)
        if path:
            try: img = tk.PhotoImage(file=path)
            except Exception: img = None
        if not img:
            img, path = render_page_photo(pdf, page_index, dpi=110, color=True)
        if img:
            win._img = img; win._tmp = path
            c.create_image(10,10,image=img,anchor="nw"); c.configure(scrollregion=(0,0,img.width()+20,img.height()+20))
        else:
            c.create_text(30,30,text="Preview render failed. Opening PDF externally...",anchor="nw",fill=self.theme["text"]); open_file_default(pdf)
    def save(self):
        # [Phase A] Reject before any write/confirm: no pages left,
        # output colliding with a source, bad suffix/name.  The
        # editor stays open on rejection so the work is not lost.
        try:
            require_nonempty(self.items,
                "save: every page has been removed, so the output")
            inplace = bool(self.single_source and self.app.var_inplace.get()
                           and self.app.var_mode.get() != "merge")
            if self.single_source:
                out = self.single_source if inplace else self.app.output_for_file(self.single_source)
                if not inplace:
                    self.app._check_name_component(self.app.var_suffix.get(), "Filename suffix")
                    require_nonblank_text(self.app.var_outdir.get(), "Output folder")
                    reject_output_collisions(
                        [self.app._nominal_output_for_file(self.single_source)],
                        list(self.source_paths) + list(self.app.files))
            else:
                self.app._check_name_component(self.app.var_merge_name.get(), "Merged file name")
                require_nonblank_text(self.app.var_outdir.get(), "Output folder")
                reject_output_collisions([self.app._merge_output_nominal()],
                                         list(self.source_paths) + list(self.app.files))
                out = self.app.merge_output_path()
        except Exception as e:
            messagebox.showerror("Cannot save", str(e), parent=self)
            return
        if not inplace:
            try:
                os.makedirs(self.app.var_outdir.get(), exist_ok=True)
            except Exception as e:
                messagebox.showerror("Output folder error", str(e), parent=self)
                return
        elif not messagebox.askyesno("Confirm inplace replacement",
                "Inplace mode replaces the original PDF after success. Keep backups. Continue?",
                parent=self):
            return
        try:
            write_items(self.items, out, self.app.pdf_optimize_mode())
            self.app.log("OK visual edit -> %s" % out)
            messagebox.showinfo("Saved", "Saved:\n%s" % out, parent=self)
            self.destroy()
        except Exception as e:
            messagebox.showerror("Save failed", str(e), parent=self)
    def destroy(self):
        self.hide_tooltip()
        try:
            if self.executor: self.executor.shutdown(wait=False)
        except Exception: pass
        for p in list(self.image_paths.values()):
            try:
                if p and os.path.exists(p): os.remove(p)
            except Exception: pass
        tk.Toplevel.destroy(self)

# ---------------- Main app ----------------
class App(tk.Tk):
    def __init__(self):
        tk.Tk.__init__(self); self.title("%s %s"%(APP_NAME,APP_VERSION)); self.geometry("1160x820"); self.minsize(680,460)
        self.files=[]; self.worker=None; self.stop=False; self.q=queue.Queue(); self.settings=self.load_settings(); self.tk_widgets=[]
        self.var_dark=tk.BooleanVar(value=self.settings.get("dark_mode",True))
        self.var_recursive=tk.BooleanVar(value=self.settings.get("recursive",True)); self.var_mode=tk.StringVar(value=self.settings.get("mode","same")); self.var_action=tk.StringVar(value=self.settings.get("action","Keep pages")); self.var_range=tk.StringVar(value=self.settings.get("range","all")); self.var_remove_blank=tk.BooleanVar(value=self.settings.get("remove_blank",False)); self.var_reverse=tk.BooleanVar(value=self.settings.get("reverse",False)); self.var_outdir=tk.StringVar(value=self.settings.get("output_dir",os.path.expanduser("~"))); self.var_suffix=tk.StringVar(value=self.settings.get("suffix","_organized")); self.var_overwrite=tk.BooleanVar(value=self.settings.get("overwrite",False)); self.var_inplace=tk.BooleanVar(value=self.settings.get("inplace",False)); self.var_merge_name=tk.StringVar(value=self.settings.get("merge_name","merged_organized.pdf")); self.var_threads=tk.IntVar(value=int(self.settings.get("threads",4)))
        self.var_pdf_optimize=tk.StringVar(value=self.settings.get("pdf_optimize", PDF_OPTIMIZE_SAFE))
        if self.var_pdf_optimize.get() == PDF_OPTIMIZE_CLEAN_LEGACY:
            self.var_pdf_optimize.set(PDF_OPTIMIZE_CLEAN)
        if self.var_pdf_optimize.get() not in PDF_OPTIMIZE_VALUES:
            self.var_pdf_optimize.set(PDF_OPTIMIZE_SAFE)
        if self.var_mode.get()=="each": self.var_mode.set("same")
        self.style=ttk.Style(self)
        self.bind_class("TCombobox", "<Button-1>", self._on_combobox_open, add="+")
        self.build(); self.theme(); self.update_mode(); self.after(100,self.poll); self.after(400,self.activate_drag_drop); self.protocol("WM_DELETE_WINDOW",self.on_close)
    def load_settings(self):
        try: return json.load(open(SETTINGS_FILE,"r"))
        except Exception: return {}
    def save_settings(self):
        d={"dark_mode":self.var_dark.get(),"recursive":self.var_recursive.get(),"mode":self.var_mode.get(),"action":self.var_action.get(),"range":self.var_range.get(),"remove_blank":self.var_remove_blank.get(),"reverse":self.var_reverse.get(),"output_dir":self.var_outdir.get(),"suffix":self.var_suffix.get(),"overwrite":self.var_overwrite.get(),"inplace":self.var_inplace.get(),"merge_name":self.var_merge_name.get(),"threads":self.var_threads.get(),"pdf_optimize":self.var_pdf_optimize.get()}
        try: json.dump(d,open(SETTINGS_FILE,"w"),indent=2)
        except Exception: pass
    def font(self):
        try: return "Segoe UI" if "Segoe UI" in set(tkfont.families(self)) else "TkDefaultFont"
        except Exception: return "TkDefaultFont"
    def theme(self):
        t=DARK if self.var_dark.get() else LIGHT; self.configure(bg=t["bg"])
        try: self.style.theme_use("clam")
        except Exception: pass
        
        try: self.option_clear()
        except Exception: pass
        self.option_add("*Font",(self.font(),10)); self.option_add("*TCombobox*Listbox.background",t["entry_bg"]); self.option_add("*TCombobox*Listbox.foreground",t["entry_fg"]); self.option_add("*TCombobox*Listbox.selectBackground",t["accent"]); self.option_add("*TCombobox*Listbox.selectForeground",t["accent_text"])
        self.style.configure(".",background=t["bg"],foreground=t["text"]); self.style.configure("TFrame",background=t["bg"]); self.style.configure("Panel.TFrame",background=t["panel"]); self.style.configure("TLabelframe",background=t["panel"],foreground=t["text"],bordercolor=t["border"]); self.style.configure("TLabelframe.Label",background=t["panel"],foreground=t["accent"],font=(self.font(),10,"bold")); self.style.configure("TLabel",background=t["panel"],foreground=t["text"]); self.style.configure("Muted.TLabel",background=t["panel"],foreground=t["muted"]); self.style.map("TLabel",background=[("disabled",t["disabled_bg"])],foreground=[("disabled",t["disabled_fg"])]); self.style.map("Muted.TLabel",background=[("disabled",t["disabled_bg"])],foreground=[("disabled",t["disabled_fg"])]); self.style.map("TLabelframe.Label",background=[("disabled",t["disabled_bg"])],foreground=[("disabled",t["disabled_fg"])])
        self.style.configure("TButton",background=t["button_bg"],foreground=t["button_fg"],padding=(8,4)); self.style.configure("Accent.TButton",background=t["accent"],foreground=t["accent_text"],padding=(10,5)); self.style.configure("ThinAccent.TButton",background=t["accent"],foreground=t["accent_text"],padding=(6,3)); self.style.map("TButton",background=[("pressed",t["panel_alt"]),("active",t["panel_alt"]),("disabled",t["disabled_bg"])],foreground=[("active",t["button_fg"]),("disabled",t["disabled_fg"])]); self.style.map("Accent.TButton",background=[("pressed",t["accent_pressed"]),("active",t["accent_hover"]),("disabled",t["disabled_bg"])],foreground=[("pressed",t["accent_text"]),("active",t["accent_text"]),("disabled",t["disabled_fg"])]); self.style.map("ThinAccent.TButton",background=[("pressed",t["accent_pressed"]),("active",t["accent_hover"]),("disabled",t["disabled_bg"])],foreground=[("active",t["accent_text"]),("disabled",t["disabled_fg"])])
        self.style.configure("TCheckbutton",background=t["panel"],foreground=t["text"]); self.style.configure("TRadiobutton",background=t["panel"],foreground=t["text"]); self.style.map("TCheckbutton",background=[("disabled",t["disabled_bg"])],foreground=[("disabled",t["disabled_fg"])]); self.style.map("TRadiobutton",background=[("disabled",t["disabled_bg"])],foreground=[("disabled",t["disabled_fg"])]); self.style.configure("TEntry",fieldbackground=t["entry_bg"],foreground=t["entry_fg"],insertcolor=t["entry_fg"]); self.style.map("TEntry",fieldbackground=[("focus",t["entry_bg"]),("disabled",t["disabled_bg"])],foreground=[("focus",t["entry_fg"]),("disabled",t["disabled_fg"])],selectbackground=[("focus",t["accent"])],selectforeground=[("focus",t["accent_text"])]); self.style.configure("TCombobox",fieldbackground=t["entry_bg"],foreground=t["entry_fg"],background=t["button_bg"],arrowcolor=t["text"]); self.style.configure("PdfOptimize.TCombobox",fieldbackground=t["entry_bg"],foreground=t["entry_fg"],background=t["button_bg"],arrowcolor=t["text"],bordercolor=t["border"]); self.style.map("PdfOptimize.TCombobox",fieldbackground=[("disabled",t["disabled_bg"]),("readonly",t["entry_bg"]),("focus",t["entry_bg"]),("!disabled",t["entry_bg"])],foreground=[("disabled",t["disabled_fg"]),("readonly",t["entry_fg"]),("focus",t["entry_fg"])],background=[("disabled",t["disabled_bg"]),("readonly",t["button_bg"]),("active",t["button_bg"])],arrowcolor=[("disabled",t["disabled_fg"]),("!disabled",t["text"]) ]); self.style.map("TCombobox",fieldbackground=[("readonly",t["entry_bg"]),("focus",t["entry_bg"]),("disabled",t["disabled_bg"])],foreground=[("readonly",t["entry_fg"]),("focus",t["entry_fg"]),("disabled",t["disabled_fg"])],selectbackground=[("focus",t["accent"])],selectforeground=[("focus",t["accent_text"])],background=[("focus",t["accent"]),("disabled",t["disabled_bg"])]); self.style.configure("Horizontal.TProgressbar",background=t["accent"],troughcolor=t["panel_alt"]); self.style.configure("TNotebook",background=t["panel"],bordercolor=t["border"]); self.style.configure("TNotebook.Tab",background=t["button_bg"],foreground=t["button_fg"],padding=(14,7)); self.style.map("TNotebook.Tab",background=[("selected",t["accent"]),("active",t["panel_alt"])],foreground=[("selected",t["accent_text"]),("active",t["button_fg"])])
        for w in self.tk_widgets:
            try:
                opts = {"bg":t["entry_bg"], "fg":t["entry_fg"], "selectbackground":t["accent"], "selectforeground":t["accent_text"], "highlightbackground":t["border"]}
                # Listbox does not support insertbackground; Text/Entry widgets do.
                if not isinstance(w, tk.Listbox):
                    opts["insertbackground"] = t["entry_fg"]
                w.configure(**opts)
            except Exception: pass
        # Main input PDF listbox: explicitly force dark/light colors. Some Tk themes
        # do not reliably inherit Listbox colors from the generic widget loop.
        try:
            self.listbox.configure(bg=t["entry_bg"], fg=t["entry_fg"],
                                   selectbackground=t["accent"], selectforeground=t["accent_text"],
                                   highlightbackground=t["border"], highlightcolor=t["accent"],
                                   disabledforeground=t["disabled_fg"])
        except Exception:
            pass
        try: self.scroll.canvas.configure(bg=t["bg"]); self.scroll.inner.configure(bg=t["bg"])
        except Exception: pass
        self.after_idle(self._refresh_combobox_popdowns)
        self.save_settings()

    def _theme_combobox_popdown(self, combo):
        """Apply the current theme directly to a ttk Combobox native listbox."""
        t = DARK if self.var_dark.get() else LIGHT
        try:
            popdown = self.tk.call("ttk::combobox::PopdownWindow", str(combo))
            listbox = popdown + ".f.l"
            self.tk.call(listbox, "configure",
                         "-background", t["entry_bg"],
                         "-foreground", t["entry_fg"],
                         "-selectbackground", t["accent"],
                         "-selectforeground", t["accent_text"],
                         "-highlightbackground", t["border"],
                         "-highlightcolor", t["accent"])
            try:
                self.tk.call(popdown + ".f", "configure", "-background", t["entry_bg"])
            except Exception:
                pass
        except Exception:
            pass

    def _walk_widgets(self, parent):
        for child in parent.winfo_children():
            yield child
            for nested in self._walk_widgets(child):
                yield nested

    def _refresh_combobox_popdowns(self):
        for widget in self._walk_widgets(self):
            try:
                if widget.winfo_class() == "TCombobox":
                    self._theme_combobox_popdown(widget)
            except Exception:
                pass

    def _on_combobox_open(self, event):
        # Recolor immediately before and immediately after Tk creates/posts the list.
        self._theme_combobox_popdown(event.widget)
        self.after_idle(lambda combo=event.widget: self._theme_combobox_popdown(combo))

    def lf(self,p,text): return ttk.LabelFrame(p,text=text,padding=8)
    def build(self):
        self.scroll=ScrollableFrame(self,self); self.scroll.pack(fill=tk.BOTH,expand=True); o=self.scroll.inner; o.columnconfigure(0,weight=1)
        head=ttk.Frame(o,padding=(12,10,12,4),style="Panel.TFrame"); head.grid(row=0,column=0,sticky="ew",padx=10,pady=(10,6)); head.columnconfigure(0,weight=1); ttk.Label(head,text=APP_NAME,font=(self.font(),16,"bold")).grid(row=0,column=0,sticky="w"); ttk.Checkbutton(head,text="Dark mode",variable=self.var_dark,command=self.theme).grid(row=0,column=1,sticky="e"); ttk.Label(head,text="Batch page delete/reorder, blank pages, merge, graphical preview and white-page detection.",style="Muted.TLabel").grid(row=1,column=0,columnspan=2,sticky="w",pady=(4,0))
        gs=self.lf(o,"1) Preview renderer"); gs.grid(row=1,column=0,sticky="ew",padx=10,pady=6); gs.columnconfigure(1,weight=1); ttk.Label(gs,text="Page previews and white-page detection use the built-in PDFium renderer; no external program is needed.",style="Muted.TLabel").grid(row=0,column=0,columnspan=4,sticky="w",padx=6,pady=(0,4)); ttk.Label(gs,text="Preview render threads:").grid(row=2,column=0,sticky="w",padx=6,pady=4); self.spin_threads=tk.Spinbox(gs,from_=1,to=8,textvariable=self.var_threads,width=6); self.spin_threads.grid(row=2,column=1,sticky="w",padx=6,pady=4); self.tk_widgets.append(self.spin_threads)
        files=self.lf(o,"2) Input PDFs  —  drag & drop PDF files here"); files.grid(row=2,column=0,sticky="nsew",padx=10,pady=6); files.columnconfigure(0,weight=1); files.rowconfigure(0,weight=1); wrap=ttk.Frame(files,style="Panel.TFrame"); wrap.grid(row=0,column=0,sticky="nsew",padx=6,pady=6); wrap.columnconfigure(0,weight=1); wrap.rowconfigure(0,weight=1)
        t = DARK if self.var_dark.get() else LIGHT
        self.listbox = tk.Listbox(
            wrap,
            selectmode=tk.EXTENDED,
            height=8,
            width=120,
            bg=t["entry_bg"],
            fg=t["entry_fg"],
            selectbackground=t["accent"],
            selectforeground=t["accent_text"],
            highlightbackground=t["border"],
            highlightcolor=t["accent"]
        )
        self.listbox.grid(row=0,column=0,sticky="nsew"); self.tk_widgets.append(self.listbox); sv=ttk.Scrollbar(wrap,orient=tk.VERTICAL,command=self.listbox.yview); sh=ttk.Scrollbar(wrap,orient=tk.HORIZONTAL,command=self.listbox.xview); sv.grid(row=0,column=1,sticky="ns"); sh.grid(row=1,column=0,sticky="ew"); self.listbox.configure(yscrollcommand=sv.set,xscrollcommand=sh.set)
        fb=ttk.Frame(files,style="Panel.TFrame"); fb.grid(row=0,column=1,sticky="ns",padx=6,pady=6); ttk.Button(fb,text="Add PDFs...",command=self.add_files).pack(fill=tk.X,pady=2); ttk.Button(fb,text="Add Folder...",command=self.add_folder).pack(fill=tk.X,pady=2); ttk.Checkbutton(fb,text="Recursive",variable=self.var_recursive).pack(anchor=tk.W,pady=4); ttk.Button(fb,text="Remove Selected",command=self.remove_selected).pack(fill=tk.X,pady=2); ttk.Button(fb,text="Clear",command=self.clear_files).pack(fill=tk.X,pady=2)
        mode=self.lf(o,"2C) Mode"); mode.grid(row=4,column=0,sticky="ew",padx=10,pady=6); [ttk.Radiobutton(mode,text=txt,variable=self.var_mode,value=val,command=self.update_mode).grid(row=0,column=i,sticky="w",padx=6,pady=4) for i,(txt,val) in enumerate([("Normal","same"),("Merge and edit","merge")])]
        self.same=self.lf(o,"3) Normal"); self.same.grid(row=5,column=0,sticky="ew",padx=10,pady=6); [self.same.columnconfigure(i,weight=1) for i in range(6)]; ttk.Label(self.same,text="Action:").grid(row=0,column=0,sticky="w",padx=6,pady=4); ttk.Combobox(self.same,textvariable=self.var_action,state="readonly",values=["Keep pages","Remove pages","Rotate clockwise 90","Rotate clockwise 180","Rotate clockwise 270"],width=24).grid(row=0,column=1,sticky="ew",padx=6,pady=4); ttk.Label(self.same,text="Page range:").grid(row=0,column=2,sticky="w",padx=6,pady=4); ttk.Entry(self.same,textvariable=self.var_range).grid(row=0,column=3,sticky="ew",padx=6,pady=4); ttk.Checkbutton(self.same,text="Remove blank / whole-white pages",variable=self.var_remove_blank).grid(row=1,column=0,columnspan=3,sticky="w",padx=6,pady=4); ttk.Checkbutton(self.same,text="Reverse final page order",variable=self.var_reverse).grid(row=1,column=3,columnspan=2,sticky="w",padx=6,pady=4); ttk.Label(self.same,text="Range examples: all, first, last, odd, even, 1-3,5,last, 2-last, 10-1.",style="Muted.TLabel").grid(row=2,column=0,columnspan=6,sticky="w",padx=6,pady=4); self.btn_start = ttk.Button(self.same,text="Apply all",style="Accent.TButton",command=self.start); self.btn_start.grid(row=3,column=0,padx=6,pady=6,sticky="ew"); ttk.Button(self.same,text="Apply selected",command=self.apply_selected).grid(row=3,column=1,padx=6,pady=6,sticky="ew"); ttk.Button(self.same,text="Advanced edit selected...",command=self.visual_selected).grid(row=3,column=2,padx=6,pady=6,sticky="ew")
        self.each=self.lf(o,"4B) Per-file edit (hidden)"); self.each.grid(row=6,column=0,sticky="ew",padx=10,pady=6); ttk.Label(self.each,text="Select a PDF, then quick edit or open advanced editor with list/graphic modes.").grid(row=0,column=0,columnspan=4,sticky="w",padx=6,pady=4); ttk.Button(self.each,text="Quick edit selected",command=self.quick_edit_selected).grid(row=1,column=0,padx=6,pady=4); ttk.Button(self.each,text="Advanced edit selected...",command=self.visual_selected).grid(row=1,column=1,padx=6,pady=4); self.each.grid_remove()
        self.merge=self.lf(o,"4C) Merge and edit"); self.merge.grid(row=7,column=0,sticky="ew",padx=10,pady=6); self.merge.columnconfigure(1,weight=1); ttk.Label(self.merge,text="Direct merge spec:").grid(row=0,column=0,sticky="nw",padx=6,pady=4); self.merge_text=tk.Text(self.merge,height=5,width=100); self.merge_text.grid(row=0,column=1,sticky="ew",padx=6,pady=4); self.tk_widgets.append(self.merge_text); self.merge_text.insert("1.0","1:all\n2:1-3,5\n1:last"); ttk.Label(self.merge,text="Use input file index before colon. Multi-kid form fields are restored after deleting/reordering pages.",style="Muted.TLabel").grid(row=1,column=1,sticky="w",padx=6); ttk.Button(self.merge,text="Create merge from spec",command=self.start).grid(row=2,column=0,padx=6,pady=4); ttk.Button(self.merge,text="Advanced merge&edit all...",command=self.visual_merge).grid(row=2,column=1,sticky="w",padx=6,pady=4)
        out=self.lf(o,"2B) Output options"); out.grid(row=3,column=0,sticky="ew",padx=10,pady=6); [out.columnconfigure(i,weight=1) for i in range(6)]; self.chk_inplace=ttk.Checkbutton(out,text="Inplace — replace original PDFs",variable=self.var_inplace,command=self.output_state); self.chk_inplace.grid(row=0,column=0,columnspan=2,sticky="w",padx=6,pady=4); ttk.Label(out,text="Inplace is disabled for merge mode. Writes temp first, then replaces after success.",style="Muted.TLabel").grid(row=0,column=2,columnspan=4,sticky="w",padx=6,pady=4); ttk.Label(out,text="Output folder:").grid(row=1,column=0,sticky="w",padx=6,pady=4); self.entry_out=ttk.Entry(out,textvariable=self.var_outdir); self.entry_out.grid(row=1,column=1,columnspan=3,sticky="ew",padx=6,pady=4); self.btn_out=ttk.Button(out,text="Browse...",command=self.browse_outdir); self.btn_out.grid(row=1,column=4,sticky="ew",padx=6,pady=4); ttk.Label(out,text="Filename suffix:").grid(row=2,column=0,sticky="w",padx=6,pady=4); self.entry_suffix=ttk.Entry(out,textvariable=self.var_suffix); self.entry_suffix.grid(row=2,column=1,sticky="ew",padx=6,pady=4); self.chk_over=ttk.Checkbutton(out,text="Overwrite if output exists",variable=self.var_overwrite); self.chk_over.grid(row=2,column=2,sticky="w",padx=6,pady=4); ttk.Label(out,text="Merged file name:").grid(row=3,column=0,sticky="w",padx=6,pady=4); self.entry_merge_name=ttk.Entry(out,textvariable=self.var_merge_name); self.entry_merge_name.grid(row=3,column=1,sticky="ew",padx=6,pady=4); ttk.Label(out,text="PDF optimization:").grid(row=4,column=0,sticky="w",padx=6,pady=4); self.combo_pdf_optimize=ttk.Combobox(out,textvariable=self.var_pdf_optimize,state="readonly",values=PDF_OPTIMIZE_VALUES,width=34,style="PdfOptimize.TCombobox"); self.combo_pdf_optimize.grid(row=4,column=1,columnspan=2,sticky="ew",padx=6,pady=4); ttk.Label(out,text="Safe and Clean both remove images no page draws. Use None to keep every original object.",style="Muted.TLabel").grid(row=4,column=3,columnspan=3,sticky="w",padx=6,pady=4)
        run=ttk.Frame(o,padding=(10,6),style="Panel.TFrame"); run.grid(row=8,column=0,sticky="ew",padx=10,pady=6); run.columnconfigure(0,weight=1); self.progress=ttk.Progressbar(run,mode="determinate"); self.progress.grid(row=0,column=0,sticky="ew",padx=(0,8)); self.btn_stop=ttk.Button(run,text="Stop",command=self.stop_job,state=tk.DISABLED); self.btn_stop.grid(row=0,column=1,padx=4)
        logf=self.lf(o,"Log"); logf.grid(row=9,column=0,sticky="nsew",padx=10,pady=(6,10)); logf.columnconfigure(0,weight=1); logf.rowconfigure(0,weight=1); self.log_text=tk.Text(logf,height=10,width=120,wrap=tk.WORD); self.log_text.grid(row=0,column=0,sticky="nsew",padx=6,pady=6); self.tk_widgets.append(self.log_text); ttk.Scrollbar(logf,orient=tk.VERTICAL,command=self.log_text.yview).grid(row=0,column=1,sticky="ns"); self.log_text.configure(yscrollcommand=lambda f,l: None); self.log("Ready. Advanced editor now has List mode + Graphic mode + View button.")
    def section(self,frame,en):
        for c in frame.winfo_children():
            try: c.configure(state=tk.NORMAL if en else tk.DISABLED)
            except Exception: pass
    def update_mode(self):
        self.section(self.same, self.var_mode.get()=="same")
        self.section(self.each, False)
        self.section(self.merge, self.var_mode.get()=="merge")
        self.output_state()
        try:
            self.each.grid_remove()
        except Exception:
            pass
    def output_state(self):
        m=self.var_mode.get(); inplace=self.var_inplace.get() and m!="merge"
        if m=="merge": self.var_inplace.set(False); inplace=False
        try: self.chk_inplace.configure(state=tk.DISABLED if m=="merge" else tk.NORMAL)
        except Exception: pass
        for w in [self.entry_out,self.btn_out,self.chk_over]:
            try: w.configure(state=tk.DISABLED if inplace else tk.NORMAL)
            except Exception: pass
        if inplace: self.var_overwrite.set(False)
        try: self.entry_suffix.configure(state=tk.NORMAL if ((not inplace) and m!="merge") else tk.DISABLED)
        except Exception: pass
        try: self.entry_merge_name.configure(state=tk.NORMAL if m=="merge" else tk.DISABLED)
        except Exception: pass
        self.save_settings()
    def log(self,msg): self.log_text.insert(tk.END,"[%s] %s\n"%(time.strftime("%H:%M:%S"),msg)); self.log_text.see(tk.END)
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
            self.log("Drag-and-drop active: drop PDF files anywhere in this window.")
        else:
            self.log("Drag-and-drop unavailable; use 'Add PDFs...' or 'Add Folder...'.")

    def on_dropped_files(self, pdfs, skipped, point):
        before = len(self.files)
        self.add_paths(pdfs)
        if skipped:
            self.log("%d non-PDF dropped item(s) ignored." % skipped)

    def add_files(self): self.add_paths(filedialog.askopenfilenames(title="Select PDFs",filetypes=[("PDF files","*.pdf"),("All files","*")]))
    def add_folder(self):
        folder=filedialog.askdirectory(title="Select folder containing PDFs")
        if not folder: return
        paths=[]
        if self.var_recursive.get():
            for root,dirs,names in os.walk(folder):
                for n in names:
                    if n.lower().endswith(".pdf"): paths.append(os.path.join(root,n))
        else: paths=[os.path.join(folder,n) for n in os.listdir(folder) if n.lower().endswith(".pdf")]
        self.add_paths(paths)
    def add_paths(self,paths):
        cur=set(self.files); added=0
        for p in paths:
            p=os.path.abspath(p)
            if p.lower().endswith(".pdf") and os.path.isfile(p) and p not in cur:
                self.files.append(p); self.listbox.insert(tk.END,"%d | %s"%(len(self.files),p)); cur.add(p); added+=1
        self.log("Added %d PDF(s). Total: %d."%(added,len(self.files)))
    def remove_selected(self):
        for i in reversed(self.listbox.curselection()): del self.files[i]
        old=list(self.files); self.files=[]; self.listbox.delete(0,tk.END); self.add_paths(old)
    def clear_files(self): self.files=[]; self.listbox.delete(0,tk.END); self.log("Cleared input list.")
    def browse_outdir(self):
        d=filedialog.askdirectory(title="Select output folder")
        if d: self.var_outdir.set(d)
    def selected_file(self):
        s=self.listbox.curselection()
        if not s: messagebox.showerror("No file selected","Please select one PDF."); return None
        return self.files[s[0]]
    def build_items(self,path):
        """Page items for one file, or NoOutputError if this file's
        result would be empty / a no-op copy.  Batch callers count
        NoOutputError as skipped-empty (never written, never OK)."""
        r=PdfReader(path); total=len(r.pages); action=self.var_action.get()
        name=os.path.basename(path)
        if total<=0:
            raise NoOutputError("%s has 0 pages - nothing to output." % name)
        if action.startswith("Rotate clockwise"):
            try:
                degrees = int(action.replace("Rotate clockwise", "").replace("degree", "").replace("degrees", "").strip())
            except Exception:
                degrees = 90
            rotate_pages=set(parse_spec(self.var_range.get(),total))
            pages=list(range(total))
            if self.var_remove_blank.get():
                pages=[i for i in pages if not is_blank_page(r.pages[i],path,i)]
            if not pages:
                raise NoOutputError("%s: every page is blank/white and 'Remove blank' is on - the output would be empty." % name)
            if not (rotate_pages & set(pages)):
                raise NoOutputError("%s: page range %r matches no page that would be output - nothing would be rotated." % (name,self.var_range.get()))
            if self.var_reverse.get(): pages.reverse()
            out=[]
            for i in pages:
                if i in rotate_pages:
                    out.append((path,i,degrees))
                else:
                    out.append((path,i))
            return out
        if action not in ("Keep pages","Remove pages"):
            raise NoOutputError("Unknown action %r. Choose Keep pages, Remove pages, or a Rotate action." % action)
        selected=parse_spec(self.var_range.get(),total)
        if action=="Remove pages":
            pages=[i for i in range(total) if i not in set(selected)]
            if not pages:
                raise NoOutputError("%s: Remove pages range %r covers all %d page(s) - the output would be empty." % (name,self.var_range.get(),total))
        else:
            pages=selected
        if self.var_remove_blank.get():
            pages=[i for i in pages if not is_blank_page(r.pages[i],path,i)]
            if not pages:
                raise NoOutputError("%s: every selected page is blank/white and 'Remove blank' is on - the output would be empty." % name)
        if self.var_reverse.get(): pages.reverse()
        return [(path,i) for i in pages]
    def pdf_optimize_mode(self):
        try:
            v = self.var_pdf_optimize.get()
            return v if v in PDF_OPTIMIZE_VALUES else PDF_OPTIMIZE_SAFE
        except Exception:
            return PDF_OPTIMIZE_NONE
    def output_for_file(self,path):
        """Final destination for one file.  [Phase A] Inplace returns
        the input path itself: write_items writes a verified temp
        file first and only then replaces it, so no separate
        tmp_inplace/os.replace step remains at call sites."""
        if self.var_inplace.get() and self.var_mode.get()!="merge":
            return path
        return safe_out(path,self.var_outdir.get(),self.var_suffix.get(),self.var_overwrite.get())
    def _nominal_output_for_file(self,path):
        """Output name before existing-file _2 suffixing; collisions
        and duplicate basenames are judged on this name."""
        base=os.path.splitext(os.path.basename(path))[0]
        suffix=self.var_suffix.get() or "_organized"
        return os.path.join(self.var_outdir.get(),base+suffix+".pdf")
    def _merge_output_nominal(self):
        name=self.var_merge_name.get() or "merged_organized.pdf"
        if not name.lower().endswith(".pdf"): name += ".pdf"
        return os.path.join(self.var_outdir.get(),name)
    def merge_output_path(self):
        out=self._merge_output_nominal()
        if os.path.exists(out) and not self.var_overwrite.get():
            base,ext=os.path.splitext(out); n=2
            while os.path.exists("%s_%d%s"%(base,n,ext)): n+=1
            out="%s_%d%s"%(base,n,ext)
        return out
    @staticmethod
    def _check_name_component(value,what):
        """[Phase A] Suffix / merged name must stay inside the output
        folder: no path separators, no '.'/'..' escape."""
        value=value or ""
        if "/" in value or "\\" in value or value.strip() in (".",".."):
            raise NoOutputError("%s %r must be a plain name without path separators." % (what,value))
        return value
    def _preflight(self,indices=None):
        """[Phase A] Whole-run rejection for instruction-level
        defects only, before makedirs/settings/temp/confirm:
        no files/selection, bad numeric threads, blank/invalid
        range, unknown action/mode, escaping suffix/name, empty or
        invalid merge spec, and output collisions / duplicate
        basenames (listed).  Per-file empty results are NOT decided
        here; the batch skips and reports those items."""
        if not self.files:
            raise NoOutputError("Please add at least one PDF.")
        if indices is None:
            indices=list(range(len(self.files)))
        indices=list(indices)
        if not indices:
            raise NoOutputError("Please select one or more PDFs in the input list.")
        for i in indices:
            if i<0 or i>=len(self.files):
                raise NoOutputError("Selected file index %d does not exist." % (i+1))
        try:
            threads=self.var_threads.get()
        except Exception:
            raise NoOutputError("Preview render threads must be a whole number from 1 to 8.")
        require_positive(threads,"Preview render threads",maximum=8)
        if int(threads)!=threads:
            raise NoOutputError("Preview render threads must be a whole number from 1 to 8 (got %r)." % (threads,))
        mode=self.var_mode.get()
        if mode not in ("same","merge"):
            raise NoOutputError("Unknown mode %r. Choose Normal or Merge and edit." % mode)
        inplace=bool(self.var_inplace.get()) and mode!="merge"
        if mode=="merge":
            self._check_name_component(self.var_merge_name.get(),"Merged file name")
            require_nonblank_text(self.var_outdir.get(),"Output folder")
            self.parse_merge()
            reject_output_collisions([self._merge_output_nominal()],self.files)
        else:
            action=self.var_action.get()
            if action not in ("Keep pages","Remove pages","Rotate clockwise 90","Rotate clockwise 180","Rotate clockwise 270"):
                raise NoOutputError("Unknown action %r. Choose Keep pages, Remove pages, or a Rotate action." % action)
            _validate_range_syntax(self.var_range.get())
            self._check_name_component(self.var_suffix.get(),"Filename suffix")
            if inplace:
                reject_output_collisions([self.files[i] for i in indices],[])
            else:
                require_nonblank_text(self.var_outdir.get(),"Output folder")
                reject_output_collisions(
                    [self._nominal_output_for_file(self.files[i]) for i in indices],
                    self.files)
        return indices
    def validate(self,indices=None):
        """[Phase A] Pre-flight guards first (no side-effects on
        rejection), then create the output folder if needed, then
        the inplace confirm dialog."""
        try:
            self._preflight(indices)
        except Exception as e:
            messagebox.showerror("Cannot run",str(e)); return False
        inplace=bool(self.var_inplace.get()) and self.var_mode.get()!="merge"
        if not inplace and not os.path.isdir(self.var_outdir.get()):
            try: os.makedirs(self.var_outdir.get())
            except Exception as e: messagebox.showerror("Output folder error",str(e)); return False
        if inplace:
            return messagebox.askyesno("Confirm inplace replacement","Inplace mode replaces original PDFs after success. Keep backups. Continue?")
        return True
    def apply_selected(self):
        selected = list(self.listbox.curselection())
        if not selected:
            messagebox.showerror("No file selected", "Please select one or more PDFs in the input list.")
            return
        # [Phase A] Same pre-flight as Apply all (previously this
        # bypassed validate() entirely, incl. the inplace confirm).
        if not self.validate(selected):
            return
        ok = fail = skipped = 0
        for idx in selected:
            p = self.files[idx]
            try:
                items = self.build_items(p)
            except NoOutputError as e:
                skipped += 1
                self.log("SKIPPED (empty result) %s: %s" % (os.path.basename(p), e))
                continue
            except Exception as e:
                fail += 1
                self.log("FAILED selected %s: %s" % (os.path.basename(p), e))
                continue
            try:
                out = self.output_for_file(p)
                write_items(items, out, self.pdf_optimize_mode())
                ok += 1
                self.log("OK selected -> %s" % out)
            except Exception as e:
                fail += 1
                self.log("FAILED selected %s: %s" % (os.path.basename(p), e))
        summary = ("Finished. Success: %d, Failed: %d, Skipped (empty result): %d, Not run: 0."
                   % (ok, fail, skipped))
        if ok == 0 and (fail or skipped):
            messagebox.showerror("Apply selected - nothing was written", summary)
        else:
            messagebox.showinfo("Apply selected", summary)

    def quick_edit_selected(self):
        sel=list(self.listbox.curselection())
        if not sel:
            messagebox.showerror("No file selected","Please select one PDF."); return
        idx=sel[0]; p=self.files[idx]
        if not self.validate([idx]):
            return
        try:
            write_items(self.build_items(p),self.output_for_file(p),self.pdf_optimize_mode())
            self.log("OK -> %s"%self.output_for_file(p))
        except Exception as e: messagebox.showerror("Quick edit failed - nothing was written",str(e))
    def parse_merge(self):
        items=[]
        for line in self.merge_text.get("1.0",tk.END).splitlines():
            line=line.strip()
            if not line or line.startswith("#"): continue
            if ":" not in line: raise NoOutputError("Bad merge spec line: %s" % line)
            left,spec=line.split(":",1)
            try:
                idx=int(left.strip())-1
            except ValueError:
                raise NoOutputError("Bad merge spec line (file index is not a number): %s" % line)
            if idx<0 or idx>=len(self.files): raise NoOutputError("File index out of range: %s" % left)
            p=self.files[idx]
            try:
                total=page_count(p)
            except Exception as e:
                raise NoOutputError("Cannot read %s: %s" % (os.path.basename(p),e))
            for pg in parse_spec(spec,total): items.append((p,pg))
        if not items:
            raise NoOutputError("Merge spec selects no pages (it is empty, comments only, or every range matches nothing) - the merged output would be empty.")
        return items
    def start(self):
        if self.worker and self.worker.is_alive(): return
        if not self.validate(): return
        self.stop=False; self.save_settings(); self.progress.configure(value=0,maximum=(1 if self.var_mode.get()=="merge" else max(1,len(self.files)))); 
        try: self.btn_start.configure(state=tk.DISABLED)
        except Exception: pass
        self.btn_stop.configure(state=tk.NORMAL); self.worker=threading.Thread(target=self.run_worker); self.worker.daemon=True; self.worker.start()
    def stop_job(self): self.stop=True; self.log("Stop requested.")
    def run_worker(self):
        ok=fail=skipped=not_run=0
        try:
            if self.var_mode.get()=="merge":
                try:
                    items=self.parse_merge()
                    out=self.merge_output_path()
                    write_items(items,out,self.pdf_optimize_mode()); ok=1; self.qlog("OK merged -> %s"%out); self.progress_after(1)
                except NoOutputError as e:
                    skipped+=1; self.qlog("SKIPPED (empty result) merge: %s"%e)
                except Exception as e: fail+=1; self.qlog("FAILED merge: %s"%e)
            else:
                files=list(self.files)
                for n,p in enumerate(files,1):
                    if self.stop:
                        not_run=len(files)-n+1
                        break
                    try:
                        items=self.build_items(p)
                    except NoOutputError as e:
                        skipped+=1; self.qlog("SKIPPED (empty result) %s: %s"%(os.path.basename(p),e))
                        self.progress_after(n); continue
                    except Exception as e:
                        fail+=1; self.qlog("FAILED %s: %s"%(os.path.basename(p),e))
                        self.progress_after(n); continue
                    try:
                        out=self.output_for_file(p)
                        write_items(items,out,self.pdf_optimize_mode())
                        ok+=1; self.qlog("OK -> %s"%out)
                    except Exception as e: fail+=1; self.qlog("FAILED %s: %s"%(os.path.basename(p),e))
                    self.progress_after(n)
        finally:
            self._last_summary=(ok,fail,skipped,not_run)
            self.qlog("Finished. Success: %d, Failed: %d, Skipped (empty result): %d, Not run: %d."%(ok,fail,skipped,not_run))
            self.done_after()
    def progress_after(self,v): self.after(0,lambda:self.progress.configure(value=v))
    def done_after(self):
        def _done():
            try: self.btn_start.configure(state=tk.NORMAL)
            except Exception: pass
            self.btn_stop.configure(state=tk.DISABLED)
            self.save_settings()
            ok,fail,skipped,not_run=getattr(self,"_last_summary",(0,0,0,0))
            if ok==0 and (fail or skipped):
                # [Phase A] Total failure is a distinct error dialog,
                # not the same log line as partial failure.
                messagebox.showerror("Nothing was written",
                    "Finished. Success: %d, Failed: %d, Skipped (empty result): %d, Not run: %d.\n\nNo output file was written."%(ok,fail,skipped,not_run))
        self.after(0, _done)
    def choose_blank_size(self,paths):
        sizes=collect_page_sizes(paths)
        if not sizes: return (595.28,841.89)
        if len(sizes)==1: return list(sizes.keys())[0]
        win=tk.Toplevel(self); win.title("Choose blank page size"); win.transient(self); win.grab_set(); t=DARK if self.var_dark.get() else LIGHT; win.configure(bg=t["bg"]); ttk.Label(win,text="More than one page size exists. Choose blank page size:").pack(anchor="w",padx=12,pady=(12,6)); var=tk.StringVar(); result=[]
        for (w,h),cnt in sorted(sizes.items()):
            val="%.2f,%.2f"%(w,h)
            if not var.get(): var.set(val)
            ttk.Radiobutton(win,text="%.2f x %.2f pt — %d page(s)"%(w,h,cnt),variable=var,value=val).pack(anchor="w",padx=20,pady=2)
        def ok():
            a,b=var.get().split(","); result[:] = [(float(a),float(b))]; win.destroy()
        ttk.Button(win,text="OK",command=ok).pack(anchor="e",padx=12,pady=12); self.wait_window(win); return result[0] if result else list(sizes.keys())[0]
    def visual_selected(self):
        p=self.selected_file()
        if not p: return
        try:
            total=page_count(p)
        except Exception as e:
            messagebox.showerror("Cannot open PDF","%s: %s"%(os.path.basename(p),e)); return
        if total<=0:
            messagebox.showerror("Cannot open PDF","%s has 0 pages - there is nothing to edit."%os.path.basename(p)); return
        VisualEditor(self,"Advanced edit: "+os.path.basename(p),[(p,i) for i in range(total)],[p],p)
    def visual_merge(self):
        if not self.files: messagebox.showerror("No PDFs","Please add PDFs first."); return
        items=[]
        for p in self.files:
            try:
                total=page_count(p)
            except Exception as e:
                messagebox.showerror("Cannot open PDF","%s: %s"%(os.path.basename(p),e)); return
            for i in range(total): items.append((p,i))
        if not items:
            messagebox.showerror("Cannot open editor","Every input PDF has 0 pages - there is nothing to edit."); return
        VisualEditor(self,"Advanced merge&edit all PDFs",items,list(self.files),None)
    def on_close(self):
        if self.worker and self.worker.is_alive():
            if not messagebox.askyesno("Processing running","A job is running. Quit anyway?"): return
            self.stop=True
        self.save_settings(); self.destroy()

def main(): App().mainloop()
if __name__=="__main__": main()
