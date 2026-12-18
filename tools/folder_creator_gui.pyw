"""
Batch Folder Creator GUI (Enhanced)
====================================

A modern desktop application that loads CSV / TSV / TXT delimited files
(including files with a title / comment block before the table header),
lets you edit the data (add / edit / delete rows), and creates multiple
folders based on any combination of columns plus a custom prefix, suffix
and linkage word.

Features
--------
• Drag-and-drop a file onto the window (tkinterdnd2)
• Auto-detects the table header even when a title/comment block precedes it
• Full data editor: add, edit, delete rows in the loaded table
• Dark mode, light mode, and "follow system theme" (sv-ttk + Windows detection)
• Prefix / suffix / linkage-word folder name builder
• Duplicate-safe folder creation (appends 1, 2, … to colliding names)
• Illegal characters in folder names are sanitized automatically
• Save / load project configuration (JSON)
• Export generated folder list to CSV / TXT
• Open destination folder in Explorer

Requirements
------------
pip install tkinterdnd2 sv-ttk

Usage
-----
    python folder_creator_gui.pyw
"""


# --- Release layout: make the sibling workbench/ package importable ---
import os as _os, sys as _sys
_RELEASE_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _RELEASE_ROOT not in _sys.path:
    _sys.path.insert(0, _RELEASE_ROOT)

import csv
import json
import os
import re
import sys
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog

from workbench.core.output_guards import (
    NoOutputError, reject_output_collisions, require_nonempty)

# ---------------------------------------------------------------------------
# Optional dependencies
# ---------------------------------------------------------------------------

try:
    from tkinterdnd2 import TkinterDnD, DND_FILES
    HAS_DND = True
except ImportError:  # pragma: no cover - depends on user environment
    TkinterDnD = None
    DND_FILES = None
    HAS_DND = False

try:
    import sv_ttk
    HAS_SV_TTK = True
except ImportError:  # pragma: no cover - depends on user environment
    sv_ttk = None
    HAS_SV_TTK = False


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

APP_TITLE = "Batch Folder Creator"
DEFAULT_DELIMITERS = [",", "\t", ";", "|", " "]
MAX_PREVIEW_ROWS = 200
CONFIG_FILE = "batch_folder_creator_config.json"

# Characters illegal in Windows folder names.
ILLEGAL_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
}

HEADER_SCAN_LIMIT = 40


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def sanitize_folder_name(name: str, replacement: str = "_") -> str:
    """Return a folder-name-safe version of *name*.

    An empty or illegal-only name sanitises to "" - never to a
    placeholder "folder" - so the caller can skip-and-report that
    row instead of silently creating `folder`, `folder (1)`, ...
    """
    if name is None:
        return ""
    # Illegal-only content (e.g. "***", "///", "...") has no name in it.
    if not ILLEGAL_CHARS_RE.sub("", str(name)).strip(" ."):
        return ""
    safe = ILLEGAL_CHARS_RE.sub(replacement, str(name))
    safe = safe.strip(" .")
    if not safe.strip("_ ."):
        return ""
    base = safe.split(".")[0].upper()
    if base in RESERVED_NAMES:
        safe = safe + "_folder"
    return safe


def _validate_template(format_template, selected_count):
    """Validate a custom format template before any folder is made.

    Rejects blank templates, invalid format syntax, named/attribute/
    index fields, out-of-range column references and literal-only
    templates (which would mint the same name for every row).
    """
    import string as _string
    if format_template is None:
        return None
    template = str(format_template)
    if not template.strip():
        raise NoOutputError(
            "The custom format template is blank. Enter a template "
            "such as {0} {1}, or turn custom format off.")
    try:
        parsed = list(_string.Formatter().parse(template))
    except Exception as exc:
        raise NoOutputError(
            "The custom format template %r is invalid: %s"
            % (template, exc))
    fields = [field for _lit, field, _spec, _conv in parsed
              if field is not None]
    if not fields:
        raise NoOutputError(
            "The custom format template %r contains no column "
            "placeholder such as {0}; every row would get the same "
            "folder name." % template)
    for field in fields:
        if not field.isdigit():
            raise NoOutputError(
                "The custom format template %r uses {%s}; only plain "
                "column numbers such as {0}, {1} are supported."
                % (template, field))
        if int(field) >= selected_count:
            raise NoOutputError(
                "The custom format template %r refers to column {%s} "
                "but only %d column(s) are selected."
                % (template, field, selected_count))
    return template


def build_folder_plan(rows, headers, selected_columns, prefix, suffix,
                      linkage, existing_names=None, format_template=None):
    """Compute the folder plan without touching the filesystem.

    Returns a dict: ``names`` (valid, unique, non-existing folder
    names in row order), ``skipped_empty`` [(row_number, reason)],
    ``partial_empty`` [row_number] (some selected cells blank but a
    real name remains).  Instruction defects raise NoOutputError
    listing the names: no rows, no/unknown/duplicate selected
    columns, invalid template, duplicate planned names (case-folded),
    names already present in the destination (re-run into an
    existing tree is refused, never minted as ``x (1)``), and names
    over the 255-byte component limit.
    """
    require_nonempty(rows, "create folders from: the data")
    require_nonempty(selected_columns,
                     "create folders from: the selected columns")
    headers = list(headers or [])
    col_indexes = []
    for col in selected_columns:
        matches = [i for i, h in enumerate(headers) if h == col]
        if not matches:
            raise NoOutputError(
                "Selected column %r is not in the loaded data "
                "(columns: %s)." % (col, ", ".join(headers) or "none"))
        if len(matches) > 1:
            raise NoOutputError(
                "Column %r appears %d times in the header; folder "
                "names from it would be ambiguous. Rename the "
                "duplicate headers in the source file."
                % (col, len(matches)))
        col_indexes.append(matches[0])
    template = _validate_template(format_template, len(col_indexes))

    names = []
    skipped_empty = []
    partial_empty = []
    seen = {}
    duplicates = []
    for row_number, row in enumerate(rows, start=1):
        parts = [str(row[idx]) if idx < len(row) and row[idx] is not None
                 else "" for idx in col_indexes]
        if template:
            base = template.format(*parts)
        else:
            base = linkage.join(parts)
        if prefix:
            base = prefix + base
        if suffix:
            base = base + suffix
        safe = sanitize_folder_name(base)
        if not safe:
            skipped_empty.append(
                (row_number,
                 "selected cells are empty or illegal-only"))
            continue
        if any(not part.strip() for part in parts):
            partial_empty.append(row_number)
        if len(safe.encode("utf-8")) > 255:
            raise NoOutputError(
                "Folder name for row %d is %d bytes, over the "
                "255-byte limit: %r... Shorten the selected cells, "
                "prefix or suffix."
                % (row_number, len(safe.encode("utf-8")), safe[:60]))
        key = safe.casefold()
        if key in seen:
            duplicates.append((safe, seen[key], row_number))
            continue
        seen[key] = row_number
        names.append(safe)
    if duplicates:
        raise NoOutputError(
            "Duplicate folder name(s) - nothing was created:\n- "
            + "\n- ".join(
                "%r (rows %d and %d)" % (name, first, again)
                for name, first, again in duplicates)
            + "\nMake the selected columns produce unique names; "
              "duplicates are not numbered automatically.")
    if existing_names:
        existing = {}
        for name in existing_names:
            existing.setdefault(str(name).casefold(), str(name))
        clashes = [name for name in names if name.casefold() in existing]
        if clashes:
            raise NoOutputError(
                "These folder(s) already exist in the destination - "
                "nothing was created:\n- "
                + "\n- ".join(repr(existing[name.casefold()])
                              for name in clashes)
                + "\nRe-running into an existing tree is refused so "
                  "numbered copies are not minted. Choose an empty "
                  "destination or remove the existing folder(s).")
    return {"names": names, "skipped_empty": skipped_empty,
            "partial_empty": partial_empty}


def detect_delimiter(sample_text: str) -> str:
    """
    Guess the delimiter by scoring each candidate on *consistency* of
    column counts across the non-empty lines.  The first line is skipped
    because it is usually a title/comment line, not a table header.
    """
    lines = [ln for ln in sample_text.splitlines() if ln.strip()]
    if not lines:
        return ","

    detection_lines = lines[1:] if len(lines) >= 3 else lines

    from collections import Counter

    best_delim = ","
    best_score = -1.0

    for d in DEFAULT_DELIMITERS:
        counts = [
            len([c for c in ln.split(d) if c.strip()]) for ln in detection_lines
        ]
        if not counts:
            continue
        common_count, _ = Counter(counts).most_common(1)[0]
        # A delimiter that splits every line into a single column is not a
        # real table delimiter.
        if common_count <= 1:
            continue
        # Consistency: fraction of lines whose column count equals the
        # dominant count or is one less (allows missing trailing fields).
        consistent = sum(1 for c in counts if c >= common_count - 1)
        consistency = consistent / len(detection_lines)  # 0.0 .. 1.0

        # Consistency is the dominant factor (x100).  Among equally
        # consistent delimiters, prefer the one producing more columns.
        score = consistency * 100.0
        score += common_count * 10.0

        if score > best_score:
            best_score = score
            best_delim = d

    return best_delim


def auto_detect_header_index(lines, delimiter):
    """
    Scan the leading lines of a file and return the index of the line that
    looks most like a table header. This handles files that start with a
    title / comment block before the actual column headers.
    """
    best_idx = 0
    best_score = -1

    for i, line in enumerate(lines[:HEADER_SCAN_LIMIT]):
        stripped = line.strip()
        if not stripped:
            continue
        cells = [c.strip() for c in stripped.split(delimiter)]
        non_empty = [c for c in cells if c]

        score = len(non_empty)
        if len(non_empty) > 1:
            score += 5
        if len(non_empty) == 1 and len(non_empty[0]) > 30:
            score -= 10
        if i > 0 and len(non_empty) > 1:
            score += 2

        if score > best_score:
            best_score = score
            best_idx = i

    return best_idx


def read_delimited_file(path, skip_lines=0, delimiter=None):
    """
    Read a delimited text file and return (headers, rows, delimiter).

    Leading title/comment lines before the table header are skipped either
    by *skip_lines* or by auto-detecting the header row.
    """
    with open(path, "r", encoding="utf-8-sig", newline="") as fh:
        raw_lines = fh.readlines()

    working_lines = raw_lines[skip_lines:]

    sample = "".join(working_lines[:5])
    if delimiter is None:
        delimiter = detect_delimiter(sample)

    if skip_lines == 0:
        detected = auto_detect_header_index(working_lines, delimiter)
        working_lines = working_lines[detected:]

    reader = csv.reader(working_lines, delimiter=delimiter)

    headers = []
    rows = []
    for row in reader:
        if not row or all(cell.strip() == "" for cell in row):
            continue
        if not headers:
            headers = [cell.strip() for cell in row]
        else:
            rows.append(row)

    return headers, rows, delimiter


def build_folder_names(rows, headers, selected_columns, prefix, suffix,
                       linkage, existing_names=None, format_template=None):
    """Build the folder-name list, or raise NoOutputError.

    Thin wrapper over build_folder_plan for callers that only need
    the names.  Empty rows are skipped (never named `folder`);
    duplicates and already-existing names raise listing them.
    """
    plan = build_folder_plan(rows, headers, selected_columns, prefix,
                             suffix, linkage,
                             existing_names=existing_names,
                             format_template=format_template)
    return plan["names"]


# ---------------------------------------------------------------------------
# Theme / system detection
# ---------------------------------------------------------------------------

def detect_windows_theme():
    """Return 'light' or 'dark' based on Windows personalization setting."""
    if sys.platform != "win32":
        return "light"
    try:
        import winreg
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        )
        value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
        winreg.CloseKey(key)
        return "light" if value == 1 else "dark"
    except Exception:  # pragma: no cover
        return "light"


# ---------------------------------------------------------------------------
# Row editor dialog
# ---------------------------------------------------------------------------

class RowEditorDialog(simpledialog.Dialog):
    """Dialog to add or edit a single data row."""

    def __init__(self, parent, title, headers, values=None):
        self.headers = headers
        self.values = list(values) if values else [""] * len(headers)
        self.result = None
        super().__init__(parent, title)

    def body(self, master):
        self.entries = []
        for i, col in enumerate(self.headers):
            ttk.Label(master, text=col + ":").grid(
                row=i, column=0, sticky=tk.W, padx=8, pady=5
            )
            ent = ttk.Entry(master, width=40)
            ent.grid(row=i, column=1, sticky=tk.EW, padx=8, pady=5)
            ent.insert(0, self.values[i] if i < len(self.values) else "")
            self.entries.append(ent)
        master.columnconfigure(1, weight=1)
        return self.entries[0]

    def apply(self):
        self.result = [ent.get() for ent in self.entries]


# ---------------------------------------------------------------------------
# Main application
# ---------------------------------------------------------------------------

class FolderCreatorApp:
    def __init__(self, root):
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("1100x760")
        self.root.minsize(850, 600)

        # Data state
        self.headers = []
        self.rows = []          # list of lists (each inner list = one row)
        self.delimiter = ","
        self.file_path = ""
        self.destination_dir = ""
        self.skip_lines = 0

        # UI variables
        self.file_var = tk.StringVar()
        self.delimiter_var = tk.StringVar(value="Auto-detect")
        self.prefix_var = tk.StringVar()
        self.suffix_var = tk.StringVar()
        self.linkage_var = tk.StringVar(value=" ")
        self.dest_var = tk.StringVar()
        self.theme_var = tk.StringVar(value="system")
        self.skip_lines_var = tk.IntVar(value=0)
        self.preset_var = tk.StringVar(value="Custom")
        self.use_template_var = tk.BooleanVar(value=False)
        self.template_var = tk.StringVar(value="{0} {1} ({2})")

        self._build_ui()
        self._setup_drag_drop()
        self._load_config()
        self._on_custom_format_toggle()

        # Status bar (must be created before _apply_theme references it)
        self.status_var = tk.StringVar(
            value="Ready - drag a file onto the window or click Browse"
        )
        status_bar = ttk.Label(
            self.root, textvariable=self.status_var,
            relief=tk.SUNKEN, anchor=tk.W
        )
        status_bar.pack(fill=tk.X, side=tk.BOTTOM)

        self._apply_theme()
        if getattr(self, "_config_load_error", None):
            self.status_var.set(self._config_load_error)

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self):
        notebook = ttk.Notebook(self.root)
        notebook.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        self.tab_load = ttk.Frame(notebook)
        self.tab_config = ttk.Frame(notebook)
        self.tab_preview = ttk.Frame(notebook)

        notebook.add(self.tab_load, text="1. Load & Edit Data")
        notebook.add(self.tab_config, text="2. Configure Names")
        notebook.add(self.tab_preview, text="3. Preview & Create")

        self._build_load_tab()
        self._build_config_tab()
        self._build_preview_tab()

        # Theme selector bar (above notebook)
        theme_bar = ttk.Frame(self.root)
        theme_bar.pack(fill=tk.X, padx=10, pady=(0, 5), before=notebook)

        ttk.Label(theme_bar, text="Theme:").pack(side=tk.LEFT, padx=(8, 4))
        self.theme_combo = ttk.Combobox(
            theme_bar, textvariable=self.theme_var,
            values=["system", "light", "dark"],
            state="readonly", width=10,
        )
        self.theme_combo.pack(side=tk.LEFT, padx=(0, 8))
        self.theme_combo.bind("<<ComboboxSelected>>", lambda e: self._apply_theme())

        # Drag-and-drop hint
        self.drop_hint = ttk.Label(
            self.root,
            text="📁 Drag a CSV / TSV / TXT file here to load it",
            anchor=tk.CENTER,
            font=("TkDefaultFont", 10, "italic"),
        )
        self.drop_hint.pack(fill=tk.X, padx=10, pady=(0, 8))

    # ----- Tab 1: Load & edit data -----------------------------------

    def _build_load_tab(self):
        frame = self.tab_load
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(3, weight=1)

        # --- Drag & drop zone ---
        drop_frame = ttk.LabelFrame(frame, text="Drag & Drop / Open File")
        drop_frame.grid(row=0, column=0, columnspan=3, sticky=tk.EW,
                        padx=8, pady=6)
        drop_frame.columnconfigure(0, weight=1)

        self.drop_zone = tk.Label(
            drop_frame,
            text="Drop a file here\nor click Browse…",
            relief=tk.RIDGE, borderwidth=2,
            bg="#f0f0f0", fg="#555555",
            font=("TkDefaultFont", 11),
            cursor="hand2",
            height=3,
        )
        self.drop_zone.pack(fill=tk.X, padx=10, pady=8)
        self.drop_zone.bind("<Button-1>", lambda e: self._browse_file())

        # File path entry
        ttk.Label(frame, text="File:").grid(
            row=1, column=0, sticky=tk.W, padx=8, pady=5
        )
        file_entry = ttk.Entry(frame, textvariable=self.file_var)
        file_entry.grid(row=1, column=1, sticky=tk.EW, padx=8, pady=5)
        ttk.Button(frame, text="Browse…", command=self._browse_file).grid(
            row=1, column=2, padx=8, pady=5
        )

        # Delimiter / skip options
        opt_frame = ttk.Frame(frame)
        opt_frame.grid(row=2, column=0, columnspan=3, sticky=tk.EW,
                       padx=8, pady=5)

        ttk.Label(opt_frame, text="Delimiter:").pack(side=tk.LEFT, padx=(8, 4))
        delimiter_combo = ttk.Combobox(
            opt_frame, textvariable=self.delimiter_var,
            values=["Auto-detect", ", (Comma)", "\\t (Tab)", "; (Semicolon)", "| (Pipe)"],
            state="readonly", width=18,
        )
        delimiter_combo.pack(side=tk.LEFT, padx=(0, 12))

        ttk.Label(opt_frame, text="Skip lines before header:").pack(
            side=tk.LEFT, padx=(16, 4)
        )
        ttk.Spinbox(
            opt_frame, from_=0, to=100, textvariable=self.skip_lines_var,
            width=5,
        ).pack(side=tk.LEFT)
        ttk.Label(
            opt_frame, text="  (0 = auto-detect)",
            font=("TkDefaultFont", 8, "italic"),
        ).pack(side=tk.LEFT, padx=(4, 0))

        ttk.Button(opt_frame, text="Reload", command=self._load_file).pack(
            side=tk.LEFT, padx=(16, 8)
        )

        # --- Data grid ---
        grid_frame = ttk.LabelFrame(frame, text="Data Editor")
        grid_frame.grid(row=3, column=0, columnspan=3, sticky=tk.NSEW,
                        padx=8, pady=6)
        grid_frame.columnconfigure(0, weight=1)
        grid_frame.rowconfigure(0, weight=1)

        self.data_tree = ttk.Treeview(grid_frame, show="headings")
        self.data_tree.grid(row=0, column=0, sticky=tk.NSEW)

        grid_vscroll = ttk.Scrollbar(
            grid_frame, orient=tk.VERTICAL, command=self.data_tree.yview
        )
        grid_vscroll.grid(row=0, column=1, sticky=tk.NS)
        self.data_tree.configure(yscrollcommand=grid_vscroll.set)

        grid_hscroll = ttk.Scrollbar(
            grid_frame, orient=tk.HORIZONTAL, command=self.data_tree.xview
        )
        grid_hscroll.grid(row=1, column=0, sticky=tk.EW)
        self.data_tree.configure(xscrollcommand=grid_hscroll.set)

        # --- Row action buttons ---
        btn_frame = ttk.Frame(frame)
        btn_frame.grid(row=4, column=0, columnspan=3, sticky=tk.EW,
                       padx=8, pady=6)

        ttk.Button(btn_frame, text="Add Row", command=self._add_row).pack(
            side=tk.LEFT, padx=4
        )
        ttk.Button(btn_frame, text="Edit Row", command=self._edit_row).pack(
            side=tk.LEFT, padx=4
        )
        ttk.Button(btn_frame, text="Delete Row", command=self._delete_row).pack(
            side=tk.LEFT, padx=4
        )
        ttk.Button(btn_frame, text="Refresh Grid", command=self._refresh_grid).pack(
            side=tk.LEFT, padx=4
        )
        ttk.Button(btn_frame, text="Clear All Data", command=self._clear_all_data).pack(
            side=tk.LEFT, padx=4
        )

        # --- File info & columns ---
        info_frame = ttk.LabelFrame(frame, text="File Information & Columns")
        info_frame.grid(row=5, column=0, columnspan=3, sticky=tk.EW,
                        padx=8, pady=6)
        info_frame.columnconfigure(1, weight=1)
        info_frame.columnconfigure(3, weight=1)

        self.info_labels = {}
        info_items = [
            ("Detected delimiter", 0, 0),
            ("Header row", 1, 0),
            ("Columns", 0, 2),
            ("Data rows", 1, 2),
        ]
        for label, r, c in info_items:
            ttk.Label(info_frame, text=label + ":").grid(
                row=r, column=c, sticky=tk.W, padx=8, pady=3
            )
            var = tk.StringVar(value="-")
            ttk.Label(
                info_frame, textvariable=var,
                font=("TkDefaultFont", 9, "bold"),
            ).grid(row=r, column=c + 1, sticky=tk.W, padx=8, pady=3)
            self.info_labels[label] = var

        cols_frame = ttk.LabelFrame(frame, text="Detected Columns")
        cols_frame.grid(row=6, column=0, columnspan=3, sticky=tk.NSEW,
                        padx=8, pady=6)
        cols_frame.columnconfigure(0, weight=1)
        cols_frame.rowconfigure(0, weight=1)

        self.columns_listbox = tk.Listbox(
            cols_frame, selectmode=tk.EXTENDED, height=6, exportselection=False,
        )
        self.columns_listbox.grid(row=0, column=0, sticky=tk.NSEW,
                                  padx=6, pady=6)
        cols_scroll = ttk.Scrollbar(
            cols_frame, orient=tk.VERTICAL, command=self.columns_listbox.yview
        )
        cols_scroll.grid(row=0, column=1, sticky=tk.NS)
        self.columns_listbox.configure(yscrollcommand=cols_scroll.set)

        frame.rowconfigure(3, weight=1)
        frame.rowconfigure(6, weight=1)

    # ----- Tab 2: Configure names ------------------------------------

    def _build_config_tab(self):
        frame = self.tab_config
        frame.columnconfigure(1, weight=1)

        # Preset dropdown
        preset_frame = ttk.Frame(frame)
        preset_frame.grid(row=0, column=0, columnspan=3, sticky=tk.EW,
                          padx=8, pady=6)
        ttk.Label(preset_frame, text="Preset:").pack(side=tk.LEFT, padx=(8, 4))
        self.preset_var = tk.StringVar(value="Custom")
        preset_combo = ttk.Combobox(
            preset_frame, textvariable=self.preset_var,
            values=[
                "Custom",
                "Space separated (prefix + name + suffix)",
                "Underscore (prefix_name_suffix)",
                "Dash (prefix-name-suffix)",
                "ID_ prefix",
                "Parenthesized ( name )",
                "Bracketed [ name ]",
            ],
            state="readonly", width=34,
        )
        preset_combo.pack(side=tk.LEFT, padx=(0, 8))
        preset_combo.bind("<<ComboboxSelected>>", self._apply_preset)

        # Column selection (multi-column mode)
        self.col_frame = ttk.LabelFrame(frame, text="Columns to include in folder names")
        self.col_frame.grid(row=1, column=0, columnspan=3, sticky=tk.NSEW,
                            padx=8, pady=6)
        self.col_frame.columnconfigure(0, weight=1)
        self.col_frame.rowconfigure(0, weight=1)

        self.config_columns_listbox = tk.Listbox(
            self.col_frame, selectmode=tk.EXTENDED, height=6, exportselection=False,
        )
        self.config_columns_listbox.grid(row=0, column=0, sticky=tk.NSEW,
                                         padx=6, pady=6)
        cfg_scroll = ttk.Scrollbar(
            self.col_frame, orient=tk.VERTICAL,
            command=self.config_columns_listbox.yview,
        )
        cfg_scroll.grid(row=0, column=1, sticky=tk.NS)
        self.config_columns_listbox.configure(yscrollcommand=cfg_scroll.set)

        col_btns = ttk.Frame(self.col_frame)
        col_btns.grid(row=1, column=0, columnspan=2, pady=4)
        ttk.Button(col_btns, text="Select All",
                   command=self._select_all_columns).pack(side=tk.LEFT, padx=3)
        ttk.Button(col_btns, text="Select None",
                   command=self._select_none_columns).pack(side=tk.LEFT, padx=3)

        # Name parts
        opts_frame = ttk.LabelFrame(frame, text="Name parts")
        opts_frame.grid(row=2, column=0, columnspan=3, sticky=tk.EW,
                        padx=8, pady=6)
        opts_frame.columnconfigure(1, weight=1)
        opts_frame.columnconfigure(3, weight=1)

        self.prefix_label = ttk.Label(opts_frame, text="Prefix:")
        self.prefix_label.grid(
            row=0, column=0, sticky=tk.W, padx=8, pady=6
        )
        self.prefix_entry = ttk.Entry(opts_frame, textvariable=self.prefix_var)
        self.prefix_entry.grid(
            row=0, column=1, sticky=tk.EW, padx=8, pady=6
        )

        self.linkage_label = ttk.Label(opts_frame, text="Linkage word:")
        self.linkage_label.grid(
            row=0, column=2, sticky=tk.W, padx=8, pady=6
        )
        self.linkage_entry = ttk.Entry(opts_frame, textvariable=self.linkage_var)
        self.linkage_entry.grid(
            row=0, column=3, sticky=tk.EW, padx=8, pady=6
        )

        self.suffix_label = ttk.Label(opts_frame, text="Suffix:")
        self.suffix_label.grid(
            row=1, column=0, sticky=tk.W, padx=8, pady=6
        )
        self.suffix_entry = ttk.Entry(opts_frame, textvariable=self.suffix_var)
        self.suffix_entry.grid(
            row=1, column=1, sticky=tk.EW, padx=8, pady=6
        )

        # Custom format
        self.use_template_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            opts_frame, text="Use custom format:",
            variable=self.use_template_var,
            command=self._on_custom_format_toggle,
        ).grid(row=2, column=0, sticky=tk.W, padx=8, pady=6)
        self.template_var = tk.StringVar(value="{0} {1} ({2})")
        self.template_entry = ttk.Entry(
            opts_frame, textvariable=self.template_var, width=40,
        )
        self.template_entry.grid(
            row=2, column=1, columnspan=3, sticky=tk.EW, padx=8, pady=6
        )
        ttk.Label(
            opts_frame,
            text="{0}, {1}, {2} = selected columns in order.  Example: {0} {1} ({2})",
            font=("TkDefaultFont", 8, "italic"),
        ).grid(row=3, column=0, columnspan=4, sticky=tk.W, padx=8, pady=(0, 6))

        ttk.Label(
            opts_frame,
            text="Example: prefix='CUST_', linkage=' - ', suffix='_2026'",
            font=("TkDefaultFont", 8, "italic"),
        ).grid(row=4, column=0, columnspan=4, sticky=tk.W, padx=8,
               pady=(0, 6))

        # Destination
        dest_frame = ttk.LabelFrame(frame, text="Destination")
        dest_frame.grid(row=3, column=0, columnspan=3, sticky=tk.EW,
                        padx=8, pady=6)
        dest_frame.columnconfigure(1, weight=1)

        ttk.Label(dest_frame, text="Create folders in:").grid(
            row=0, column=0, sticky=tk.W, padx=8, pady=6
        )
        ttk.Entry(dest_frame, textvariable=self.dest_var).grid(
            row=0, column=1, sticky=tk.EW, padx=8, pady=6
        )
        ttk.Button(dest_frame, text="Browse…",
                   command=self._browse_destination).grid(
            row=0, column=2, padx=8, pady=6
        )
        ttk.Button(dest_frame, text="Open in Explorer",
                   command=self._open_destination).grid(
            row=1, column=1, sticky=tk.W, padx=8, pady=(0, 6)
        )

        frame.rowconfigure(2, weight=1)

    def _on_custom_format_toggle(self):
        """When custom format is enabled, clear and disable prefix/suffix/linkage."""
        enabled = self.use_template_var.get()
        widgets = [
            self.prefix_label, self.prefix_entry,
            self.suffix_label, self.suffix_entry,
            self.linkage_label, self.linkage_entry,
        ]
        state = tk.DISABLED if enabled else tk.NORMAL
        for w in widgets:
            w.configure(state=state)
        if enabled:
            # Clear the values so they cannot affect the name.
            self.prefix_var.set("")
            self.suffix_var.set("")
            self.linkage_var.set("")

    def _apply_preset(self, event=None):
        """Apply a naming preset (turns off custom format)."""
        preset = self.preset_var.get()
        if preset == "Custom":
            self.status_var.set("Custom naming: edit prefix, linkage and suffix directly.")
            return
        # Selecting a preset means using prefix/suffix/linkage, so disable
        # custom format mode first - then still apply the preset values
        # (the old elif chain skipped them when a template was enabled,
        # while the status claimed the preset was applied).
        if self.use_template_var.get():
            self.use_template_var.set(False)
            self._on_custom_format_toggle()
        values = {
            "Space separated (prefix + name + suffix)": ("", " ", ""),
            "Underscore (prefix_name_suffix)": ("", "_", ""),
            "Dash (prefix-name-suffix)": ("", "-", ""),
            "ID_ prefix": ("ID_", " ", ""),
            "Parenthesized ( name )": ("(", " ", ")"),
            "Bracketed [ name ]": ("[", " ", "]"),
        }
        if preset not in values:
            self.status_var.set("Unknown preset %r; nothing was changed." % preset)
            messagebox.showwarning(
                "Unknown preset",
                "Preset %r is not recognised; naming was not changed." % preset)
            return
        prefix, linkage, suffix = values[preset]
        self.prefix_var.set(prefix)
        self.linkage_var.set(linkage)
        self.suffix_var.set(suffix)
        self.status_var.set(f"Applied preset: {preset}")

    # ----- Tab 3: Preview & create -----------------------------------

    def _build_preview_tab(self):
        frame = self.tab_preview
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)

        tree_frame = ttk.Frame(frame)
        tree_frame.grid(row=0, column=0, sticky=tk.NSEW, padx=8, pady=6)
        tree_frame.columnconfigure(0, weight=1)
        tree_frame.rowconfigure(0, weight=1)

        columns = ("#", "Folder name")
        self.preview_tree = ttk.Treeview(
            tree_frame, columns=columns, show="headings"
        )
        self.preview_tree.heading("#", text="#")
        self.preview_tree.heading("Folder name", text="Folder name")
        self.preview_tree.column("#", width=60, anchor=tk.CENTER)
        self.preview_tree.column("Folder name", width=600, anchor=tk.W)
        self.preview_tree.grid(row=0, column=0, sticky=tk.NSEW)

        tree_scroll = ttk.Scrollbar(
            tree_frame, orient=tk.VERTICAL, command=self.preview_tree.yview
        )
        tree_scroll.grid(row=0, column=1, sticky=tk.NS)
        self.preview_tree.configure(yscrollcommand=tree_scroll.set)

        self.preview_var = tk.StringVar(value="Preview will appear here")
        ttk.Label(frame, textvariable=self.preview_var).grid(
            row=1, column=0, sticky=tk.W, padx=8, pady=(0, 6)
        )

        action_frame = ttk.Frame(frame)
        action_frame.grid(row=2, column=0, sticky=tk.E, padx=8, pady=6)

        ttk.Button(action_frame, text="Refresh Preview",
                   command=self._refresh_preview).pack(side=tk.RIGHT, padx=4)
        ttk.Button(action_frame, text="Export List…",
                   command=self._export_folder_list).pack(side=tk.RIGHT, padx=4)
        ttk.Button(action_frame, text="Create Folders",
                   command=self._create_folders).pack(side=tk.RIGHT, padx=4)

    # ------------------------------------------------------------------
    # Drag & drop
    # ------------------------------------------------------------------

    def _setup_drag_drop(self):
        if not HAS_DND:
            self.drop_zone.configure(
                text="Drag & drop not available\n(install tkinterdnd2)\nor click Browse…",
                fg="#888888",
            )
            self.drop_hint.configure(
                text="Drag & drop not available (install tkinterdnd2)"
            )
            return

        self.root.drop_target_register(DND_FILES)
        self.root.dnd_bind("<<Drop>>", self._on_drop)

        self.drop_zone.drop_target_register(DND_FILES)
        self.drop_zone.dnd_bind("<<Drop>>", self._on_drop)
        self.drop_zone.dnd_bind("<<DragEnter>>", self._on_drag_enter)
        self.drop_zone.dnd_bind("<<DragLeave>>", self._on_drag_leave)

    def _on_drop(self, event):
        path = event.data.strip("{}")
        if os.path.isfile(path):
            self.file_var.set(path)
            self._load_file()
        return event.action

    def _on_drag_enter(self, event):
        self.drop_zone.configure(bg="#e0e0e0")
        return event.action

    def _on_drag_leave(self, event):
        self.drop_zone.configure(bg="#f0f0f0")
        return event.action

    # ------------------------------------------------------------------
    # Theme
    # ------------------------------------------------------------------

    def _apply_theme(self):
        mode = self.theme_var.get()
        if HAS_SV_TTK:
            if mode == "system":
                detected = detect_windows_theme()
                sv_ttk.set_theme(detected)
            else:
                sv_ttk.set_theme(mode)
        else:
            self._apply_manual_theme(mode)
        self.status_var.set(f"Theme set to: {mode}")

    def _apply_manual_theme(self, mode):
        bg = "#2b2b2b" if mode == "dark" else "#fafafa"
        fg = "#ffffff" if mode == "dark" else "#000000"
        select_bg = "#3e3e3e" if mode == "dark" else "#e8e8e8"

        self.root.configure(bg=bg)
        style = ttk.Style()
        style.configure("TFrame", background=bg)
        style.configure("TLabel", background=bg, foreground=fg)
        style.configure("TEntry", fieldbackground=select_bg, foreground=fg)
        style.configure("TCombobox", fieldbackground=select_bg, foreground=fg)
        style.configure("TLabelframe", background=bg, foreground=fg)
        style.configure("TLabelframe.Label", background=bg, foreground=fg)
        style.configure("TButton", background=select_bg, foreground=fg)
        style.configure("Treeview", background=select_bg, foreground=fg,
                        fieldbackground=select_bg)
        style.configure("Treeview.Heading", background=select_bg, foreground=fg)
        style.configure("TNotebook", background=bg)
        style.configure("TNotebook.Tab", background=select_bg, foreground=fg)

        for lb in (self.columns_listbox, self.config_columns_listbox):
            lb.configure(bg=select_bg, fg=fg, selectbackground="#0078d7",
                         selectforeground="#ffffff")

    # ------------------------------------------------------------------
    # Config persistence
    # ------------------------------------------------------------------

    def _config_path(self):
        # Frozen (packaged) builds keep settings beside the
        # executable, like the other tools; source runs keep them
        # beside this script.
        base = (os.path.dirname(os.path.abspath(sys.executable))
                if getattr(sys, "frozen", False)
                else os.path.dirname(os.path.abspath(__file__)))
        return os.path.join(base, CONFIG_FILE)

    def _save_config(self):
        """Persist config atomically; report failure instead of swallowing it."""
        config = {
            "file_path": self.file_var.get(),
            "delimiter": self.delimiter_var.get(),
            "skip_lines": self.skip_lines_var.get(),
            "prefix": self.prefix_var.get(),
            "suffix": self.suffix_var.get(),
            "linkage": self.linkage_var.get(),
            "destination": self.dest_var.get(),
            "theme": self.theme_var.get(),
            "selected_columns": self._get_selected_columns(),
            "preset": self.preset_var.get(),
            "use_template": self.use_template_var.get(),
            "template": self.template_var.get(),
        }
        path = self._config_path()
        folder = os.path.dirname(os.path.abspath(path))
        tmp = None
        try:
            import tempfile as _tempfile
            fd, tmp = _tempfile.mkstemp(
                prefix=".__folder_creator_config_", suffix=".json", dir=folder)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(config, fh, indent=2, ensure_ascii=False)
            os.replace(tmp, path)
            return True
        except Exception as exc:
            try:
                if tmp and os.path.exists(tmp):
                    os.remove(tmp)
            except Exception:
                pass
            if hasattr(self, "status_var"):
                self.status_var.set("Config could not be saved: %s" % exc)
            return False

    def _load_config(self):
        self._config_load_error = None
        path = self._config_path()
        if not os.path.exists(path):
            return
        try:
            with open(path, "r", encoding="utf-8") as fh:
                config = json.load(fh)
            if not isinstance(config, dict):
                raise ValueError("config is not a JSON object")
        except Exception as exc:
            self._config_load_error = (
                "Config file could not be read (%s); defaults are in "
                "use and the file was left untouched." % exc)
            return
        problems = []

        def _text(key, var, default=""):
            value = config.get(key, default)
            if isinstance(value, str):
                var.set(value)
            elif value is not None:
                problems.append(key)

        _text("file_path", self.file_var)
        _text("delimiter", self.delimiter_var, "Auto-detect")
        if self.delimiter_var.get() not in (
                "Auto-detect", ", (Comma)", "\\t (Tab)", "; (Semicolon)",
                "| (Pipe)"):
            problems.append("delimiter")
            self.delimiter_var.set("Auto-detect")
        skip = config.get("skip_lines", 0)
        if isinstance(skip, int) and not isinstance(skip, bool) \
                and 0 <= skip <= 100:
            self.skip_lines_var.set(skip)
        else:
            problems.append("skip_lines")
        _text("prefix", self.prefix_var)
        _text("suffix", self.suffix_var)
        _text("linkage", self.linkage_var, " ")
        _text("destination", self.dest_var)
        _text("theme", self.theme_var, "system")
        if self.theme_var.get() not in ("system", "light", "dark"):
            problems.append("theme")
            self.theme_var.set("system")
        _text("preset", self.preset_var, "Custom")
        use_template = config.get("use_template", False)
        if isinstance(use_template, bool):
            self.use_template_var.set(use_template)
        else:
            problems.append("use_template")
        _text("template", self.template_var, "{0} {1} ({2})")
        selected = config.get("selected_columns", [])
        if isinstance(selected, list) and all(
                isinstance(c, str) for c in selected):
            self._selected_columns_from_config = selected
        else:
            problems.append("selected_columns")
            self._selected_columns_from_config = []
        if problems:
            self._config_load_error = (
                "Config values ignored as invalid: %s. Defaults are "
                "in use for those settings." % ", ".join(problems))

    # ------------------------------------------------------------------
    # Actions - file / data
    # ------------------------------------------------------------------

    def _browse_file(self):
        path = filedialog.askopenfilename(
            title="Select delimited file",
            filetypes=[
                ("Delimited text", "*.csv *.tsv *.txt"),
                ("CSV files", "*.csv"),
                ("TSV files", "*.tsv"),
                ("Text files", "*.txt"),
                ("All files", "*.*"),
            ],
        )
        if path:
            self.file_var.set(path)

    def _browse_destination(self):
        path = filedialog.askdirectory(title="Select destination folder")
        if path:
            self.dest_var.set(path)

    def _open_destination(self):
        dest = self.dest_var.get().strip()
        if not dest or not os.path.isdir(dest):
            messagebox.showwarning("No destination",
                                   "Please choose a valid destination folder.")
            return
        if sys.platform == "win32":
            os.startfile(dest)
        else:  # pragma: no cover
            import subprocess
            subprocess.call(["xdg-open", dest])

    def _load_file(self):
        path = self.file_var.get().strip()
        if not path:
            messagebox.showwarning("No file", "Please select a file first.")
            return
        if not os.path.isfile(path):
            messagebox.showerror("File not found",
                                 f"The file does not exist:\n{path}")
            return
        try:
            skip_lines = int(self.skip_lines_var.get())
            if isinstance(self.skip_lines_var.get(), bool) \
                    or not 0 <= skip_lines <= 100:
                raise ValueError
        except Exception:
            messagebox.showerror(
                "Invalid skip lines",
                "Skip lines must be a whole number from 0 to 100; "
                "the previous data was left unchanged.")
            return
        delim_choice = self.delimiter_var.get()
        delimiter = None
        if delim_choice == ", (Comma)":
            delimiter = ","
        elif delim_choice == "\\t (Tab)":
            delimiter = "\t"
        elif delim_choice == "; (Semicolon)":
            delimiter = ";"
        elif delim_choice == "| (Pipe)":
            delimiter = "|"
        elif delim_choice != "Auto-detect":
            messagebox.showerror(
                "Unknown delimiter",
                "Delimiter %r is not recognised; choose Auto-detect "
                "or a listed delimiter. Previous data was left "
                "unchanged." % delim_choice)
            return
        try:
            headers, rows, detected = read_delimited_file(
                path, skip_lines=skip_lines, delimiter=delimiter)
        except Exception as exc:
            # Never leave stale data under a new path: Create must not
            # silently use the previous file's rows.
            self.headers = []
            self.rows = []
            self.file_path = ""
            self._refresh_grid()
            self.columns_listbox.delete(0, tk.END)
            self.config_columns_listbox.delete(0, tk.END)
            self.status_var.set(
                "Load failed; previous data was cleared so it cannot "
                "be used by mistake.")
            messagebox.showerror("Read error",
                                 f"Failed to read the file:\n{exc}")
            return
        self.headers, self.rows, self.delimiter = headers, rows, detected
        self.file_path = path
        self.skip_lines = skip_lines
        disp = {
            ",": ", (Comma)",
            "\t": "\\t (Tab)",
            ";": "; (Semicolon)",
            "|": "| (Pipe)",
            " ": "  (Space)",
        }.get(self.delimiter, self.delimiter)
        self.delimiter_var.set(disp)
        self.info_labels["Detected delimiter"].set(disp)
        self.info_labels["Header row"].set(
            "auto-detected" if skip_lines == 0 else f"line {skip_lines + 1}")
        self.info_labels["Columns"].set(str(len(self.headers)))
        self.info_labels["Data rows"].set(str(len(self.rows)))
        self.columns_listbox.delete(0, tk.END)
        for col in self.headers:
            self.columns_listbox.insert(tk.END, col)
        self._refresh_grid()
        self._sync_config_columns()
        warnings = []
        if not self.headers:
            warnings.append("no header/columns were found")
        if not self.rows:
            warnings.append(
                "no data rows - Create and Export will be rejected "
                "until rows exist")
        dup_headers = sorted({h for h in self.headers
                              if self.headers.count(h) > 1})
        if dup_headers:
            warnings.append("duplicate header(s): %s"
                            % ", ".join(dup_headers))
        short = sum(1 for r in self.rows if len(r) < len(self.headers))
        if short:
            warnings.append(
                "%d row(s) have missing trailing cells" % short)
        self.status_var.set(
            f"Loaded '{os.path.basename(path)}' - "
            f"{len(self.headers)} columns, {len(self.rows)} rows"
            + ("; WARNING: " + "; ".join(warnings) if warnings else ""))
        if warnings:
            messagebox.showwarning(
                "Loaded with warnings",
                "Loaded '%s' with warnings:\n- %s"
                % (os.path.basename(path), "\n- ".join(warnings)))
        self._save_config()
        notebook = self.root.nametowidget(self.root.winfo_children()[0])
        notebook.select(0)

    def _refresh_grid(self):
        self.data_tree.delete(*self.data_tree.get_children())
        if not self.headers:
            return

        self.data_tree["columns"] = self.headers
        for col in self.headers:
            self.data_tree.heading(col, text=col)
            self.data_tree.column(col, width=120, anchor=tk.W)

        for row in self.rows:
            padded = list(row) + [""] * (len(self.headers) - len(row))
            self.data_tree.insert("", tk.END, values=padded[:len(self.headers)])

    def _get_selected_tree_item(self):
        selection = self.data_tree.selection()
        if not selection:
            return None
        return selection[0]

    def _get_row_index(self, item_id):
        return self.data_tree.index(item_id)

    def _add_row(self):
        if not self.headers:
            messagebox.showwarning("No data",
                                   "Load a file first before adding rows.")
            return
        dialog = RowEditorDialog(self.root, "Add Row", self.headers)
        if dialog.result:
            if not any(str(c).strip() for c in dialog.result):
                messagebox.showwarning(
                    "Empty row",
                    "The row is completely empty and was not added; "
                    "it would only be skipped at creation.")
                return
            self.rows.append(dialog.result)
            self._refresh_grid()
            self.status_var.set(f"Added row. Total rows: {len(self.rows)}")
            self._save_config()

    def _edit_row(self):
        item = self._get_selected_tree_item()
        if not item:
            messagebox.showwarning("No selection",
                                   "Please select a row to edit.")
            return
        idx = self._get_row_index(item)
        values = self.rows[idx]
        dialog = RowEditorDialog(self.root, "Edit Row", self.headers,
                                 values=values)
        if dialog.result:
            if not any(str(c).strip() for c in dialog.result):
                messagebox.showwarning(
                    "Empty row",
                    "The edited row is completely empty; the "
                    "original row was kept.")
                return
            self.rows[idx] = dialog.result
            self._refresh_grid()
            self.status_var.set(f"Edited row {idx + 1}.")
            self._save_config()

    def _delete_row(self):
        item = self._get_selected_tree_item()
        if not item:
            messagebox.showwarning("No selection",
                                   "Please select a row to delete.")
            return
        idx = self._get_row_index(item)
        if not messagebox.askyesno("Delete row",
                                   f"Delete row {idx + 1} ('{self.rows[idx][0] if self.rows[idx] else ''}')?"):
            return
        del self.rows[idx]
        self._refresh_grid()
        self.status_var.set(f"Deleted row {idx + 1}. Total rows: {len(self.rows)}")
        self._save_config()

    def _clear_all_data(self):
        if not self.rows and not self.headers:
            self.status_var.set("Nothing to clear: no data is loaded.")
            return
        if not messagebox.askyesno("Clear all data",
                                   "Remove all columns and rows?"):
            return
        self.headers = []
        self.rows = []
        self.file_path = ""
        self.file_var.set("")
        self.data_tree.delete(*self.data_tree.get_children())
        self.data_tree["columns"] = []
        self.columns_listbox.delete(0, tk.END)
        self.config_columns_listbox.delete(0, tk.END)
        for var in self.info_labels.values():
            var.set("-")
        self.status_var.set("Data cleared.")
        self._save_config()

    def _sync_config_columns(self):
        self.config_columns_listbox.delete(0, tk.END)
        for col in self.headers:
            self.config_columns_listbox.insert(tk.END, col)
        # Restore previously selected columns if they exist.
        if hasattr(self, "_selected_columns_from_config"):
            for col in self._selected_columns_from_config:
                if col in self.headers:
                    idx = self.headers.index(col)
                    self.config_columns_listbox.selection_set(idx)
            delattr(self, "_selected_columns_from_config")
        else:
            self._select_all_columns()

    def _select_all_columns(self):
        if not self.headers:
            self.status_var.set("No columns to select: load a file first.")
            return
        self.config_columns_listbox.selection_set(0, tk.END)

    def _select_none_columns(self):
        self.config_columns_listbox.selection_clear(0, tk.END)
        self.status_var.set(
            "No columns selected; Preview, Export and Create will "
            "be rejected until at least one column is selected.")

    def _get_selected_columns(self):
        selection = self.config_columns_listbox.curselection()
        return [self.config_columns_listbox.get(i) for i in selection]

    def _get_format_template(self):
        """Return the custom format template if enabled, else None.

        A blank enabled template raises instead of silently falling
        back to prefix/linkage/suffix naming.
        """
        if self.use_template_var.get():
            template = self.template_var.get().strip()
            if not template:
                raise NoOutputError(
                    "Custom format is on but the template is blank. "
                    "Enter a template such as {0} {1}, or turn "
                    "custom format off.")
            return template
        return None

    def _current_plan(self, existing_names=None):
        """Validated folder plan for the current controls (no writes)."""
        selected_columns = self._get_selected_columns()
        if not selected_columns:
            raise NoOutputError(
                "No columns are selected. Select at least one "
                "column on the Configure tab.")
        return build_folder_plan(
            self.rows, self.headers, selected_columns,
            self.prefix_var.get(), self.suffix_var.get(),
            self.linkage_var.get(),
            existing_names=existing_names,
            format_template=self._get_format_template())

    def _plan_summary(self, plan):
        parts = ["%d folder(s) will be created" % len(plan["names"])]
        if plan["skipped_empty"]:
            parts.append(
                "%d empty row(s) skipped (rows %s)"
                % (len(plan["skipped_empty"]),
                   ", ".join(str(r) for r, _ in plan["skipped_empty"][:10])))
        if plan["partial_empty"]:
            parts.append(
                "%d row(s) have some blank selected cells (rows %s)"
                % (len(plan["partial_empty"]),
                   ", ".join(str(r) for r in plan["partial_empty"][:10])))
        return "; ".join(parts) + "."

    # ------------------------------------------------------------------
    # Preview & create
    # ------------------------------------------------------------------

    def _refresh_preview(self, quiet=False):
        try:
            dest = self.dest_var.get().strip()
            existing = None
            if dest and os.path.isdir(dest):
                try:
                    existing = set(os.listdir(dest))
                except Exception as exc:
                    raise NoOutputError(
                        "The destination cannot be listed (%s): %s"
                        % (dest, exc))
            plan = self._current_plan(existing_names=existing)
            if not plan["names"]:
                raise NoOutputError(
                    "No folders would be created: all %d row(s) are "
                    "empty in the selected columns (rows %s)."
                    % (len(self.rows),
                       ", ".join(str(r) for r, _ in plan["skipped_empty"])))
        except Exception as exc:
            for item in self.preview_tree.get_children():
                self.preview_tree.delete(item)
            self.preview_var.set("Preview rejected: %s" % exc)
            self.status_var.set("Preview rejected: %s" % exc)
            if not quiet:
                messagebox.showwarning("Nothing to preview", str(exc))
            return None
        names = plan["names"]
        for item in self.preview_tree.get_children():
            self.preview_tree.delete(item)
        for i, name in enumerate(names[:MAX_PREVIEW_ROWS], start=1):
            self.preview_tree.insert("", tk.END, values=(i, name))
        total = len(names)
        shown = min(total, MAX_PREVIEW_ROWS)
        self.preview_var.set(
            self._plan_summary(plan)
            + f" Showing first {shown}."
            + (" (preview truncated)" if total > MAX_PREVIEW_ROWS else ""))
        if not quiet:
            notebook = self.root.nametowidget(self.root.winfo_children()[0])
            notebook.select(2)
        return plan

    def _export_folder_list(self):
        # Validate the whole plan before the file dialog, so a zero/
        # duplicate/invalid export never truncates an existing file.
        try:
            plan = self._current_plan()
            if not plan["names"]:
                raise NoOutputError(
                    "No folder names to export: all %d row(s) are "
                    "empty in the selected columns." % len(self.rows))
        except Exception as exc:
            self.status_var.set("Export rejected: %s" % exc)
            messagebox.showerror(
                "Nothing was exported",
                "%s\n\nNothing was exported." % exc)
            return None
        names = plan["names"]
        path = filedialog.asksaveasfilename(
            title="Export folder list",
            defaultextension=".csv",
            filetypes=[
                ("CSV file", "*.csv"),
                ("Text file", "*.txt"),
                ("All files", "*.*"),
            ],
        )
        if not path:
            return None
        try:
            inputs = [p for p in (getattr(self, "file_path", ""),
                                  self.file_var.get().strip()) if p]
            reject_output_collisions([path], inputs)
            folder = os.path.dirname(os.path.abspath(path))
            if not os.path.isdir(folder):
                raise NoOutputError(
                    "The export folder does not exist: %s" % folder)
            import tempfile as _tempfile
            fd, tmp = _tempfile.mkstemp(
                prefix=".__folder_list_export_", dir=folder)
            try:
                # Preserve original encodings exactly: CSV had a
                # BOM (utf-8-sig), TXT did not (utf-8).
                encoding = ("utf-8-sig" if path.lower().endswith(".csv")
                            else "utf-8")
                with os.fdopen(fd, "w", encoding=encoding,
                               newline="") as fh:
                    if path.lower().endswith(".csv"):
                        writer = csv.writer(fh)
                        writer.writerow(["Folder name"])
                        for name in names:
                            writer.writerow([name])
                    else:
                        for name in names:
                            fh.write(name + "\n")
                if os.path.getsize(tmp) == 0:
                    raise NoOutputError(
                        "The export would be empty; nothing was written.")
                os.replace(tmp, path)
            except BaseException:
                try:
                    if os.path.exists(tmp):
                        os.remove(tmp)
                except Exception:
                    pass
                raise
        except Exception as exc:
            self.status_var.set("Export failed: %s" % exc)
            messagebox.showerror(
                "Nothing was exported",
                "%s\n\nNothing was exported; any previous file is "
                "untouched." % exc)
            return None
        message = "Exported %d folder name(s) to:\n%s" % (len(names), path)
        if plan["skipped_empty"]:
            message += ("\n\nSkipped %d empty row(s): %s"
                        % (len(plan["skipped_empty"]),
                           ", ".join(str(r) for r, _ in plan["skipped_empty"])))
        if plan["partial_empty"]:
            message += ("\nRows with some blank selected cells: %s"
                        % ", ".join(str(r) for r in plan["partial_empty"]))
        messagebox.showinfo("Exported", message)
        self.status_var.set("Exported %d folder name(s)." % len(names))
        return plan

    def _validate_destination(self, dest):
        """Validate destination before plan/confirm/makedirs.

        Returns the absolute destination.  Root, system-looking and
        relative destinations need explicit confirmation (audit
        DECISION row, recommended default); destination = input
        file is refused outright.
        """
        if not dest:
            raise NoOutputError(
                "No destination is chosen. Choose a destination folder.")
        inputs = [p for p in (getattr(self, "file_path", ""),
                              self.file_var.get().strip()) if p]
        for source in inputs:
            if os.path.normcase(os.path.realpath(os.path.abspath(dest))) == \
                    os.path.normcase(os.path.realpath(os.path.abspath(source))):
                raise NoOutputError(
                    "The destination is the input file itself (%s). "
                    "Choose a destination folder." % source)
        if os.path.exists(dest) and not os.path.isdir(dest):
            raise NoOutputError(
                "The destination is not a folder: %s" % dest)
        absolute = os.path.abspath(dest)
        parent = os.path.dirname(absolute)
        needs_confirm = None
        if not os.path.isabs(dest):
            needs_confirm = (
                "The destination %r is relative and resolves to:\n%s"
                % (dest, absolute))
        elif parent == absolute:
            needs_confirm = (
                "The destination is a root folder:\n%s" % absolute)
        elif absolute in (os.path.abspath(os.sep),
                          os.path.expanduser("~")):
            needs_confirm = (
                "The destination is a system/home folder:\n%s" % absolute)
        if needs_confirm:
            if not messagebox.askyesno(
                    "Confirm destination",
                    needs_confirm + "\n\nCreate folders there?"):
                raise NoOutputError(
                    "Destination not confirmed; nothing was created.")
        return absolute

    def _create_folders(self):
        # Pre-flight: destination, plan (zero rows, empty cells,
        # duplicates, invalid template, existing tree) - all before
        # the destination is auto-created or config is saved.
        try:
            dest = self._validate_destination(self.dest_var.get().strip())
            existing = set()
            if os.path.isdir(dest):
                try:
                    existing = set(os.listdir(dest))
                except Exception as exc:
                    raise NoOutputError(
                        "The destination cannot be listed (%s): %s. "
                        "Nothing was created." % (dest, exc))
            plan = self._current_plan(existing_names=existing)
            if not plan["names"]:
                raise NoOutputError(
                    "No folders would be created: all %d row(s) are "
                    "empty in the selected columns (rows %s). "
                    "Nothing was created and the destination was "
                    "not auto-created."
                    % (len(self.rows),
                       ", ".join(str(r) for r, _ in plan["skipped_empty"])))
            # Planned folder must not land on the input file.
            inputs = [p for p in (getattr(self, "file_path", ""),
                                  self.file_var.get().strip()) if p]
            reject_output_collisions(
                [os.path.join(dest, name) for name in plan["names"]],
                inputs)
        except Exception as exc:
            self.status_var.set("Create rejected: %s" % exc)
            messagebox.showerror(
                "Nothing was created",
                "%s\n\nNothing was created." % exc)
            return None

        # Guards passed: only now auto-create the destination tree.
        if not os.path.isdir(dest):
            try:
                os.makedirs(dest)
            except Exception as exc:
                self.status_var.set("Destination creation failed: %s" % exc)
                messagebox.showerror(
                    "Nothing was created",
                    "Cannot create destination:\n%s\n\n"
                    "Nothing was created." % exc)
                return None

        created = 0
        skipped_existing = 0
        errors = []
        for name in plan["names"]:
            target = os.path.join(dest, name)
            try:
                os.mkdir(target)
                created += 1
            except FileExistsError:
                skipped_existing += 1
            except Exception as exc:
                errors.append((name, str(exc)))
        skipped_empty = len(plan["skipped_empty"])
        not_run = 0
        summary = (
            "Created: %d\n"
            "Skipped (empty rows): %d\n"
            "Skipped (already existed): %d\n"
            "Failed: %d\n"
            "Not run: %d"
            % (created, skipped_empty, skipped_existing,
               len(errors), not_run))
        if plan["skipped_empty"]:
            summary += "\nEmpty rows skipped: %s" % ", ".join(
                str(r) for r, _ in plan["skipped_empty"])
        if plan["partial_empty"]:
            summary += "\nRows with some blank selected cells: %s" % \
                ", ".join(str(r) for r in plan["partial_empty"])
        if errors:
            summary += "\n\nFirst few errors:\n" + "\n".join(
                f"- {n}: {e}" for n, e in errors[:5])
        result = {"created": created, "skipped_empty": skipped_empty,
                  "skipped_existing": skipped_existing,
                  "failed": len(errors), "not_run": not_run,
                  "errors": errors, "plan": plan, "destination": dest}
        if created == 0:
            self.status_var.set(
                "Nothing was created in '%s'." % dest)
            messagebox.showerror(
                "Nothing was created",
                "Nothing was created.\n\n" + summary)
            return result
        if errors or skipped_existing:
            messagebox.showwarning("Completed with errors", summary)
        else:
            messagebox.showinfo("Done", summary)
        # Preview refresh first: it now reports the just-created
        # tree as existing (re-run refusal), and must not overwrite
        # the Created status.
        self._refresh_preview(quiet=True)
        self.status_var.set(f"Created {created} folder(s) in '{dest}'")
        self._save_config()
        return result


def main():
    if HAS_DND:
        root = TkinterDnD.Tk()
    else:
        root = tk.Tk()
    app = FolderCreatorApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
