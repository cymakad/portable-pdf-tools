#!/usr/bin/env python3
"""
Drag & Drop PDF Printer (GUI)

Drop one or more PDFs into the window, choose print options in the window,
preview the selected PDF, sort the file list, then click "PRINT selected PDF(s)".
Printing is done through the SumatraPDF.exe that sits next to this script,
using the same printing engine as batch_print_pdf_sumatrapdf.py.

Run:
    py drag_drop_print_pdf.py

Optional packages (already installed here):
    tkinterdnd2   drag & drop
    PDFium + Pillow    in-window page preview
No JSON config is read; every option is set in the GUI.
"""

from __future__ import annotations

import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk

# --- Optional drag-and-drop support ---------------------------------------------------------
try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
    _DND_OK = True
except Exception:  # pragma: no cover - only hit when dependency missing
    _DND_OK = False

# --- Optional preview support ---------------------------------------------------------------
try:
    import pypdfium2 as pdfium
except Exception:  # pragma: no cover
    pdfium = None
try:
    from PIL import Image, ImageTk
except Exception:  # pragma: no cover
    Image = None
    ImageTk = None

# --- Reuse the proven printing engine from the existing batch script -------------------------
HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

try:
    import batch_print_pdf_sumatrapdf as engine
except Exception as exc:  # pragma: no cover
    print(f"ERROR: cannot load batch_print_pdf_sumatrapdf.py next to this script: {exc}")
    raise SystemExit(2)

# Page-count reader for open-ended ranges such as "5-" (pypdf / PyPDF2).
try:
    from pypdf import PdfReader as _PageReader  # type: ignore
except Exception:
    try:
        from PyPDF2 import PdfReader as _PageReader  # type: ignore
    except Exception:
        _PageReader = None


def _expand_open_ended_ranges(page_range: str, pdf: Path) -> str:
    """Expand 'N-' to 'N-<last page>' so SumatraPDF gets an explicit range."""
    parts = [part.strip() for part in page_range.split(",")]
    if not any(re.fullmatch(r"\d+-", part) for part in parts):
        return page_range
    reader = _PageReader or getattr(engine, "PdfReader", None)
    if reader is None:
        return page_range  # no page-count library available; pass through
    try:
        with pdf.open("rb") as handle:
            last_page = len(reader(handle).pages)
    except Exception:
        return page_range
    expanded: List[str] = []
    for part in parts:
        match = re.fullmatch(r"(\d+)-", part)
        if match:
            start = int(match.group(1))
            expanded.append(f"{start}-{last_page}" if start <= last_page else part)
        else:
            expanded.append(part)
    return ",".join(expanded)


# ----------------------------------------------------------------------------------------------
# Constants / defaults (GUI-only, nothing is read from a config file)
# ----------------------------------------------------------------------------------------------
PRINTER_DEFAULT = "(default printer)"

DEFAULTS: Dict[str, str] = {
    "pages": "",             # "" = all pages
    "paper": "A4",
    "scale": "actual",
    "duplex": "long",
    "orient": "portrait",
    "copies": "1",
    "color": "default",      # SumatraPDF: color | monochrome | printer default
    "printer": "",           # "" -> use Windows default printer
}

PAPERS = ["A2", "A3", "A4", "A5", "A6", "letter", "legal", "tabloid", "statement"]
SCALINGS = ["actual", "shrink", "fit"]
DUPLEXES = ["off", "long", "short"]
ORIENTATIONS = ["portrait", "landscape"]
COLOR_MODES = ["default", "color", "grayscale", "monochrome"]
COLOR_LABELS = {
    "default": "Printer default",
    "color": "Color",
    "grayscale": "Grayscale",
    "monochrome": "Black & white",
}
SORT_MODES = ["Name (natural)", "Name", "Full path", "Date modified", "Size"]
GRAYSCALE_DPI = 300


def _make_grayscale_pdf(src: Path, dst: Path, dpi: int = GRAYSCALE_DPI) -> None:
    """Render every page to a grayscale bitmap PDF (SumatraPDF has no grayscale flag)."""
    if pdfium is None:
        raise RuntimeError("Grayscale needs PDFium: pip install pypdfium2")
    import math

    from pypdfium2 import raw as pdfium_c

    document = pdfium.PdfDocument(str(src))
    output = pdfium.PdfDocument.new()
    try:
        document.init_forms()
        scale = dpi / 72.0
        for index in range(len(document)):
            page = document[index]
            try:
                width_pt, height_pt = page.get_size()
                # Pixmap sizes of the original renderer: ceil(pt * scale)
                # per axis (the epsilon keeps exact-integer products -
                # e.g. 792 pt at 300 dpi - from rounding up on float
                # error; PDFium's own render() would give 3301 px where
                # the original gives 3300).
                width = int(math.ceil(width_pt * scale - 1e-6))
                height = int(math.ceil(height_pt * scale - 1e-6))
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
                    image = bitmap.to_pil()
                finally:
                    bitmap.close()
                gray = image.convert("L")
                image.close()
                bmp = pdfium.PdfBitmap.from_pil(gray)
                gray.close()
                image_obj = pdfium.PdfImage.new(output)
                image_obj.set_bitmap(bmp)
                # A PDF image XObject is drawn in a 1x1 unit square, so
                # the matrix scales are the full page size in points.
                image_obj.set_matrix(pdfium.PdfMatrix(a=width_pt, d=height_pt))
                new_page = output.new_page(width_pt, height_pt)
                new_page.insert_obj(image_obj)
                new_page.gen_content()
                new_page.close()
                image_obj.close()
                bmp.close()
            finally:
                page.close()
        output.save(str(dst))
    finally:
        output.close()
        document.close()


def _print_with_copies(sumatra: Path, pdf: Path, printer: Optional[str],
                       settings: str, copies: int) -> None:
    """Send all copies in ONE SumatraPDF call using the 'Nx' print-settings token."""
    count = max(1, int(copies))
    all_settings = f"{settings},{count}x" if settings else f"{count}x"
    command = [str(sumatra), "-silent"]
    command += ["-print-to", printer] if printer else ["-print-to-default"]
    command += ["-print-settings", all_settings, str(pdf)]
    completed = subprocess.run(
        command, capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    if completed.returncode != 0:
        raise RuntimeError(
            f"SumatraPDF print failed (rc={completed.returncode}): "
            f"{completed.stderr or completed.stdout}"
        )


def _list_printers() -> List[str]:
    """Best-effort list of installed Windows printers (editable combobox as fallback)."""
    try:
        import win32print  # type: ignore
        flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
        return sorted({p[2] for p in win32print.EnumPrinters(flags)})
    except Exception:
        pass
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "(Get-Printer).Name"],
            capture_output=True, text=True, timeout=25,
        )
        return sorted({line.strip() for line in result.stdout.splitlines() if line.strip()})
    except Exception:
        return []


# ----------------------------------------------------------------------------------------------
# GUI application
# ----------------------------------------------------------------------------------------------
class App:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Drag & Drop PDF Printer")
        self.root.geometry("1240x780")
        self.root.minsize(1060, 660)

        self.items: List[Dict[str, object]] = []   # each: path, selected + option fields
        self.log_q: queue.Queue = queue.Queue()
        self.printing = False
        self._loading = False
        self.sumatra: Optional[Path] = engine._find_sumatra(None)
        self.printers = _list_printers()

        # Option variables (shared by the options panel)
        self.var_pages = tk.StringVar()
        self.var_paper = tk.StringVar()
        self.var_scale = tk.StringVar()
        self.var_duplex = tk.StringVar()
        self.var_orient = tk.StringVar()
        self.var_copies = tk.StringVar()
        self.var_color = tk.StringVar()
        self.var_printer = tk.StringVar()
        self.var_sort = tk.StringVar(value=SORT_MODES[0])
        self.var_desc = tk.BooleanVar(value=False)
        self.status_var = tk.StringVar()

        # Preview state
        self.preview_doc = None
        self.preview_path: Optional[Path] = None
        self.preview_page = 0
        self.preview_photo = None

        self._build_ui()
        self._reset_option_widgets()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(100, self._drain_log)

        if not _DND_OK:
            self._log(
                "Drag-and-drop is unavailable: install tkinterdnd2 (pip install tkinterdnd2). "
                "You can still use the 'Add PDFs...' button.",
                "ERR",
            )
        if self.sumatra:
            self.status_var.set(f"SumatraPDF: {self.sumatra}")
            self._log(f"SumatraPDF found: {self.sumatra}", "OK")
        else:
            self.status_var.set("SumatraPDF.exe NOT FOUND")
            self._log("ERROR: SumatraPDF.exe not found next to this script.", "ERR")

    # ------------------------------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------------------------------
    def _build_ui(self) -> None:
        root = self.root
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=2)   # file list
        root.rowconfigure(1, weight=0)   # options
        root.rowconfigure(2, weight=1)   # preview + log
        root.rowconfigure(3, weight=0)   # buttons / status

        # ---- 1. File list / drop zone ----
        frm_files = ttk.LabelFrame(
            root, text="1   Drop PDFs here (or click 'Add PDFs...')", padding=8
        )
        frm_files.grid(row=0, column=0, sticky="nsew", padx=10, pady=(10, 4))
        frm_files.columnconfigure(0, weight=1)
        frm_files.rowconfigure(1, weight=1)

        hint = ttk.Label(
            frm_files,
            text="Drop files/folders here. Tick ✓ to include. Select a row to edit its options.",
        )
        hint.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 5))

        sort_bar = ttk.Frame(frm_files)
        sort_bar.grid(row=0, column=2, sticky="e", pady=(0, 5))
        ttk.Label(sort_bar, text="Sort:").pack(side=tk.LEFT, padx=(0, 4))
        ttk.Combobox(sort_bar, textvariable=self.var_sort, values=SORT_MODES,
                     state="readonly", width=15).pack(side=tk.LEFT)
        self.btn_desc = ttk.Button(sort_bar, text="Asc", command=self._toggle_sort, width=7)
        self.btn_desc.pack(side=tk.LEFT, padx=(4, 0))
        ttk.Button(sort_bar, text="Re-sort", command=self._sort_items).pack(side=tk.LEFT, padx=(4, 0))

        tree_frame = ttk.Frame(frm_files)
        tree_frame.grid(row=1, column=0, columnspan=3, sticky="nsew")
        tree_frame.columnconfigure(0, weight=1)
        tree_frame.rowconfigure(0, weight=1)

        columns = ("sel", "file", "pages", "paper", "scale", "duplex", "orient",
                   "copies", "color", "printer")
        self.tree = ttk.Treeview(tree_frame, columns=columns, show="headings",
                                 selectmode="extended", height=10)
        headings = {
            "sel": "✓", "file": "PDF file", "pages": "Pages", "paper": "Paper",
            "scale": "Scaling", "duplex": "Duplex", "orient": "Orientation",
            "copies": "Copies", "color": "Color", "printer": "Printer",
        }
        widths = {
            "sel": 34, "file": 300, "pages": 145, "paper": 68, "scale": 76,
            "duplex": 72, "orient": 92, "copies": 58, "color": 105, "printer": 205,
        }
        for col in columns:
            anchor = tk.CENTER if col in ("sel", "copies") else tk.W
            self.tree.heading(col, text=headings[col], anchor=anchor)
            self.tree.column(col, width=widths[col], anchor=anchor,
                             stretch=(col == "file"), minwidth=30)
        self.tree.tag_configure("missing", foreground="#c62828")

        yscroll = ttk.Scrollbar(tree_frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=yscroll.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        yscroll.grid(row=0, column=1, sticky="ns")

        self.tree.bind("<Button-1>", self._on_tree_click)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        if _DND_OK:
            self.tree.drop_target_register(DND_FILES)
            self.tree.dnd_bind("<<Drop>>", self._on_drop)
            hint.drop_target_register(DND_FILES)
            hint.dnd_bind("<<Drop>>", self._on_drop)

        btn_bar = ttk.Frame(frm_files)
        btn_bar.grid(row=2, column=0, columnspan=3, sticky="w", pady=(6, 0))
        ttk.Button(btn_bar, text="Add PDFs...", command=self._browse).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(btn_bar, text="Remove selected", command=self._remove_selected).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(btn_bar, text="Clear all", command=self._clear_all).pack(side=tk.LEFT)
        self.path_label = ttk.Label(btn_bar, text="", foreground="#555555")
        self.path_label.pack(side=tk.LEFT, padx=(16, 0))

        # ---- 2. Options ----
        frm_opt = ttk.LabelFrame(
            root, text="2   Print options (changes apply to the selected PDF(s))", padding=8
        )
        frm_opt.grid(row=1, column=0, sticky="ew", padx=10, pady=4)
        frm_opt.columnconfigure(1, weight=1)

        ttk.Label(frm_opt, text="Printer:").grid(row=0, column=0, sticky="w", padx=(0, 6), pady=3)
        self.cb_printer = ttk.Combobox(
            frm_opt, textvariable=self.var_printer,
            values=[PRINTER_DEFAULT] + self.printers, state="normal", width=70,
        )
        self.cb_printer.grid(row=0, column=1, columnspan=9, sticky="ew", pady=3)

        option_row = [
            ("Paper:", self.var_paper, PAPERS, 6, 8),
            ("Scaling:", self.var_scale, SCALINGS, 10, 9),
            ("Duplex:", self.var_duplex, DUPLEXES, 14, 8),
            ("Orientation:", self.var_orient, ORIENTATIONS, 18, 13),
        ]
        col = 0
        for label, variable, values, width, pad in option_row:
            ttk.Label(frm_opt, text=label).grid(row=1, column=col, sticky="w", padx=(0, 4), pady=3)
            combo = ttk.Combobox(frm_opt, textvariable=variable, values=values,
                                 state="readonly", width=width)
            combo.grid(row=1, column=col + 1, sticky="w", padx=(0, pad), pady=3)
            col += 2
        ttk.Label(frm_opt, text="Copies:").grid(row=1, column=col, sticky="w", padx=(0, 4), pady=3)
        self.sp_copies = tk.Spinbox(frm_opt, textvariable=self.var_copies, from_=1, to=99, width=5)
        self.sp_copies.grid(row=1, column=col + 1, sticky="w", pady=3)

        ttk.Label(frm_opt, text="Pages:").grid(row=2, column=0, sticky="w", padx=(0, 6), pady=3)
        self.ent_pages = ttk.Entry(frm_opt, textvariable=self.var_pages, width=48)
        self.ent_pages.grid(row=2, column=1, columnspan=4, sticky="ew", pady=3)
        ttk.Label(frm_opt, text="Color:").grid(row=2, column=5, sticky="w", padx=(10, 4), pady=3)
        ttk.Combobox(frm_opt, textvariable=self.var_color,
                     values=[COLOR_LABELS[mode] for mode in COLOR_MODES],
                     state="readonly", width=17).grid(row=2, column=6, sticky="w", pady=3)

        ttk.Button(frm_opt, text="Apply these options to ALL PDFs",
                   command=self._apply_to_all).grid(row=3, column=1, sticky="w", pady=(6, 0))
        ttk.Button(frm_opt, text="Reset options to defaults",
                   command=self._reset_option_widgets).grid(row=3, column=2, sticky="w",
                                                             padx=(8, 0), pady=(6, 0))
        ttk.Label(
            frm_opt,
            text=("Pages: empty = all  |  commas = separate jobs  |  'blank' = one blank sheet  |  "
                  "'5-' = page 5 to last.  Color: 'Grayscale' renders pages to gray at 300 dpi; "
                  "'Printer default' leaves the driver setting unchanged."),
            foreground="#555555",
        ).grid(row=4, column=0, columnspan=10, sticky="w", pady=(6, 0))

        for variable in (self.var_printer, self.var_paper, self.var_scale, self.var_duplex,
                         self.var_orient, self.var_copies, self.var_color, self.var_pages):
            variable.trace_add("write", self._on_options_changed)

        # ---- 3. Preview + 4. Log ----
        frm_mid = ttk.Frame(root)
        frm_mid.grid(row=2, column=0, sticky="nsew", padx=10, pady=4)
        frm_mid.columnconfigure(0, weight=1, minsize=380)
        frm_mid.columnconfigure(1, weight=1, minsize=380)
        frm_mid.rowconfigure(0, weight=1)

        frm_preview = ttk.LabelFrame(frm_mid, text="3   Preview (selected PDF)", padding=6)
        frm_preview.grid(row=0, column=0, sticky="nsew", padx=(0, 4))
        frm_preview.columnconfigure(0, weight=1)
        frm_preview.rowconfigure(1, weight=1)

        self.preview_label = ttk.Label(frm_preview, background="white", anchor=tk.CENTER,
                                       text="Select a PDF to preview")
        self.preview_label.grid(row=1, column=0, sticky="nsew")

        nav = ttk.Frame(frm_preview)
        nav.grid(row=2, column=0, sticky="ew", pady=(6, 0))
        ttk.Button(nav, text="Prev", command=lambda: self._preview_step(-1), width=6).pack(side=tk.LEFT)
        self.preview_info = ttk.Label(nav, text="", anchor=tk.CENTER, width=20)
        self.preview_info.pack(side=tk.LEFT, padx=6)
        ttk.Button(nav, text="Next", command=lambda: self._preview_step(1), width=6).pack(side=tk.LEFT)
        ttk.Button(nav, text="Open in SumatraPDF",
                   command=self._open_external).pack(side=tk.LEFT, padx=(12, 0))

        frm_log = ttk.LabelFrame(frm_mid, text="4   Print queue / log", padding=6)
        frm_log.grid(row=0, column=1, sticky="nsew", padx=(4, 0))
        frm_log.columnconfigure(0, weight=1)
        frm_log.rowconfigure(0, weight=1)
        self.log_text = scrolledtext.ScrolledText(frm_log, height=8, wrap=tk.WORD,
                                                  state=tk.DISABLED)
        self.log_text.grid(row=0, column=0, sticky="nsew")
        self.log_text.tag_config("OK", foreground="#1b5e20")
        self.log_text.tag_config("ERR", foreground="#c62828")
        self.log_text.tag_config("INFO", foreground="#222222")

        # ---- 5. Print button / status ----
        frm_bottom = ttk.Frame(root, padding=(10, 6))
        frm_bottom.grid(row=3, column=0, sticky="ew")
        frm_bottom.columnconfigure(1, weight=1)
        self.btn_print = ttk.Button(frm_bottom, text="PRINT selected PDF(s)",
                                    command=self._print_clicked)
        self.btn_print.grid(row=0, column=0, padx=(0, 12))
        ttk.Label(frm_bottom, textvariable=self.status_var, anchor=tk.W,
                  foreground="#333333").grid(row=0, column=1, sticky="ew")

    def _on_close(self) -> None:
        self._clear_preview()  # release the PDF file handle before exiting
        self.root.destroy()

    # ------------------------------------------------------------------------------------------
    # Logging (thread-safe: worker puts messages in a queue, GUI drains it)
    # ------------------------------------------------------------------------------------------
    def _log(self, message: str, level: str = "INFO") -> None:
        self.log_q.put((level, message))

    def _drain_log(self) -> None:
        try:
            while True:
                level, payload = self.log_q.get_nowait()
                if level == "DONE":
                    self.printing = False
                    self.btn_print.configure(state=tk.NORMAL)
                    queued, errors = payload
                    self.status_var.set(f"Last run: {queued} job(s) queued, {errors} error(s).")
                    summary_level = "ERR" if errors else "OK"
                    self._write_log(f"Finished: {queued} job(s) queued, {errors} error(s).",
                                    summary_level)
                else:
                    self._write_log(payload, level)
        except queue.Empty:
            pass
        self.root.after(100, self._drain_log)

    def _write_log(self, message: str, level: str) -> None:
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.insert(tk.END, message + "\n", level if level in ("OK", "ERR") else "INFO")
        self.log_text.see(tk.END)
        self.log_text.configure(state=tk.DISABLED)

    # ------------------------------------------------------------------------------------------
    # File list helpers
    # ------------------------------------------------------------------------------------------
    @staticmethod
    def _row_values(item: Dict[str, object]) -> Tuple[object, ...]:
        printer = str(item["printer"])
        color = str(item.get("color", "default"))
        return (
            "✓" if item["sel"] else "",
            Path(str(item["path"])).name,
            str(item["pages"]) if str(item["pages"]).strip() else "(all)",
            str(item["paper"]), str(item["scale"]), str(item["duplex"]),
            str(item["orient"]), str(item["copies"]),
            COLOR_LABELS.get(color, color),
            printer if printer else PRINTER_DEFAULT,
        )

    def _update_row(self, index: int) -> None:
        if 0 <= index < len(self.items) and self.tree.exists(str(index)):
            item = self.items[index]
            tags = ("missing",) if not Path(str(item["path"])).exists() else ()
            self.tree.item(str(index), values=self._row_values(item), tags=tags)

    def _rebuild_tree(self) -> None:
        self._clear_preview()
        for row in self.tree.get_children():
            self.tree.delete(row)
        for index, item in enumerate(self.items):
            tags = ("missing",) if not Path(str(item["path"])).exists() else ()
            self.tree.insert("", tk.END, iid=str(index), values=self._row_values(item), tags=tags)

    def _add_paths(self, raw_paths) -> None:
        seen = {str(Path(str(item["path"])).resolve()).lower() for item in self.items}
        added = 0

        def try_add(pdf: Path) -> None:
            nonlocal added
            key = str(pdf.resolve()).lower()
            if key in seen:
                return
            seen.add(key)
            item: Dict[str, object] = {"path": str(pdf), "sel": True}
            item.update(DEFAULTS)
            self.items.append(item)
            tags = ("missing",) if not pdf.exists() else ()
            self.tree.insert("", tk.END, iid=str(len(self.items) - 1),
                             values=self._row_values(item), tags=tags)
            added += 1

        for raw in raw_paths:
            path = Path(str(raw).strip().strip('"'))
            if not path.exists():
                continue
            if path.is_dir():
                try:
                    for pdf in sorted(path.rglob("*")):
                        if pdf.is_file() and pdf.suffix.lower() == ".pdf":
                            try_add(pdf)
                except Exception as exc:
                    self._log(f"Could not scan folder {path}: {exc}", "ERR")
            elif path.suffix.lower() == ".pdf":
                try_add(path)
        self._log(f"Added {added} PDF(s).", "OK" if added else "INFO")
        if added:
            self._sort_items()

    def _browse(self) -> None:
        files = filedialog.askopenfilenames(
            title="Select PDF files",
            filetypes=[("PDF files", "*.pdf"), ("All files", "*.*")],
        )
        if files:
            self._add_paths(files)

    def _remove_selected(self) -> None:
        if not self.tree.selection():
            return
        keep = [item for i, item in enumerate(self.items) if str(i) not in self.tree.selection()]
        self.items = keep
        self._rebuild_tree()
        self.path_label.configure(text="")

    def _clear_all(self) -> None:
        self.items.clear()
        self._rebuild_tree()
        self.path_label.configure(text="")

    # ------------------------------------------------------------------------------------------
    # Sorting
    # ------------------------------------------------------------------------------------------
    @staticmethod
    def _natural_key(text: str) -> List[Tuple[int, object]]:
        """'file2.pdf' sorts before 'file10.pdf' (numbers compared numerically)."""
        return [(1, int(part)) if part.isdigit() else (0, part.lower())
                for part in re.split(r"(\d+)", text)]

    def _sort_items(self) -> None:
        mode = self.var_sort.get()
        reverse = bool(self.var_desc.get())

        def key(index: int):
            path = Path(str(self.items[index]["path"]))
            if mode == "Name (natural)":
                return self._natural_key(path.name)
            if mode == "Name":
                return path.name.lower()
            if mode == "Full path":
                return str(path).lower()
            if mode == "Date modified":
                try:
                    return path.stat().st_mtime
                except OSError:
                    return 0.0
            if mode == "Size":
                try:
                    return path.stat().st_size
                except OSError:
                    return 0
            return path.name.lower()

        order = sorted(range(len(self.items)), key=key, reverse=reverse)
        self.items = [self.items[i] for i in order]
        self._rebuild_tree()

    def _toggle_sort(self) -> None:
        descending = not bool(self.var_desc.get())
        self.var_desc.set(descending)
        self.btn_desc.configure(text="Desc" if descending else "Asc")
        self._sort_items()

    # ------------------------------------------------------------------------------------------
    # Preview
    # ------------------------------------------------------------------------------------------
    def _clear_preview(self, text: str = "Select a PDF to preview") -> None:
        self.preview_label.configure(image="", text=text)
        self.preview_photo = None
        if self.preview_doc is not None:
            try:
                self.preview_doc.close()
            except Exception:
                pass
        self.preview_doc = None
        self.preview_path = None
        self.preview_page = 0
        self.preview_info.configure(text="")

    def _render_preview(self) -> None:
        if pdfium is None or ImageTk is None or Image is None:
            self.preview_info.configure(text="Preview needs PDFium + Pillow")
            return
        selection = self.tree.selection()
        if not selection:
            self._clear_preview()
            return
        try:
            pdf_path = Path(str(self.items[int(selection[0])]["path"]))
            if self.preview_doc is None or self.preview_path != pdf_path:
                if self.preview_doc is not None:
                    self.preview_doc.close()
                self.preview_doc = pdfium.PdfDocument(str(pdf_path))
                self.preview_doc.init_forms()
                self.preview_path = pdf_path
                self.preview_page = 0
            page_count = len(self.preview_doc)
            if page_count < 1:
                raise ValueError("PDF has no pages")
            self.preview_page = max(0, min(self.preview_page, page_count - 1))
            page = self.preview_doc[self.preview_page]
            try:
                zoom = min(1.5, 360.0 / max(page.get_size()[0], 1.0))
                image = page.render(scale=zoom).to_pil()
            finally:
                page.close()
            if image.mode != "RGB":
                image = image.convert("RGB")
            resample = getattr(Image, "LANCZOS", getattr(Image, "BICUBIC", 3))
            image.thumbnail((400, 500), resample)
            self.preview_photo = ImageTk.PhotoImage(image)
            self.preview_label.configure(image=self.preview_photo, text="")
            self.preview_info.configure(text=f"Page {self.preview_page + 1} / {page_count}")
        except Exception as exc:
            self._clear_preview(f"Preview unavailable: {exc}")

    def _preview_step(self, delta: int) -> None:
        if self.preview_doc is None:
            return
        self.preview_page += delta
        self._render_preview()

    def _open_external(self) -> None:
        selection = self.tree.selection()
        if not selection:
            return
        pdf = Path(str(self.items[int(selection[0])]["path"]))
        if not pdf.exists():
            return
        try:
            if self.sumatra:
                subprocess.Popen([str(self.sumatra), str(pdf)])
            else:  # pragma: no cover
                os.startfile(str(pdf))  # type: ignore[attr-defined]
        except Exception as exc:
            self._log(f"Could not open PDF externally: {exc}", "ERR")

    # ------------------------------------------------------------------------------------------
    # Events
    # ------------------------------------------------------------------------------------------
    def _on_drop(self, event) -> None:
        try:
            paths = self.root.tk.splitlist(event.data)  # handles {path with spaces}
        except Exception:
            paths = [event.data]
        self._add_paths(paths)

    def _on_tree_click(self, event):
        if self.tree.identify_region(event.x, event.y) != "cell":
            return
        if self.tree.identify_column(event.x) != "#1":  # the ✓ column
            return
        row = self.tree.identify_row(event.y)
        if not row:
            return
        index = int(row)
        self.items[index]["sel"] = not bool(self.items[index]["sel"])
        self._update_row(index)
        return "break"

    def _on_select(self, event=None) -> None:
        selection = self.tree.selection()
        if not selection:
            self.path_label.configure(text="")
            self._clear_preview()
            return
        try:
            index = int(selection[0])
        except ValueError:
            return
        item = self.items[index]
        self.path_label.configure(text=str(item["path"]))
        printer = str(item["printer"]) or PRINTER_DEFAULT
        color = str(item.get("color", "default"))
        self._loading = True
        self.var_pages.set(str(item["pages"]))
        self.var_paper.set(str(item["paper"]))
        self.var_scale.set(str(item["scale"]))
        self.var_duplex.set(str(item["duplex"]))
        self.var_orient.set(str(item["orient"]))
        self.var_copies.set(str(item["copies"]))
        self.var_color.set(COLOR_LABELS.get(color, COLOR_LABELS["default"]))
        self.var_printer.set(printer)
        self._loading = False
        self._render_preview()

    def _collect_options(self) -> Dict[str, str]:
        printer = self.var_printer.get().strip()
        if printer == PRINTER_DEFAULT:
            printer = ""
        color_label = self.var_color.get()
        color = next((mode for mode, label in COLOR_LABELS.items() if label == color_label), "default")
        return {
            "pages": self.var_pages.get().strip(),
            "paper": self.var_paper.get(),
            "scale": self.var_scale.get(),
            "duplex": self.var_duplex.get(),
            "orient": self.var_orient.get(),
            "copies": self.var_copies.get().strip() or "1",
            "color": color,
            "printer": printer,
        }

    def _on_options_changed(self, *args) -> None:
        if self._loading:
            return
        options = self._collect_options()
        for selected in self.tree.selection():
            index = int(selected)
            self.items[index].update(options)
            self._update_row(index)

    def _apply_to_all(self) -> None:
        options = self._collect_options()
        for item in self.items:
            item.update(options)
        self._rebuild_tree()
        self._log("Options applied to all PDFs in the list.", "OK")

    def _reset_option_widgets(self) -> None:
        self._loading = True
        self.var_pages.set(DEFAULTS["pages"])
        self.var_paper.set(DEFAULTS["paper"])
        self.var_scale.set(DEFAULTS["scale"])
        self.var_duplex.set(DEFAULTS["duplex"])
        self.var_orient.set(DEFAULTS["orient"])
        self.var_copies.set(DEFAULTS["copies"])
        self.var_color.set(COLOR_LABELS[DEFAULTS["color"]])
        self.var_printer.set(PRINTER_DEFAULT)
        self._loading = False

    # ------------------------------------------------------------------------------------------
    # Printing
    # ------------------------------------------------------------------------------------------
    def _print_clicked(self) -> None:
        if self.printing:
            return
        if not self.sumatra:
            messagebox.showerror("Print", "SumatraPDF.exe was not found next to this script.")
            return
        selected = [dict(item) for item in self.items if item["sel"]]
        if not selected:
            messagebox.showwarning("Print", "No PDFs selected. Tick the ✓ column for the PDFs to print.")
            return
        if not messagebox.askyesno(
            "Print",
            f"Queue {len(selected)} PDF(s) for printing?\n\nCheck the printer, paper and copies first.",
        ):
            return
        self.printing = True
        self.btn_print.configure(state=tk.DISABLED)
        self.status_var.set("Printing in progress...")
        worker = threading.Thread(target=self._print_worker, args=(selected,), daemon=True)
        worker.start()

    def _print_worker(self, jobs: List[Dict[str, object]]) -> None:
        queued = 0
        errors = 0
        try:
            with tempfile.TemporaryDirectory() as tmp_name:
                tmp_dir = Path(tmp_name)
                for job_index, item in enumerate(jobs):
                    pdf = Path(str(item["path"]))
                    if not pdf.exists():
                        self._log(f"ERROR - file not found: {pdf}", "ERR")
                        errors += 1
                        continue

                    printer_text = str(item["printer"]).strip()
                    printer = None if (not printer_text or printer_text == PRINTER_DEFAULT) else printer_text
                    try:
                        copies = max(1, min(99, int(str(item["copies"]).strip() or "1")))
                    except ValueError:
                        copies = 1

                    job = {
                        "paper_size": str(item["paper"]),
                        "scaling": str(item["scale"]),
                        "duplex": str(item["duplex"]),
                        "orientation": str(item["orient"]),
                    }
                    color_mode = str(item.get("color", "default")).lower()
                    pages_text = str(item["pages"]).strip()
                    ranges = [part.strip() for part in pages_text.split(",") if part.strip()] or [""]
                    color_label = COLOR_LABELS.get(color_mode, color_mode)

                    print_pdf = pdf
                    if color_mode == "grayscale":
                        try:
                            gray_pdf = tmp_dir / f"_gray_{job_index}.pdf"
                            _make_grayscale_pdf(pdf, gray_pdf)
                            print_pdf = gray_pdf
                            self._log(f"Converted {pdf.name} to grayscale ({GRAYSCALE_DPI} dpi).", "INFO")
                        except Exception as exc:
                            errors += 1
                            self._log(f"ERROR converting {pdf.name} to grayscale: {exc}", "ERR")
                            continue

                    for page_range in ranges:
                        target = printer or "<default printer>"
                        if page_range.lower() == "blank":
                            try:
                                engine._print_blank_token(self.sumatra, printer, job, tmp_dir)
                                queued += 1
                                self._log(f"Queued blank sheet -> {target}", "OK")
                            except Exception as exc:
                                errors += 1
                                self._log(f"ERROR printing blank sheet -> {target}: {exc}", "ERR")
                            continue

                        resolved = _expand_open_ended_ranges(page_range, pdf)
                        settings = engine._settings_string(resolved, job)
                        # Grayscale content must reach the printer in color mode, otherwise the
                        # driver can dither the gray pixels into pure black-and-white.
                        token = "color" if color_mode == "grayscale" else color_mode
                        if token in ("color", "monochrome"):
                            settings = f"{settings},{token}" if settings else token
                        try:
                            _print_with_copies(self.sumatra, print_pdf, printer, settings, copies)
                            queued += 1
                            label = resolved.strip() or "all"
                            self._log(
                                f"Queued {pdf.name} | pages={label} | paper={job['paper_size']} "
                                f"| scale={job['scaling']} | duplex={job['duplex']} "
                                f"| orientation={job['orientation']} | color={color_label} "
                                f"| copies={copies} (one job) -> {target}",
                                "OK",
                            )
                        except Exception as exc:
                            errors += 1
                            self._log(f"ERROR printing {pdf.name} (pages='{page_range}') -> {target}: {exc}",
                                      "ERR")
        except Exception as exc:  # pragma: no cover
            errors += 1
            self._log(f"Unexpected print error: {exc}", "ERR")
        finally:
            self.log_q.put(("DONE", (queued, errors)))


def main() -> None:
    root = TkinterDnD.Tk() if _DND_OK else tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
