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
        try:
            dummy.write_text(_dummy_config_text(), encoding="utf-8")
            if dummy.stat().st_size == 0:
                raise OSError("dummy config written empty")
        except Exception as exc:
            print(f"ERROR creating dummy setting JSON {dummy}: {exc}")
            return 1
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


class PrintGuardError(ValueError):
    """A print instruction that would print nothing/wrong output.

    Raised in pre-flight, before anything is spooled, with a
    user-facing message naming the cause.  (Local to this CLI so it
    stays runnable standalone; the GUI imports it via this engine.)
    """


def _pdf_page_count(path) -> int:
    """Page count via pypdf/PyPDF2; raises on unreadable input."""
    reader_cls = None
    try:
        from pypdf import PdfReader as reader_cls
    except Exception:
        if _PYPDF2_OK:
            reader_cls = PdfReader
    if reader_cls is None:
        raise PrintGuardError(
            "Cannot verify %s: install pypdf (pip install pypdf) so "
            "page counts/ranges can be checked before printing."
            % Path(path).name)
    with open(path, "rb") as fh:
        reader = reader_cls(fh)
        return len(reader.pages)


def _validate_copies(value, label="Copies", maximum=999) -> int:
    if isinstance(value, bool) or value is None:
        raise PrintGuardError(
            "%s must be a whole number between 1 and %d (got %r)."
            % (label, maximum, value))
    if isinstance(value, float):
        if not value.is_integer():
            raise PrintGuardError(
                "%s must be a whole number between 1 and %d (got %r)."
                % (label, maximum, value))
        value = int(value)
    if isinstance(value, str):
        text = value.strip()
        if not text.isdigit():
            raise PrintGuardError(
                "%s must be a whole number between 1 and %d (got %r)."
                % (label, maximum, value))
        value = int(text)
    if not isinstance(value, int) or not (1 <= value <= maximum):
        raise PrintGuardError(
            "%s must be a whole number between 1 and %d (got %r)."
            % (label, maximum, value))
    return value


def _list_printers() -> List[str]:
    """Enumerated Windows printers ([] when enumeration unavailable)."""
    try:
        import win32print  # type: ignore
        flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
        return sorted({p[2] for p in win32print.EnumPrinters(flags)})
    except Exception:
        pass
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "(Get-Printer).Name"],
            capture_output=True, text=True, timeout=25)
        return sorted({line.strip() for line in result.stdout.splitlines()
                       if line.strip()})
    except Exception:
        return []


def _default_printer() -> Optional[str]:
    try:
        import win32print  # type: ignore
        return win32print.GetDefaultPrinter() or None
    except Exception:
        pass
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-CimInstance Win32_Printer | Where-Object Default).Name"],
            capture_output=True, text=True, timeout=25)
        names = [line.strip() for line in result.stdout.splitlines()
                 if line.strip()]
        return names[0] if names else None
    except Exception:
        return None


def _validate_printer(printer, enumerated=None, default=None):
    """Return the canonical printer name, or None for the default.

    A typo'd printer is rejected against the enumerated list; an
    empty/default printer is rejected when no default printer can
    be found.  When enumeration itself is unavailable, an explicit
    printer cannot be verified and is rejected rather than spooled
    into the void.  Callers may inject enumerated/default (tests).
    """
    if printer is not None and not isinstance(printer, str):
        raise PrintGuardError(
            "Printer must be a name or null (got %r)." % (printer,))
    name = (printer or "").strip()
    if enumerated is None:
        enumerated = _list_printers()
    if not name:
        if default is None:
            default = _default_printer()
        if not default:
            raise PrintGuardError(
                "No printer was specified and no default printer "
                "could be found - nothing would print. Set a default "
                "printer or name one in the job.")
        return None
    if not enumerated:
        raise PrintGuardError(
            "Cannot verify printer %r: no printers could be "
            "enumerated on this machine - nothing was spooled."
            % name)
    for candidate in enumerated:
        if candidate.lower() == name.lower():
            return candidate
    raise PrintGuardError(
        "Printer %r is not an installed printer (installed: %s) - "
        "nothing was spooled." % (name, ", ".join(enumerated)))


def _parse_page_entry(entry, page_count, label="Pages"):
    """Validate one pages entry against a document's page count.

    Returns a list of job dicts: {"kind": "blank"} or
    {"kind": "range", "settings": resolved_token, "pages": set}.
    An entry may contain comma sub-tokens ("7,9"); duplicates
    within one entry are rejected (use copies for repeats).
    Explicit "" means all pages (documented); empty sub-tokens,
    out-of-range/reversed ranges and 'even' on a 1-page document
    are rejected by name.
    """
    if not isinstance(entry, str):
        raise PrintGuardError(
            "%s entries must be strings (got %r)." % (label, entry))
    if page_count is not None and page_count < 1:
        raise PrintGuardError(
            "%s: the document has 0 pages - nothing to print." % label)
    text = entry.strip()
    if text == "":
        return [{"kind": "range", "settings": "",
                 "pages": set(range(1, (page_count or 0) + 1))}]
    jobs = []
    seen_pages = set()
    for raw in text.split(","):
        tok = raw.strip().lower()
        if not tok:
            raise PrintGuardError(
                "%s entry %r contains an empty item (,, or a "
                "trailing comma)." % (label, entry))
        if tok == "blank":
            jobs.append({"kind": "blank", "settings": "blank",
                         "pages": set()})
            continue
        if tok in ("odd", "even"):
            if page_count is not None:
                pages = {n for n in range(1, page_count + 1)
                         if (n % 2 == 1) == (tok == "odd")}
                if not pages:
                    raise PrintGuardError(
                        "%s entry %r selects no pages in a %d-page "
                        "document." % (label, tok, page_count))
            else:
                pages = set()
            if seen_pages & pages:
                raise PrintGuardError(
                    "%s entry %r selects page(s) %s twice - use "
                    "copies for repeats."
                    % (label, entry, sorted(seen_pages & pages)))
            seen_pages |= pages
            jobs.append({"kind": "range", "settings": tok,
                         "pages": pages})
            continue
        m = re.fullmatch(r"(\d+)(?:-(\d*))?", tok)
        if not m:
            raise PrintGuardError(
                "%s entry %r is not a valid page/range (use '1', "
                "'1-3', '5-', 'odd', 'even' or 'blank')."
                % (label, tok))
        start = int(m.group(1))
        if m.group(2) is None:
            end = start
            resolved = str(start)
        elif m.group(2) == "":
            if page_count is None:
                raise PrintGuardError(
                    "%s entry %r cannot be resolved without the "
                    "document's page count." % (label, tok))
            end = page_count
            resolved = "%d-%d" % (start, end)
        else:
            end = int(m.group(2))
            resolved = "%d-%d" % (start, end)
        if start < 1:
            raise PrintGuardError(
                "%s entry %r: page numbers start at 1." % (label, tok))
        if end < start:
            raise PrintGuardError(
                "%s entry %r is reversed (%d-%d) or starts after "
                "the last page (%s) - it would print nothing."
                % (label, tok, start, end, page_count))
        if page_count is not None and end > page_count:
            raise PrintGuardError(
                "%s entry %r is outside the document (%d page(s)) - "
                "it would print nothing or the wrong pages."
                % (label, tok, page_count))
        pages = set(range(start, end + 1))
        if seen_pages & pages:
            raise PrintGuardError(
                "%s entry %r selects page(s) %s twice - use copies "
                "for repeats."
                % (label, entry, sorted(seen_pages & pages)))
        seen_pages |= pages
        jobs.append({"kind": "range", "settings": resolved,
                     "pages": pages})
    if not jobs:
        raise PrintGuardError("%s entry %r selects nothing."
                              % (label, entry))
    return jobs


_JOB_KEYS = {"pages", "paper_size", "paper", "scaling", "duplex",
             "orientation", "copies", "printer"}


def _validate_job(job, label="Job"):
    """Validate one job's settings (not page-count-dependent parts)."""
    if not isinstance(job, dict):
        raise PrintGuardError("%s must be an object (got %r)."
                              % (label, job))
    unknown = sorted(set(job) - _JOB_KEYS)
    if unknown:
        raise PrintGuardError(
            "%s has unknown setting(s) %s - they would be silently "
            "ignored. Valid settings: %s."
            % (label, ", ".join(unknown), ", ".join(sorted(_JOB_KEYS))))
    pages = job.get("pages")
    if pages is None:
        raise PrintGuardError(
            "%s has no 'pages' list - missing pages no longer means "
            "'all pages'. Use [''] explicitly for all pages." % label)
    if isinstance(pages, str) or not isinstance(pages, (list, tuple)):
        raise PrintGuardError(
            "%s 'pages' must be a list of strings such as "
            "['1-3', 'blank'] (got %r)." % (label, pages))
    if len(pages) == 0:
        raise PrintGuardError(
            "%s 'pages' is empty - nothing would print. Use [''] "
            "explicitly for all pages." % label)
    for entry in pages:
        # Grammar check without a page count where possible; blank
        # and odd/even/number forms are checked again per document.
        if not isinstance(entry, str):
            raise PrintGuardError(
                "%s 'pages' entries must be strings (got %r)."
                % (label, entry))
        if entry.strip() == "" and len(pages) > 1:
            raise PrintGuardError(
                "%s 'pages' mixes '' (all pages) with other "
                "entries - the other pages would print twice."
                % label)
    paper = job.get("paper_size", job.get("paper"))
    if paper is not None and str(paper).lower() not in _SUMATRA_PAPER:
        raise PrintGuardError(
            "%s paper_size %r is not valid - use one of: %s."
            % (label, paper, ", ".join(sorted(_SUMATRA_PAPER))))
    for key, table in (("scaling", _SCALING_TOKEN),
                       ("duplex", _DUPLEX_TOKEN),
                       ("orientation", _ORIENT_TOKEN)):
        value = job.get(key)
        if value is not None and str(value).lower() not in table:
            raise PrintGuardError(
                "%s %s %r is not valid - use one of: %s."
                % (label, key, value,
                   ", ".join(sorted(k for k in table if k))))
    _validate_copies(job.get("copies", 1), label + " copies")
    printer = job.get("printer")
    if printer is not None and not isinstance(printer, str):
        raise PrintGuardError(
            "%s printer must be a name or null (got %r)."
            % (label, printer))
    return job


def _validate_config(cfg):
    """Schema-validate the whole config before anything is spooled."""
    if not isinstance(cfg, dict):
        raise PrintGuardError("Config must be a JSON object.")
    unknown = sorted(set(cfg) - {"sumatra_path", "pdf_root",
                                 "folder_range", "jobs"})
    if unknown:
        raise PrintGuardError(
            "Config has unknown key(s) %s - they would be silently "
            "ignored." % ", ".join(unknown))
    if cfg.get("sumatra_path") is not None and \
            not isinstance(cfg.get("sumatra_path"), str):
        raise PrintGuardError("'sumatra_path' must be a string path.")
    pdf_root = cfg.get("pdf_root")
    if not isinstance(pdf_root, str) or not pdf_root.strip():
        raise PrintGuardError(
            "Config 'pdf_root' is missing or blank - no folders "
            "could be found.")
    fr = cfg.get("folder_range")
    if not isinstance(fr, dict):
        raise PrintGuardError(
            "Config 'folder_range' is missing - it no longer "
            "defaults to folders 0/-1. Set start/end explicitly.")
    unknown_fr = sorted(set(fr) - {
        "start", "end", "step", "pad", "recursive", "recursive_allow",
        "prefix_allow", "suffix_allow", "prefix", "suffix",
        "prefix_pattern", "suffix_pattern", "prefix_filter",
        "suffix_filter"})
    if unknown_fr:
        raise PrintGuardError(
            "'folder_range' has unknown key(s) %s."
            % ", ".join(unknown_fr))
    for key in ("start", "end"):
        value = fr.get(key)
        if isinstance(value, bool) or not isinstance(value, int):
            raise PrintGuardError(
                "'folder_range.%s' must be a whole number (got %r)."
                % (key, value))
    step = fr.get("step", 1)
    if isinstance(step, bool) or not isinstance(step, int) or step == 0:
        raise PrintGuardError(
            "'folder_range.step' must be a non-zero whole number "
            "(got %r)." % (step,))
    pad = fr.get("pad", 0)
    if isinstance(pad, bool) or not isinstance(pad, int) \
            or not (0 <= pad <= 20):
        raise PrintGuardError(
            "'folder_range.pad' must be between 0 and 20 (got %r)."
            % (pad,))
    folder_count = abs(fr["end"] - fr["start"]) // abs(step) + 1
    if folder_count > 10000:
        raise PrintGuardError(
            "'folder_range' spans %d folders - refusing a runaway "
            "print run. Narrow start/end/step." % folder_count)
    for key in ("recursive", "recursive_allow", "prefix_allow",
                "suffix_allow"):
        value = fr.get(key)
        if value is not None and not isinstance(value, bool) and \
                str(value).strip().lower() not in (
                    "on", "off", "true", "false", "yes", "no", "y",
                    "n", "1", "0", ""):
            raise PrintGuardError(
                "'folder_range.%s' must be on/off (got %r)."
                % (key, value))
    jobs = cfg.get("jobs")
    if not isinstance(jobs, dict) or not jobs:
        raise PrintGuardError(
            "No jobs defined in JSON - nothing would print.")
    for pdf_name, job in jobs.items():
        if not isinstance(pdf_name, str) or not pdf_name.strip():
            raise PrintGuardError(
                "Job filename %r is blank - it would match the "
                "folder itself." % (pdf_name,))
        name_path = Path(pdf_name)
        if name_path.is_absolute() or ".." in name_path.parts:
            raise PrintGuardError(
                "Job filename %r escapes pdf_root - use a plain "
                "relative PDF filename." % pdf_name)
        if not pdf_name.lower().endswith(".pdf"):
            raise PrintGuardError(
                "Job filename %r does not end in .pdf." % pdf_name)
        _validate_job(job, "Job %r" % pdf_name)
    return cfg


def _build_folders(cfg: Dict) -> List[Path]:
    if not isinstance(cfg, dict) or not str(cfg.get("pdf_root") or "").strip():
        raise PrintGuardError("Config 'pdf_root' is missing or blank.")
    if not isinstance(cfg.get("folder_range"), dict):
        raise PrintGuardError(
            "Config 'folder_range' is missing - it no longer "
            "defaults to folders 0/-1.")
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
    """SumatraPDF print-settings string; invalid values are rejected
    by name instead of silently dropped to driver defaults."""
    if not isinstance(job, dict):
        raise PrintGuardError("Job settings must be an object.")
    parts: List[str] = []
    if page_range and page_range.strip():
        token = page_range.strip()
        if any(ch in token for ch in " \t\r\n;"):
            raise PrintGuardError(
                "Page range %r contains invalid characters." % token)
        parts.append(token)
    for key, table in (("scaling", _SCALING_TOKEN),
                       ("orientation", _ORIENT_TOKEN),
                       ("duplex", _DUPLEX_TOKEN)):
        value = job.get(key)
        if value is None:
            continue
        token = table.get(str(value).lower())
        if token is None:
            if str(value).lower() in table:
                continue
            raise PrintGuardError(
                "%s %r is not valid - use one of: %s."
                % (key, value, ", ".join(sorted(k for k in table if k))))
        parts.append(token)
    paper = job.get("paper_size") or job.get("paper")
    if paper:
        pkey = str(paper).lower()
        if pkey not in _SUMATRA_PAPER:
            raise PrintGuardError(
                "paper_size %r is not valid - use one of: %s."
                % (paper, ", ".join(sorted(_SUMATRA_PAPER))))
        parts.append(f"paper={_SUMATRA_PAPER[pkey]}")
    return ",".join(parts)


def _print_with_sumatra(sumatra: Path, pdf: Path, printer: Optional[str], settings: str, copies: int = 1) -> int:
    """Send copies via SumatraPDF; return the number sent.

    SumatraPDF is external/user-installed and never bundled: a
    missing executable is a clear rejection, not a silent skip.
    A failure part-way through copies names how many were already
    sent, so a re-run does not blindly duplicate them.
    """
    copies = _validate_copies(copies)
    if not sumatra or not Path(sumatra).is_file():
        raise PrintGuardError(
            "SumatraPDF was not found (%s). Install SumatraPDF or "
            "set 'sumatra_path' - it is not bundled with this tool."
            % (sumatra,))
    if not pdf or not Path(pdf).is_file():
        raise PrintGuardError("PDF to print not found: %s" % (pdf,))
    base_cmd = [str(sumatra), "-silent"]
    if printer:
        base_cmd += ["-print-to", printer]
    else:
        base_cmd += ["-print-to-default"]
    if settings:
        base_cmd += ["-print-settings", settings]
    base_cmd.append(str(pdf))
    sent = 0
    for copy_no in range(1, copies + 1):
        cp = subprocess.run(base_cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if cp.returncode != 0:
            raise RuntimeError(
                "SumatraPDF print failed on copy %d of %d "
                "(%d already sent, rc=%d): %s"
                % (copy_no, copies, sent, cp.returncode,
                   cp.stderr or cp.stdout))
        sent += 1
    return sent


# -------------------------------------------------------------------------------------------------
# Blank token support
# -------------------------------------------------------------------------------------------------
def _make_blank_pdf(target: Path, paper: str = "A4", orientation: str = "portrait", pages: int = 1):
    if not _REPORTLAB_OK:
        raise RuntimeError("'blank' token requires reportlab: pip install reportlab")
    size = _SIZE_MAP.get((paper or "").lower())
    if not size:
        raise PrintGuardError(
            "Blank sheet paper %r is not valid - use one of: %s."
            % (paper, ", ".join(sorted(_SIZE_MAP))))
    orient = (orientation or "").lower()
    if orient not in ("portrait", "landscape"):
        raise PrintGuardError(
            "Blank sheet orientation %r is not valid." % (orientation,))
    if orient == "landscape":
        size = (size[1], size[0])
    pages = _validate_copies(pages, "Blank sheet pages", maximum=99)
    c = canvas.Canvas(str(target), pagesize=size)
    for _ in range(pages):
        c.showPage()
    c.save()
    if _pdf_page_count(target) != pages:
        raise PrintGuardError(
            "Blank sheet PDF %s does not have %d page(s)."
            % (target, pages))


def _print_blank_token(sumatra: Path, printer: Optional[str], job: Dict, tmp_dir: Path, copies: int = 1) -> int:
    """
    Print a blank 'sheet' token, honouring copies.
    - Duplex (long/short/generic): 2 blank pages per sheet.
    - Otherwise: 1 blank page per sheet.
    Independent of any source PDF: a missing/corrupt source or a
    grayscale failure must not block the blank separator.
    """
    copies = _validate_copies(copies)
    duplex = (job.get("duplex") or "").lower()
    if duplex and duplex not in _DUPLEX_TOKEN:
        raise PrintGuardError("duplex %r is not valid." % (job.get("duplex"),))
    needs_two_pages = duplex in ("long", "duplexlong", "short",
                                 "duplexshort", "duplex")
    paper = job.get("paper_size") or job.get("paper") or "A4"
    orientation = job.get("orientation") or "portrait"
    page_count = 2 if needs_two_pages else 1
    blank_pdf = tmp_dir / f"_blank_{paper}_{orientation}_{page_count}.pdf"
    _make_blank_pdf(blank_pdf, paper=paper, orientation=orientation, pages=page_count)
    blank_job = {
        "paper_size": paper,
        "orientation": orientation,
        "scaling": "actual",
        "duplex": job.get("duplex"),
    }
    settings = _settings_string("", blank_job)
    return _print_with_sumatra(sumatra, blank_pdf, printer, settings,
                               copies=copies)


# -------------------------------------------------------------------------------------------------
# Open-ended range resolver
# -------------------------------------------------------------------------------------------------
def _expand_open_ended_ranges(range_text: str, pdf_path: Path) -> str:
    """Expand 'N-' to 'N-<last>'; unresolvable ranges are rejected.

    Previously an unresolvable/out-of-range open-ended range was
    passed through verbatim and SumatraPDF silently printed
    nothing.  Validation is shared with _parse_page_entry.
    """
    s = (range_text or "").strip()
    if not s:
        return s
    if not Path(pdf_path).is_file():
        raise PrintGuardError("PDF not found: %s" % (pdf_path,))
    page_count = _pdf_page_count(pdf_path)
    jobs = _parse_page_entry(s, page_count)
    return ",".join(job["settings"] for job in jobs)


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
            if not p.is_file():
                missing.append(p)

    return folders, missing


def _ask_continue_on_missing(missing: List[Path]) -> bool:
    """Print a list of missing files and ask the user to continue."""
    print("\n*** PRE-FLIGHT CHECK: Missing files detected ***")
    for p in missing:
        print(f"  - {p}")
    print(f"Total missing: {len(missing)}")
    try:
        ans = input("Continue printing anyway? (y/N): ").strip().lower()
    except EOFError:
        print("No answer available (stdin closed) - aborting.")
        return False
    return ans in ("y", "yes")


# -------------------------------------------------------------------------------------------------
# Main dispatcher
# -------------------------------------------------------------------------------------------------
def main(argv=None) -> int:
    """Exit codes: 0 all sent; 1 config missing/unparseable/guide
    write failure; 2 config/instruction validation or SumatraPDF
    missing; 3 aborted at the missing-files prompt; 4 -f missing
    files; 5 queued=0, or any error/skip (partial/total failure).
    """
    args = _parse_args(argv)
    if getattr(args, "guide", False):
        return _run_guide(_make_parser())
    flags = [name for name, on in (
        ("-p/--pass_check", args.pass_check),
        ("-f/--fail_on_missing", args.fail_on_missing),
        ("-e/--only_existing", args.only_existing)) if on]
    if len(flags) > 1:
        print("ERROR: conflicting flags %s - choose only one of "
              "-p, -f, -e. Nothing was printed." % ", ".join(flags))
        return 2
    json_file = Path(args.config)
    if not json_file.exists():
        print(f"{json_file} not found - nothing to do.")
        return 1
    try:
        cfg = _load_config(json_file)
    except Exception as e:
        print(f"ERROR parsing {json_file.name}: {e}")
        return 1
    try:
        _validate_config(cfg)
    except PrintGuardError as e:
        print(f"ERROR in config {json_file.name}: {e}")
        return 2
    explicit_sumatra = cfg.get("sumatra_path")
    if explicit_sumatra and not Path(explicit_sumatra).is_file():
        print("ERROR: SumatraPDF was not found at the configured "
              f"'sumatra_path' ({explicit_sumatra}). Install "
              "SumatraPDF or fix the path - it is not bundled.")
        return 2
    sumatra_path = _find_sumatra(explicit_sumatra)
    if not sumatra_path:
        print("ERROR: SumatraPDF.exe not found. Install it or set "
              "'sumatra_path' in the config JSON - it is not bundled "
              "with this tool.")
        return 2
    jobs = cfg["jobs"]
    try:
        folders = _build_folders(cfg)
    except PrintGuardError as e:
        print(f"ERROR in config {json_file.name}: {e}")
        return 2
    if not folders:
        print("ERROR: folder_range produced no folders - nothing "
              "would print.")
        return 2

    # ---- Pre-flight plan: validate everything knowable before the
    # prompt and before spooling a single sheet.  Instruction
    # defects (invalid range for a present document, typo'd
    # printer) reject the whole run; missing/corrupt/0-page items
    # are counted skipped/failed per item.  Blank sheets are
    # independent of their source file.
    enumerated = _list_printers()
    default_printer = _default_printer()
    plan = []          # dicts to spool
    missing = []       # Paths
    skipped = 0        # missing + 0-page entries
    errors = 0         # corrupt entries (pre-flight)
    instruction_errors = []
    printer_cache = {}
    for folder in folders:
        for pdf_name, job in jobs.items():
            pdf_path = folder / pdf_name
            label = "Job %r in %s" % (pdf_name, folder)
            copies = _validate_copies(job.get("copies", 1),
                                      label + " copies")
            printer_key = job.get("printer")
            if printer_key not in printer_cache:
                try:
                    printer_cache[printer_key] = _validate_printer(
                        printer_key, enumerated=enumerated,
                        default=default_printer)
                except PrintGuardError as exc:
                    printer_cache[printer_key] = exc
            printer = printer_cache[printer_key]
            if isinstance(printer, PrintGuardError):
                instruction_errors.append("%s: %s" % (label, printer))
                continue
            if not pdf_path.is_file():
                missing.append(pdf_path)
                for entry in job["pages"]:
                    if isinstance(entry, str) and \
                            entry.strip().lower() == "blank":
                        plan.append({"kind": "blank", "job": job,
                                     "printer": printer,
                                     "copies": copies,
                                     "label": "<BLANK SHEET>"})
                    else:
                        skipped += 1
                continue
            try:
                page_count = _pdf_page_count(pdf_path)
            except Exception as exc:
                errors += 1
                print(f"ERROR reading {pdf_path}: {exc}")
                for entry in job["pages"]:
                    if isinstance(entry, str) and \
                            entry.strip().lower() == "blank":
                        plan.append({"kind": "blank", "job": job,
                                     "printer": printer,
                                     "copies": copies,
                                     "label": "<BLANK SHEET>"})
                continue
            if page_count < 1:
                for entry in job["pages"]:
                    if isinstance(entry, str) and \
                            entry.strip().lower() == "blank":
                        plan.append({"kind": "blank", "job": job,
                                     "printer": printer,
                                     "copies": copies,
                                     "label": "<BLANK SHEET>"})
                    else:
                        skipped += 1
                        print(f"SKIP (empty result) - {pdf_path} has "
                              "0 pages; nothing spooled for it.")
                continue
            for entry in job["pages"]:
                try:
                    parsed = _parse_page_entry(
                        entry, page_count, label + " pages")
                except PrintGuardError as exc:
                    instruction_errors.append(str(exc))
                    continue
                for item in parsed:
                    if item["kind"] == "blank":
                        plan.append({"kind": "blank", "job": job,
                                     "printer": printer,
                                     "copies": copies,
                                     "label": "<BLANK SHEET>"})
                    else:
                        plan.append({
                            "kind": "range", "job": job,
                            "printer": printer, "copies": copies,
                            "pdf": pdf_path,
                            "settings_range": item["settings"],
                            "label": "%s/%s pages=%s" % (
                                pdf_path.parent.name, pdf_path.name,
                                item["settings"] or "all")})
    if instruction_errors:
        print("ERROR: print instructions are invalid - nothing was "
              "spooled:")
        for problem in instruction_errors:
            print(f"  - {problem}")
        return 2

    if args.pass_check:
        print("Pre-flight missing-files check skipped due to "
              "-p/--pass_check flag (range/printer validation still "
              "ran).\n")
    elif missing:
        if args.fail_on_missing:
            print("\n*** PRE-FLIGHT CHECK: Missing files detected "
                  "(fail fast) ***")
            for p in missing:
                print(f"  - {p}")
            print(f"Total missing: {len(missing)}")
            print("Nothing was printed.")
            return 4
        elif args.only_existing:
            print(f"Pre-flight: {len(missing)} missing file(s) will "
                  "be skipped due to -e/--only_existing.\n")
        else:
            if not _ask_continue_on_missing(missing):
                print("Aborted by user due to missing files. "
                      "Nothing was printed.")
                return 3
            print("Continuing despite missing files...\n")
    else:
        print("Pre-flight check: all files present and ranges "
              "valid. Proceeding to print...\n")

    silent_skip = bool(args.only_existing)
    if missing and not silent_skip and not args.pass_check:
        pass  # missing already listed at the prompt
    elif missing:
        for p in missing:
            print(f"SKIP - file not found: {p}")

    queued = 0
    not_run = 0
    with TemporaryDirectory() as _tmp:
        tmp_dir = Path(_tmp)
        for item in plan:
            target_prn = item["printer"] or "<default>"
            try:
                if item["kind"] == "blank":
                    _print_blank_token(sumatra_path, item["printer"],
                                       item["job"], tmp_dir,
                                       copies=item["copies"])
                    queued += 1
                    print(f"Sent <BLANK SHEET> copies={item['copies']} "
                          f"-> {target_prn} (via SumatraPDF)")
                else:
                    settings = _settings_string(item["settings_range"],
                                                item["job"])
                    _print_with_sumatra(sumatra_path, item["pdf"],
                                        item["printer"], settings,
                                        item["copies"])
                    queued += 1
                    print(f"Sent {item['label']} "
                          f"copies={item['copies']} -> {target_prn} "
                          "(via SumatraPDF)")
            except Exception as e:
                errors += 1
                print(f"ERROR printing {item['label']} -> "
                      f"{target_prn}: {e}")
    print("Finished. Sent to SumatraPDF: %d, Errors: %d, "
          "Skipped (missing/empty): %d, Not run: %d."
          % (queued, errors, skipped, not_run))
    if queued == 0:
        print("ERROR: nothing was printed.")
        return 5
    if errors or skipped:
        print("ERROR: printing was incomplete - see errors/skips "
              "above.")
        return 5
    print("All ranges sent to SumatraPDF - check Windows print queue.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))