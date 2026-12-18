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

import csv
import json
import os
import re
import sys
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog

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
    """Return a folder-name-safe version of *name*."""
    if name is None:
        return ""
    safe = ILLEGAL_CHARS_RE.sub(replacement, str(name))
    safe = safe.strip(" .")
    if not safe:
        safe = "folder"
    base = safe.split(".")[0].upper()
    if base in RESERVED_NAMES:
        safe = safe + "_folder"
    return safe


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
    """Build a unique list of folder names from the data rows.

    If *format_template* is provided (e.g. "{0} {1} ({2})"), it is used
    instead of the prefix/linkage/suffix logic.  {0}, {1}, ... refer to the
    selected columns in order.  Prefix and suffix are still wrapped around
    the final result.
    """
    if existing_names is None:
        existing_names = set()

    names = []
    used = set(existing_names)

    # Pre-compute column indexes.
    col_indexes = []
    for col in selected_columns:
        if col in headers:
            col_indexes.append(headers.index(col))

    for row in rows:
        parts = [row[idx] if idx < len(row) else "" for idx in col_indexes]

        if format_template:
            try:
                base = format_template.format(*parts)
            except (IndexError, KeyError):
                # Fall back to linkage join if template is invalid.
                base = linkage.join(parts)
        else:
            base = linkage.join(parts)

        if prefix:
            base = prefix + base
        if suffix:
            base = base + suffix

        safe = sanitize_folder_name(base)

        final = safe
        counter = 1
        while final in used:
            final = f"{safe} ({counter})"
            counter += 1
        used.add(final)
        names.append(final)

    return names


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
            return
        # Selecting a preset means using prefix/suffix/linkage, so disable
        # custom format mode first.
        if self.use_template_var.get():
            self.use_template_var.set(False)
            self._on_custom_format_toggle()
        elif preset == "Space separated (prefix + name + suffix)":
            self.prefix_var.set("")
            self.linkage_var.set(" ")
            self.suffix_var.set("")
        elif preset == "Underscore (prefix_name_suffix)":
            self.prefix_var.set("")
            self.linkage_var.set("_")
            self.suffix_var.set("")
        elif preset == "Dash (prefix-name-suffix)":
            self.prefix_var.set("")
            self.linkage_var.set("-")
            self.suffix_var.set("")
        elif preset == "ID_ prefix":
            self.prefix_var.set("ID_")
            self.linkage_var.set(" ")
            self.suffix_var.set("")
        elif preset == "Parenthesized ( name )":
            self.prefix_var.set("(")
            self.linkage_var.set(" ")
            self.suffix_var.set(")")
        elif preset == "Bracketed [ name ]":
            self.prefix_var.set("[")
            self.linkage_var.set(" ")
            self.suffix_var.set("]")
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
        return os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            CONFIG_FILE)

    def _save_config(self):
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
        try:
            with open(self._config_path(), "w", encoding="utf-8") as fh:
                json.dump(config, fh, indent=2, ensure_ascii=False)
        except Exception:  # pragma: no cover - best effort
            pass

    def _load_config(self):
        try:
            with open(self._config_path(), "r", encoding="utf-8") as fh:
                config = json.load(fh)
        except Exception:
            return

        self.file_var.set(config.get("file_path", ""))
        self.delimiter_var.set(config.get("delimiter", "Auto-detect"))
        self.skip_lines_var.set(config.get("skip_lines", 0))
        self.prefix_var.set(config.get("prefix", ""))
        self.suffix_var.set(config.get("suffix", ""))
        self.linkage_var.set(config.get("linkage", " "))
        self.dest_var.set(config.get("destination", ""))
        self.theme_var.set(config.get("theme", "system"))
        self.preset_var.set(config.get("preset", "Custom"))
        self.use_template_var.set(config.get("use_template", False))
        self.template_var.set(config.get("template", "{0} {1} ({2})"))
        self._selected_columns_from_config = config.get("selected_columns", [])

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

        skip_lines = self.skip_lines_var.get()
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

        try:
            self.headers, self.rows, self.delimiter = read_delimited_file(
                path, skip_lines=skip_lines, delimiter=delimiter
            )
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Read error",
                                 f"Failed to read the file:\n{exc}")
            return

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
            "auto-detected" if skip_lines == 0 else f"line {skip_lines + 1}"
        )
        self.info_labels["Columns"].set(str(len(self.headers)))
        self.info_labels["Data rows"].set(str(len(self.rows)))

        self.columns_listbox.delete(0, tk.END)
        for col in self.headers:
            self.columns_listbox.insert(tk.END, col)

        self._refresh_grid()
        self._sync_config_columns()

        self.status_var.set(
            f"Loaded '{os.path.basename(path)}' - "
            f"{len(self.headers)} columns, {len(self.rows)} rows"
        )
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
        self.config_columns_listbox.selection_set(0, tk.END)

    def _select_none_columns(self):
        self.config_columns_listbox.selection_clear(0, tk.END)

    def _get_selected_columns(self):
        selection = self.config_columns_listbox.curselection()
        return [self.config_columns_listbox.get(i) for i in selection]

    def _get_format_template(self):
        """Return the custom format template if enabled, else None."""
        if self.use_template_var.get():
            t = self.template_var.get().strip()
            return t if t else None
        return None

    # ------------------------------------------------------------------
    # Preview & create
    # ------------------------------------------------------------------

    def _refresh_preview(self):
        template = self._get_format_template()
        selected_columns = self._get_selected_columns()
        if not selected_columns:
            messagebox.showwarning("No columns",
                                   "Please select at least one column on the Configure tab.")
            return
        names = build_folder_names(
            self.rows, self.headers, selected_columns,
            self.prefix_var.get(), self.suffix_var.get(),
            self.linkage_var.get(),
            format_template=template,
        )

        for item in self.preview_tree.get_children():
            self.preview_tree.delete(item)

        for i, name in enumerate(names[:MAX_PREVIEW_ROWS], start=1):
            self.preview_tree.insert("", tk.END, values=(i, name))

        total = len(names)
        shown = min(total, MAX_PREVIEW_ROWS)
        self.preview_var.set(
            f"{total} folder(s) will be created. Showing first {shown}."
            + (" (preview truncated)" if total > MAX_PREVIEW_ROWS else "")
        )

        notebook = self.root.nametowidget(self.root.winfo_children()[0])
        notebook.select(2)

    def _export_folder_list(self):
        template = self._get_format_template()
        selected_columns = self._get_selected_columns()
        if not selected_columns:
            messagebox.showwarning("No columns",
                                   "Please select at least one column on the Configure tab.")
            return
        names = build_folder_names(
            self.rows, self.headers, selected_columns,
            self.prefix_var.get(), self.suffix_var.get(),
            self.linkage_var.get(),
            format_template=template,
        )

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
            return

        try:
            if path.lower().endswith(".csv"):
                with open(path, "w", encoding="utf-8-sig", newline="") as fh:
                    writer = csv.writer(fh)
                    writer.writerow(["Folder name"])
                    for name in names:
                        writer.writerow([name])
            else:
                with open(path, "w", encoding="utf-8") as fh:
                    for name in names:
                        fh.write(name + "\n")
            messagebox.showinfo("Exported",
                                f"Exported {len(names)} folder names to:\n{path}")
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Export error",
                                 f"Failed to export:\n{exc}")

    def _create_folders(self):
        selected_columns = self._get_selected_columns()
        if not selected_columns:
            messagebox.showwarning("No columns",
                                   "Please select at least one column on the Configure tab.")
            return

        dest = self.dest_var.get().strip()
        if not dest:
            messagebox.showwarning("No destination",
                                   "Please choose a destination folder.")
            return
        if not os.path.isdir(dest):
            try:
                os.makedirs(dest, exist_ok=True)
            except Exception as exc:  # noqa: BLE001
                messagebox.showerror("Invalid destination",
                                     f"Cannot create destination:\n{exc}")
                return

        existing = set(os.listdir(dest)) if os.path.isdir(dest) else set()

        names = build_folder_names(
            self.rows, self.headers, selected_columns,
            self.prefix_var.get(), self.suffix_var.get(),
            self.linkage_var.get(),
            existing_names=existing,
            format_template=self._get_format_template(),
        )

        created = 0
        skipped = 0
        errors = []

        for name in names:
            target = os.path.join(dest, name)
            if os.path.exists(target):
                skipped += 1
                continue
            try:
                os.makedirs(target, exist_ok=True)
                created += 1
            except Exception as exc:  # noqa: BLE001
                errors.append((name, str(exc)))

        message = (
            f"Finished!\n\n"
            f"Created: {created}\n"
            f"Skipped (already existed): {skipped}\n"
            f"Errors: {len(errors)}"
        )
        if errors:
            message += "\n\nFirst few errors:\n" + "\n".join(
                f"• {n}: {e}" for n, e in errors[:5]
            )

        if errors:
            messagebox.showwarning("Completed with errors", message)
        else:
            messagebox.showinfo("Done", message)

        self.status_var.set(f"Created {created} folder(s) in '{dest}'")
        self._refresh_preview()
        self._save_config()


def main():
    if HAS_DND:
        root = TkinterDnD.Tk()
    else:
        root = tk.Tk()
    app = FolderCreatorApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
