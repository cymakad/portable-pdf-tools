"""Output-verification guards for the Portable PDF Tools suite.

An operation that would produce no output is rejected before it
runs, with a message naming the cause; a written PDF is verified
by page count before it replaces the previous output. Guards raise
NoOutputError (a ValueError) with a user-facing message; tools
format it into their own dialog/log. For every operation that
produced output before, the output is unchanged.
"""

import math
import os
import tempfile

__all__ = [
    "NoOutputError",
    "require_nonempty",
    "require_nonblank_text",
    "require_positive",
    "find_output_collisions",
    "reject_output_collisions",
    "verify_pdf_output",
    "write_pdf_atomically",
]


class NoOutputError(ValueError):
    """The operation would produce no (or empty) output.

    The message is user-facing and names the cause, e.g. "Remove
    pages range covers all 12 pages - the output would be empty".
    Subclasses ValueError so existing ``except ValueError`` /
    ``except Exception`` handlers keep working, while batch runners
    can catch it specifically to count an item as skipped-empty
    rather than failed.
    """


def require_nonempty(items, what):
    """Return ``items`` unchanged, or raise if it is empty/None.

    ``what`` completes the message: ``require_nonempty(pages,
    "write the output: the page selection")`` reads "Nothing to
    write the output: the page selection is empty."  Callers that
    need a more specific cause should raise NoOutputError themselves
    (or pass a fuller ``what``); this is the shared floor.
    """
    if items is None:
        raise NoOutputError("Nothing to %s: it is empty." % what)
    try:
        empty = len(items) == 0
    except TypeError:
        items = list(items)
        empty = len(items) == 0
    if empty:
        raise NoOutputError("Nothing to %s: it is empty." % what)
    return items


def require_nonblank_text(text, what):
    """Return ``text`` stripped, or raise if it is blank.

    Blank means blank: an empty range/spec field is an error, never
    a silent synonym for "all" (Victor-approved semantic change,
    audit rule 2).  Explicit ``all`` remains available wherever a
    tool already accepts it.
    """
    stripped = (text or "").strip() if isinstance(text, str) else text
    if not stripped:
        raise NoOutputError(
            "%s is blank. Enter a value (blank does not mean 'all')."
            % what)
    return stripped


def require_positive(value, what, allow_zero=False, maximum=None):
    """Return ``value`` as a number, or raise if it is not usable.

    Rejects non-numeric text, booleans, NaN and infinities (which
    slip past plain ``<= 0`` checks), negatives, zero unless
    ``allow_zero``, and anything above ``maximum`` when given.
    Numeric strings are parsed, so a free-text entry can be checked
    in ``validate()`` on the UI thread instead of first being parsed
    (and crashing) in a worker thread.
    """
    if isinstance(value, bool) or value is None:
        raise NoOutputError("%s must be a number (got %r)." % (what, value))
    try:
        number = float(value.strip()) if isinstance(value, str) \
            else float(value)
    except (TypeError, ValueError):
        raise NoOutputError("%s must be a number (got %r)." % (what, value))
    if not math.isfinite(number):
        raise NoOutputError(
            "%s must be a finite number (got %r)." % (what, value))
    if number < 0 or (number == 0 and not allow_zero):
        raise NoOutputError(
            "%s must be %s (got %r)."
            % (what, "zero or greater" if allow_zero else "greater than zero",
               value))
    if maximum is not None and number > maximum:
        raise NoOutputError(
            "%s must be at most %s (got %r)." % (what, maximum, value))
    return number


def _normalised(path):
    """Canonical form for collision comparison.

    Absolute + realpath (symlinks resolved where the path exists),
    case-folded on Windows where the filesystem is case-insensitive.
    """
    norm = os.path.normcase(os.path.realpath(os.path.abspath(str(path))))
    return norm


def find_output_collisions(outputs, inputs=()):
    """Return a list of human-readable collision descriptions.

    A collision is an output path that equals another output path
    (duplicate basenames in one output folder - the second write
    would clobber the first) or equals any input path (the write
    would destroy a queued source before/without its turn).
    Comparison is by normalised absolute path; see ``_normalised``.

    Inplace mode is the caller's business: there the final output
    *is* its own input by design, so the caller simply does not
    pass those pairs here (but should still pass the other inputs
    the output must not clobber, e.g. a replacement pool).
    """
    problems = []
    seen = {}
    for out in outputs:
        key = _normalised(out)
        if key in seen:
            problems.append(
                "duplicate output name %r (for %r and %r) - the second "
                "write would overwrite the first"
                % (os.path.basename(str(out)), seen[key], str(out)))
        else:
            seen[key] = str(out)
    input_keys = {}
    for path in inputs:
        input_keys.setdefault(_normalised(path), str(path))
    for out in outputs:
        hit = input_keys.get(_normalised(out))
        if hit is not None:
            problems.append(
                "output %r would overwrite input file %r"
                % (str(out), hit))
    return problems


def reject_output_collisions(outputs, inputs=()):
    """Raise NoOutputError listing every collision, or return outputs.

    Called in pre-flight, before makedirs / settings writes / temp
    files / confirm dialogs, so a colliding run is refused whole
    with the names listed instead of clobbering files mid-batch.
    """
    problems = find_output_collisions(outputs, inputs)
    if problems:
        raise NoOutputError(
            "Output collision - nothing was written:\n- "
            + "\n- ".join(problems)
            + "\nRename the output, change the suffix/output folder, "
              "or remove the colliding input.")
    return list(outputs)


def _pdf_page_count(path):
    try:
        from pypdf import PdfReader
    except Exception:  # pragma: no cover - PyPDF2 fallback, as in tools
        from PyPDF2 import PdfReader
    reader = PdfReader(path)
    try:
        return len(reader.pages)
    finally:
        try:
            reader.close()
        except Exception:
            pass


def verify_pdf_output(path, min_pages=1, expected_pages=None):
    """Verify a written PDF by page count; return the page count.

    Raises NoOutputError if the file cannot be opened as a PDF, has
    fewer than ``min_pages`` pages, or (when ``expected_pages`` is
    given) does not have exactly that many.  File size is never
    consulted: an empty writer produces a few hundred bytes, so
    size cannot distinguish a 0-page output from a real one.
    """
    try:
        count = _pdf_page_count(path)
    except Exception as exc:
        raise NoOutputError(
            "Output verification failed: %r is not a readable PDF (%s). "
            "The previous output was left untouched."
            % (os.path.basename(str(path)), exc))
    if expected_pages is not None and count != expected_pages:
        raise NoOutputError(
            "Output verification failed: %r has %d page(s), expected %d. "
            "The previous output was left untouched."
            % (os.path.basename(str(path)), count, expected_pages))
    if count < min_pages:
        raise NoOutputError(
            "Output verification failed: %r has %d page(s), expected at "
            "least %d. The previous output was left untouched."
            % (os.path.basename(str(path)), count, min_pages))
    return count


def write_pdf_atomically(out_path, write_fn, expected_pages=None,
                         min_pages=1):
    """Write via temp file -> verify -> ``os.replace``; return out_path.

    ``write_fn(tmp_path)`` performs the tool's existing write (the
    same code that used to write straight to the final path, so a
    valid operation's output bytes are unchanged).  The temp file
    lives in the output folder so the final rename is same-volume.
    The temp output is verified with :func:`verify_pdf_output`
    before ``os.replace`` puts it over ``out_path`` - directly,
    never ``os.remove`` first, so there is no window with no
    output.  On any failure the temp file is deleted and the
    previous output (if any) is left byte-for-byte untouched, so a
    stale or partial file can never masquerade as a fresh result.

    Works for inplace too: ``out_path`` may be the input path,
    because the input is only replaced after the verified temp
    file exists.
    """
    out_path = str(out_path)
    out_dir = os.path.dirname(os.path.abspath(out_path))
    fd, tmp = tempfile.mkstemp(prefix=".__output_guard_tmp_",
                               suffix=".pdf", dir=out_dir)
    os.close(fd)
    try:
        write_fn(tmp)
        verify_pdf_output(tmp, min_pages=min_pages,
                          expected_pages=expected_pages)
        os.replace(tmp, out_path)
    except BaseException:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
        raise
    return out_path
