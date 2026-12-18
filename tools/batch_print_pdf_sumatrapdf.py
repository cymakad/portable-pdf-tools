#!/usr/bin/env python3
"""
Batch-print PDFs across numbered sub-folders with per-file, per-page-range settings
using SumatraPDF's command-line printer (recommended for unattended printing).
"""
import argparse
import json
import subprocess
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from tempfile import TemporaryDirectory

# --- Optional dependency for creating blank pages ---
try:
    from reportlab.lib.pagesizes import A2, A3, A4, A5, A6, LETTER, LEGAL, ELEVENSEVENTEEN
    from reportlab.pdfgen import canvas
    _REPORTLAB_OK = True
except Exception:
    # We'll raise a clear error if user tries to use the 'blank' token and reportlab is missing
    _REPORTLAB_OK = False

# --- Optional dependency for expanding open-ended ranges like "5-" ---
try:
    from pypdf import PdfReader
    _PYPDF2_OK = True
except Exception:
    try:
        from PyPDF2 import PdfReader  # legacy package name
        _PYPDF2_OK = True
    except Exception:
        _PYPDF2_OK = False

# -------------------------------------------------------------------------------------------------
# Mapping helpers
# -------------------------------------------------------------------------------------------------
_SUMATRA_PAPER = {
    "a2": "A2", "a3": "A3", "a4": "A4", "a5": "A5", "a6": "A6",
    "letter": "letter", "legal": "legal", "tabloid": "tabloid", "statement": "statement",
}
_DUPLEX_TOKEN = {
    None: None,
    "off": "simplex",
    "simplex": "simplex",
    "long": "duplexlong",
    "short": "duplexshort",
    "duplex": "duplex",  # generic
}
_SCALING_TOKEN = {
    None: None,
    "actual": "noscale",
    "noscale": "noscale",
    "shrink": "shrink",
    "fit": "fit",
}
_ORIENT_TOKEN = {
    None: None,
    "portrait": "portrait",
    "landscape": "landscape",
}

# ReportLab page size map for generating blank PDFs
_SIZE_MAP = {}
if _REPORTLAB_OK:
    _SIZE_MAP = {
        "a2": A2, "a3": A3, "a4": A4, "a5": A5, "a6": A6,
        "letter": LETTER, "legal": LEGAL, "tabloid": ELEVENSEVENTEEN,
        # 'statement' 5.5 x 8.5 inches, in points
        "statement": (396, 612),
    }

# -------------------------------------------------------------------------------------------------
# CLI
# -------------------------------------------------------------------------------------------------
def _make_parser():
    import argparse
    description = (
        "Batch-print PDFs from a numbered set of sub-folders using SumatraPDF.\n\n"
        "- Per-file settings: pages, paper size, scaling, duplex, orientation, copies, printer\n"
        "- Special pages token: use the literal 'blank' to insert a physical blank sheet\n"
        "- Open-ended ranges like '5-': expanded to '5-<last>' using PyPDF2 for deterministic results\n"
        "- JSON with comments: // ... and /* ... */ are allowed in the config\n"
        "- Preflight checks: verify all referenced PDFs exist before printing (customizable via flags)\n"
        "- folder_range options: recursive, prefix_allow, suffix_allow (+ optional\n"
        "  prefix_pattern / suffix_pattern wildcards where '*' = allow-all). Affix rules\n"
        "  apply to top-level folders only; subfolders are included unconditionally when\n"
        "  recursive is on."
    )
    epilog = (
        "Examples:\n"
        "  py batch_print_pdf_sumatrapdf.py\n"
        "  py batch_print_pdf_sumatrapdf.py my_jobs.json\n"
        "  py batch_print_pdf_sumatrapdf.py -p                 # skip preflight entirely\n"
        "  py batch_print_pdf_sumatrapdf.py -f                 # fail fast on any missing file\n"
        "  py batch_print_pdf_sumatrapdf.py -e                 # proceed, silently skip missing files\n"
        "  py batch_print_pdf_sumatrapdf.py my_jobs.json -e    # custom config + silent skip\n\n"
        "Config notes:\n"
        "  - Place SumatraPDF.exe next to this script, or set 'sumatra_path' in the JSON.\n"
        "  - 'pages': use ranges like '1-3', '7,9', 'odd', 'even', 'blank', or open-ended like '5-'.\n"
        "  - An empty string \"\" in 'pages' means 'all pages'.\n"
    )
    p = argparse.ArgumentParser(
        description=description,
        epilog=epilog,
        formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument(
        "config",
        nargs="?",
        default="print_jobs.json",
        help="Path to config JSON (default: print_jobs.json). Relative paths resolve from current working directory."
    )
    p.add_argument(
        "-p", "--pass_check",
        action="store_true",
        help="Skip preflight missing-files check entirely and print immediately."
    )
    p.add_argument(
        "-f", "--fail_on_missing",
        action="store_true",
        help="Fail fast if any referenced files are missing (no prompt)."
    )
    p.add_argument(
        "-e", "--only_existing",
        action="store_true",
        help="Proceed automatically and silently skip missing files (no prompt/no 'SKIP' lines)."
    )
    p.add_argument(
        "--guide",
        dest="guide",
        action="store_true",
        help="Show the full guide (same as --help plus config reference) and create a dummy setting JSON."
    )
    return p


def _parse_args(argv=None):
    return _make_parser().parse_args(argv)


# -------------------------------------------------------------------------------------------------
# Guide + dummy config
# -------------------------------------------------------------------------------------------------
def _dummy_config_text() -> str:
    return """{
  // Dummy setting JSON created by --guide. This file supports // and /* */ comments.
  // Usage:
  //   py batch_print_pdf_sumatrapdf.py print_jobs.dummy.json -e
  "sumatra_path": "SumatraPDF.exe",
  "pdf_root": "N:/PD/Fo Tan/BPR with lot no/",
  "folder_range": {
    "start": 260001,      // first lot number
    "end": 260009,        // last lot number (inclusive)
    "step": 1,            // default 1
    "pad": 6,             // zero-pad to 6 digits, e.g. 260001
    // --- new options (all default OFF to preserve legacy exact-match behaviour) ---
    "recursive": "off",   // "on": include every subfolder (260001-1, 260001-2, ... full depth)
    "prefix_allow": "off",// "on": allow extra text BEFORE the number, e.g. PRE260002
    "suffix_allow": "off",// "on": allow extra text AFTER the number, e.g. "260009 (Waiting PV Sampling form)"
    // Optional wildcard filters for the affix parts ("*" = allow-all, "*XXX*" = must contain XXX).
    // Only evaluated when the corresponding *_allow is on.
    "prefix_pattern": "*",
    "suffix_pattern": "*"
  },
  "jobs": {
    "PD.pdf": {
      "pages": ["1-4", "blank", "5-"],  // "blank" = one physical blank sheet; "" = all pages; "5-" = 5 to last
      "paper_size": "A4",               // A2/A3/A4/A5/A6/letter/legal/tabloid/statement
      "scaling": "actual",              // actual(noscale)/shrink/fit
      "duplex": "long",                 // off(simplex)/long/short
      "orientation": "portrait",        // portrait/landscape
      "copies": 1,
      "printer": "KONICA MINOLTA C361i PCL v3.9.8_NPL"  // null/omit = default printer
    },
    "PK (1-9; 10-16; 17-23).pdf": {
      "pages": ["1-9", "10-16", "17-23"],
      "paper_size": "A4",
      "scaling": "actual",
      "duplex": "long",
      "orientation": "portrait",
      "copies": 1,
      "printer": "KONICA MINOLTA C361i PCL v3.9.8_NPL"
    }
  }
}
"""


def _run_guide(parser) -> int:
    parser.print_help()
    print()
    print("GUIDE: folder_range quick reference")
    print("  recursive on + suffix_allow on  =>  260001..260009, each with any suffix,")
    print("                                     plus all subfolders (260001-1, 260001-2, ...).")
    print("  prefix_allow/suffix_allow off    =>  exact folder name only (legacy).")
    print("  26X0009 never matches 260009 (core number must appear contiguously).")
    print()
    print("GUIDE: jobs quick reference")
    print("  jobs keys are exact PDF filenames searched in every target folder.")
    print('  pages: ["", "1-4", "odd", "even", "blank", "5-"]  ("" = all pages).')
    print()
    dummy = Path.cwd() / "print_jobs.dummy.json"
    if dummy.exists():
        print(f"Dummy setting JSON already exists: {dummy}")
        print("Delete it first if you want a fresh copy.")
    else:
        dummy.write_text(_dummy_config_text(), encoding="utf-8")
        print(f"Dummy setting JSON created: {dummy}")
    print("Try: py batch_print_pdf_sumatrapdf.py print_jobs.dummy.json -e")
    return 0

# -------------------------------------------------------------------------------------------------
# Utilities
# -------------------------------------------------------------------------------------------------
def _strip_json_comments(text: str) -> str:
    """
    Remove // line comments and /* block comments */ from JSON-like text,
    while preserving content inside string literals.
    """
    out = []
    i, n = 0, len(text)
    in_str = False
    in_line = False
    in_block = False
    esc = False
    quote = ""

    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""

        if in_line:
            if ch == "\n":
                in_line = False
                out.append(ch)
            i += 1
            continue

        if in_block:
            if ch == "*" and nxt == "/":
                in_block = False
                i += 2
            else:
                i += 1
            continue

        if in_str:
            out.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == quote:
                in_str = False
            i += 1
            continue

        if ch == "/" and nxt == "/":
            in_line = True
            i += 2
            continue
        if ch == "/" and nxt == "*":
            in_block = True
            i += 2
            continue

        if ch in ("'", '"'):
            in_str = True
            quote = ch
            out.append(ch)
            i += 1
            continue

        out.append(ch)
        i += 1

    return "".join(out)


def _find_sumatra(explicit: Optional[str]) -> Optional[Path]:
    """Return path to SumatraPDF.exe if found."""
    if explicit:
        p = Path(explicit)
        if p.exists():
            return p
    candidates = [
        Path(__file__).with_name('SumatraPDF.exe'),
        Path(r"C:\Program Files\SumatraPDF\SumatraPDF.exe"),
        Path(r"C:\Program Files (x86)\SumatraPDF\SumatraPDF.exe"),
    ]
    for c in candidates:
        if c.exists():
            return c
    return None


def _parse_on_off(value, default: bool = False) -> bool:
    """Accept True/False, 1/0, 'on'/'off', 'yes'/'no', 'true'/'false'. Default when missing/None."""
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    s = str(value).strip().lower()
    if s in ("on", "true", "yes", "y", "1"):
        return True
    if s in ("off", "false", "no", "n", "0", ""):
        # "" treated as False here; caller decides default for missing keys via default arg
        return False
    return default


def _wildcard_match(text: str, pattern: Optional[str]) -> bool:
    """
    Wildcard match where '*' = any sequence (incl. empty), '?' = single char.
    Pattern None/""/"*" means allow-all (default).
    """
    import fnmatch
    if pattern is None:
        return True
    pat = str(pattern)
    if pat in ("", "*"):
        return True
    return fnmatch.fnmatch(text, pat)


def _match_top_folder(dirname: str, core: str, prefix_allow: bool, suffix_allow: bool,
                       prefix_pat: Optional[str], suffix_pat: Optional[str]) -> bool:
    """
    Match a top-level folder name against the expected number 'core'.

    - both off: dirname == core (exact, preserves legacy behaviour)
    - prefix off + suffix on: dirname must START WITH core; trailing part must match suffix_pat
    - prefix on + suffix off: dirname must END WITH core; leading part must match prefix_pat
    - both on: dirname must CONTAIN core; leading/trailing parts must match their patterns.
      '26X0009' therefore never matches core '260009' (no contiguous occurrence).
    """
    if not prefix_allow and not suffix_allow:
        return dirname == core
    if not prefix_allow and suffix_allow:
        if not dirname.startswith(core):
            return False
        return _wildcard_match(dirname[len(core):], suffix_pat)
    if prefix_allow and not suffix_allow:
        if not dirname.endswith(core):
            return False
        return _wildcard_match(dirname[:len(dirname) - len(core)], prefix_pat)
    # both on: need core as contiguous substring
    idx = dirname.find(core)
    while idx != -1:
        pre = dirname[:idx]
        suf = dirname[idx + len(core):]
        if _wildcard_match(pre, prefix_pat) and _wildcard_match(suf, suffix_pat):
            return True
        idx = dirname.find(core, idx + 1)
    return False


def _build_folders(cfg: Dict) -> List[Path]:
    root = Path(cfg["pdf_root"])  # Pathlib handles separators & spaces safely
    fr = cfg.get("folder_range", {})
    start = int(fr.get("start", 0))
    end = int(fr.get("end", -1))
    step = int(fr.get("step", 1))
    pad = int(fr.get("pad", 0))
    # New options (all default OFF / non-recursive to preserve legacy behaviour)
    recursive = _parse_on_off(fr.get("recursive", fr.get("recursive_allow", False)), default=False)
    prefix_allow = _parse_on_off(fr.get("prefix_allow", fr.get("prefix", False) if isinstance(fr.get("prefix"), bool) else False), default=False)
    suffix_allow = _parse_on_off(fr.get("suffix_allow", fr.get("suffix", False) if isinstance(fr.get("suffix"), bool) else False), default=False)
    # Optional wildcard filters for the affix parts ("*" = allow anything, "*XXX*" = must contain XXX).
    # Only meaningful when the corresponding *_allow is on; ignored otherwise.
    prefix_pat = fr.get("prefix_pattern", fr.get("prefix_filter", "*"))
    suffix_pat = fr.get("suffix_pattern", fr.get("suffix_filter", "*"))
    # Back-compat: if user sets "prefix": "<pattern>" as a string, treat it as the filter + imply allow.
    if isinstance(fr.get("prefix"), str):
        prefix_pat = fr.get("prefix")
        if fr.get("prefix_allow", None) is None:
            prefix_allow = True
    if isinstance(fr.get("suffix"), str):
        suffix_pat = fr.get("suffix")
        if fr.get("suffix_allow", None) is None:
            suffix_allow = True

    if end < start:
        rng = range(start, end - 1, -abs(step))
    else:
        rng = range(start, end + 1, abs(step))

    need_discovery = prefix_allow or suffix_allow
    # List immediate sub-directories once when affix matching is needed
    existing_dirs: List[Path] = []
    if need_discovery:
        try:
            if root.is_dir():
                existing_dirs = sorted([p for p in root.iterdir() if p.is_dir()], key=lambda p: p.name)
        except Exception:
            existing_dirs = []

    top_folders: List[Path] = []
    for n in rng:
        core = str(n).zfill(pad) if pad else str(n)
        if not need_discovery:
            top_folders.append(root / core)
            continue
        matched = [d for d in existing_dirs
                   if _match_top_folder(d.name, core, prefix_allow, suffix_allow, prefix_pat, suffix_pat)]
        if matched:
            top_folders.extend(matched)
        else:
            # Placeholder so preflight / SKIP messages still report the missing number
            top_folders.append(root / core)

    if not recursive:
        return top_folders

    # Full recursion: top folder itself + every descendant directory, sorted for determinism.
    # Affix rules apply ONLY to the top level; subfolders are included unconditionally.
    all_folders: List[Path] = []
    for top in top_folders:
        all_folders.append(top)
        try:
            if top.is_dir():
                for sub in sorted([p for p in top.rglob("*") if p.is_dir()], key=lambda p: str(p).lower()):
                    all_folders.append(sub)
        except Exception:
            continue
    # Dedupe while preserving order (resolves case where two tops overlap)
    deduped: List[Path] = []
    seen_resolved = set()
    for p in all_folders:
        try:
            key = str(p.resolve()).lower()
        except Exception:
            key = str(p).lower()
        if key not in seen_resolved:
            seen_resolved.add(key)
            deduped.append(p)
    return deduped


def _settings_string(page_range: Optional[str], job: Dict) -> str:
    parts: List[str] = []
    if page_range and page_range.strip():
        parts.append(page_range.strip())

    # scaling
    scale = _SCALING_TOKEN.get(str(job.get("scaling", "")).lower() or None)
    if scale:
        parts.append(scale)

    # orientation
    orient = _ORIENT_TOKEN.get(str(job.get("orientation", "")).lower() or None)
    if orient:
        parts.append(orient)

    # duplex
    duplex = _DUPLEX_TOKEN.get(str(job.get("duplex", "")).lower() or None)
    if duplex:
        parts.append(duplex)

    # paper
    paper = job.get("paper_size") or job.get("paper")
    if paper:
        pkey = str(paper).lower()
        if pkey in _SUMATRA_PAPER:
            parts.append(f"paper={_SUMATRA_PAPER[pkey]}")

    # copies: handled by caller (loop) for reliability per job-range
    return ",".join(parts)


def _print_with_sumatra(sumatra: Path, pdf: Path, printer: Optional[str], settings: str, copies: int = 1) -> None:
    base_cmd = [str(sumatra), "-silent"]
    if printer:
        base_cmd += ["-print-to", printer]
    else:
        base_cmd += ["-print-to-default"]
    if settings:
        base_cmd += ["-print-settings", settings]
    base_cmd.append(str(pdf))

    # Run N times for copies (spoolers/drivers handle this more consistently per job-range)
    for _ in range(max(1, int(copies))):
        cp = subprocess.run(base_cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if cp.returncode != 0:
            raise RuntimeError(f"SumatraPDF print failed (rc={cp.returncode}): {cp.stderr or cp.stdout}")


# -------------------------------------------------------------------------------------------------
# Blank token support
# -------------------------------------------------------------------------------------------------
def _make_blank_pdf(target: Path, paper: str = "A4", orientation: str = "portrait", pages: int = 1):
    if not _REPORTLAB_OK:
        raise RuntimeError("'blank' token requires reportlab: pip install reportlab")
    size = _SIZE_MAP.get((paper or "A4").lower())
    if not size:
        size = A4
    if (orientation or "portrait").lower() == "landscape":
        size = (size[1], size[0])
    c = canvas.Canvas(str(target), pagesize=size)
    for _ in range(max(1, int(pages))):
        c.showPage()
    c.save()


def _print_blank_token(sumatra: Path, printer: Optional[str], job: Dict, tmp_dir: Path) -> None:
    """
    Print a blank 'sheet' token.
    - If job duplex is on (long/short), print 2 blank pages → both sides blank on one sheet.
    - Otherwise, print 1 blank page.
    """
    duplex = (job.get("duplex") or "").lower()
    needs_two_pages = duplex in ("long", "duplexlong", "short", "duplexshort")
    paper = job.get("paper_size") or job.get("paper") or "A4"
    orientation = job.get("orientation") or "portrait"
    page_count = 2 if needs_two_pages else 1
    blank_pdf = tmp_dir / f"_blank_{paper}_{orientation}_{page_count}.pdf"
    _make_blank_pdf(blank_pdf, paper=paper, orientation=orientation, pages=page_count)

    # Build minimal settings for Sumatra: ensure no scaling; keep paper/orientation.
    blank_job = {
        "paper_size": paper,
        "orientation": orientation,
        "scaling": "actual",  # maps to 'noscale'
        "duplex": job.get("duplex"),  # preserve duplex so the driver uses the correct mode
    }
    settings = _settings_string("", blank_job)
    # Always 1 copy for the blank token (exactly one sheet separator)
    _print_with_sumatra(sumatra, blank_pdf, printer, settings, copies=1)


# -------------------------------------------------------------------------------------------------
# Open-ended range resolver
# -------------------------------------------------------------------------------------------------
def _expand_open_ended_ranges(range_text: str, pdf_path: Path) -> str:
    """
    For a pages token like "5-" or combined tokens like "1-4,5-,odd",
    expand any open-ended sub-range "N-" to "N-<last>" using PyPDF2 to
    read the actual page count. All other parts are returned unchanged.

    If PyPDF2 is unavailable or reading fails, returns the original text.
    """
    s = (range_text or "").strip()
    if not s:
        return s

    if not _PYPDF2_OK:
        return s

    # Read page count once
    try:
        with pdf_path.open('rb') as fh:
            last = len(PdfReader(fh).pages)
    except Exception:
        return s

    parts = [p.strip() for p in s.split(',') if p is not None]
    out: List[str] = []
    for p in parts:
        m = re.fullmatch(r'(\d+)-', p)
        if m:
            start_n = int(m.group(1))
            if start_n <= last:
                out.append(f"{start_n}-{last}")
            else:
                out.append(p)
        else:
            out.append(p)
    return ",".join(out)


# -------------------------------------------------------------------------------------------------
# Config loader
# -------------------------------------------------------------------------------------------------
def _load_config(json_file: Path) -> Dict:
    if not json_file.exists():
        raise FileNotFoundError(f"{json_file} not found")

    raw = json_file.read_text(encoding="utf-8")
    clean = _strip_json_comments(raw)  # allow // and /* */ in JSON
    return json.loads(clean)


# -------------------------------------------------------------------------------------------------
# Preflight check for file existence
# -------------------------------------------------------------------------------------------------
def _preflight_missing_files(cfg: Dict) -> Tuple[List[Path], List[Path]]:
    """
    Build the target folders from cfg and verify that every job filename exists
    in every target folder. Return (folders, missing_paths).
    """
    folders = _build_folders(cfg)
    jobs = cfg.get("jobs", {})
    missing: List[Path] = []

    for folder in folders:
        for pdf_name in jobs.keys():
            p = folder / pdf_name
            if not p.exists():
                missing.append(p)

    return folders, missing


def _ask_continue_on_missing(missing: List[Path]) -> bool:
    """Print a list of missing files and ask the user to continue."""
    print("\n*** PRE-FLIGHT CHECK: Missing files detected ***")
    for p in missing:
        print(f"  - {p}")
    print(f"Total missing: {len(missing)}")
    ans = input("Continue printing anyway? (y/N): ").strip().lower()
    return ans in ("y", "yes")


# -------------------------------------------------------------------------------------------------
# Main dispatcher
# -------------------------------------------------------------------------------------------------
def main(argv=None) -> int:
    args = _parse_args(argv)
    # --guide/--guild: show help content + create dummy setting JSON, then exit
    if getattr(args, "guide", False):
        return _run_guide(_make_parser())
    json_file = Path(args.config)  # Relative to current working directory

    if not json_file.exists():
        print(f"{json_file} not found – nothing to do.")
        return 1

    try:
        cfg = _load_config(json_file)
    except Exception as e:
        print(f"ERROR parsing {json_file.name}: {e}")
        return 1

    sumatra_path = _find_sumatra(cfg.get("sumatra_path"))
    if not sumatra_path:
        print("ERROR: SumatraPDF.exe not found. Install it or set 'sumatra_path' in the config JSON.")
        return 2

    jobs = cfg.get("jobs", {})
    if not jobs:
        print("No jobs defined in JSON.")
        return 0

    # ---- Preflight handling ----
    folders, missing = _preflight_missing_files(cfg)

    if args.pass_check:
        print("Pre-flight check skipped due to -p/--pass_check flag.\n")
    else:
        if missing:
            if getattr(args, "fail_on_missing", False):
                # Fail fast: list all and exit with code 4
                print("\n*** PRE-FLIGHT CHECK: Missing files detected (fail fast) ***")
                for p in missing:
                    print(f"  - {p}")
                print(f"Total missing: {len(missing)}")
                return 4
            elif getattr(args, "only_existing", False):
                # Proceed automatically, but inform once
                print(f"Pre-flight: {len(missing)} missing file(s) will be skipped silently due to -e/--only_existing.\n")
            else:
                # Default behavior: prompt the user
                if not _ask_continue_on_missing(missing):
                    print("Aborted by user due to missing files.")
                    return 3
                print("Continuing despite missing files...\n")
        else:
            print("Pre-flight check: all files present. Proceeding to print...\n")

    # ---- Printing loop ----
    silent_skip = bool(getattr(args, "only_existing", False))
    for folder in folders:
        if not folder.exists():
            print(f"SKIP – folder not found: {folder}")
            continue

        for pdf_name, job in jobs.items():
            pdf_path = folder / pdf_name
            if not pdf_path.exists():
                if not silent_skip:
                    print(f"SKIP – file not found: {pdf_path}")
                continue

            printer = job.get("printer")  # may be None to use default
            copies = int(job.get("copies", 1))

            with TemporaryDirectory() as _tmp:
                tmp_dir = Path(_tmp)
                page_ranges: List[str] = job.get("pages", []) or [""]

                for page_range in page_ranges:
                    token = (page_range or "").strip().lower()

                    if token == "blank":
                        try:
                            _print_blank_token(sumatra_path, printer, job, tmp_dir)
                            target_prn = printer or "<default>"
                            print(f"Queued <BLANK SHEET> → {target_prn}")
                        except Exception as e:
                            print(f"ERROR printing <BLANK SHEET> → {printer or '<default>'}: {e}")
                        continue

                    # Normal page range (including "", which means all pages)
                    resolved_range = _expand_open_ended_ranges(page_range, pdf_path)
                    settings = _settings_string(resolved_range, job)

                    try:
                        _print_with_sumatra(sumatra_path, pdf_path, printer, settings, copies)
                        rng_label = resolved_range.strip() if resolved_range.strip() else "all"
                        target_prn = printer or "<default>"
                        print(f"Queued {pdf_path.parent.name}\\{pdf_path.name} pages={rng_label} copies={copies} → {target_prn}")
                    except Exception as e:
                        print(f"ERROR printing {pdf_path.name} (range='{page_range}') → {printer or '<default>'}: {e}")

    print("All ranges queued – check Windows print queue.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))