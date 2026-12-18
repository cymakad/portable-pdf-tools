from __future__ import print_function
"""Batch PDF Form Field Visual Editor

Interactive page-by-page editor for AcroForm widgets. It renders the PDF page,
overlays selectable field rectangles, supports keyboard/drag movement, edits
field geometry, appearance, flags, values, and JavaScript actions, remembers
pending changes, and writes selected or all PDFs to new files.

Python 3.8+ recommended. Dependencies (declared for pip, never
installed at runtime): pypdf, pypdfium2, Pillow and reportlab;
tkinterdnd2, matplotlib and fontTools are optional extras.
"""

# --- Release layout: make the sibling workbench/ package importable ---
import os as _os, sys as _sys
_RELEASE_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _RELEASE_ROOT not in _sys.path:
    _sys.path.insert(0, _RELEASE_ROOT)

import os, sys, json, tempfile, subprocess, importlib.util, time, copy

# Per-monitor DPI awareness on Windows keeps text and widgets crisp.
if os.name=="nt":
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:ctypes.windll.user32.SetProcessDPIAware()
        except Exception:pass

def ensure_module(name, package):
    """Check-only dependency probe: report whether a module is
    available. Nothing is installed at runtime; dependencies are
    declared for pip (pypdf, pypdfium2, Pillow, reportlab) and the
    optional extras degrade gracefully when absent."""
    try:return importlib.util.find_spec(name) is not None
    except Exception:return False
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, filedialog, colorchooser
ensure_module("tkinterdnd2", "tkinterdnd2")
try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
    DRAG_DROP_AVAILABLE=True; APP_BASE_CLASS=TkinterDnD.Tk
except Exception:
    DND_FILES=None; TkinterDnD=None; DRAG_DROP_AVAILABLE=False; APP_BASE_CLASS=tk.Tk

APP_NAME = "Batch PDF Form Field Visual Editor"
APP_VERSION = "ver 1.56 javascript helper"
# Keep-alive so Windows can never invoke a freed callback thunk.
_DND_CALLBACK_REFS = []

# =====================================================================
# Phase 3 licensing swap: pypdf / PDFium port layer.
#
# The editor logic below was written against an object-graph API with
# integer object ids (key_value / inherited_key / field_owner and the
# doc.xref_* calls). This layer provides that same API over a cloned
# pypdf writer, so the inheritance, structure-repair, validation and
# output-replay logic ports unchanged:
#
#   * stable per-writer integer ids replace xref addressing (pending
#     changes, selection and output-replay remapping keep working;
#     undo snapshots carry an id map so ids survive save/reopen);
#   * widget enumeration walks page /Annots, filters /Subtype /Widget
#     and resolves inherited keys, reproducing the original widget
#     attribute semantics (name values keep '/', a radio with no /V
#     falls back to /AS, a checkbox with no /V stays '');
#   * widget creation hand-builds the parent+widget structure and the
#     creation appearances measured in bench_formfield (option A),
#     including the duplicated field name, per-type /Fields
#     registration quirks, NeedAppearances and W-number naming, with
#     the two documented state-defect fixes: a checkbox created with
#     an empty value is created unchecked, and a radio created Off
#     gets proper /Yes and /Off appearance states and toggles on;
#   * page rendering is PDFium (init_forms; draw_annots/may_draw_forms
#     provide the annots on/off equivalent for the validation
#     render-diff and the annotation-free canvas);
#   * saving is optimise-A: compress_identical_objects with duplicate
#     and unreferenced removal, on a copy so the live document and
#     its ids are never mutated by a save;
#   * field names/values are written as literal strings with minimal
#     escaping (UTF-8 bytes), never UTF-16BE.
# =====================================================================
import io as _io
import math as _math

try:
    from pypdf import PdfReader as _PdfReader, PdfWriter as _PdfWriter
    from pypdf.generic import (
        ArrayObject as _ArrayObject,
        BooleanObject as _BooleanObject,
        ByteStringObject as _ByteStringObject,
        DictionaryObject as _DictionaryObject,
        FloatObject as _FloatObject,
        IndirectObject as _IndirectObject,
        NameObject as _NameObject,
        NullObject as _NullObject,
        NumberObject as _NumberObject,
        StreamObject as _StreamObject,
        TextStringObject as _TextStringObject,
    )
except Exception:  # pragma: no cover - declared dependency missing
    _PdfReader = _PdfWriter = None
try:
    import pypdfium2 as _pdfium
except Exception:  # pragma: no cover - declared dependency missing
    _pdfium = None
try:
    from reportlab.pdfbase.pdfmetrics import stringWidth as _string_width
except Exception:  # pragma: no cover - declared dependency missing
    _string_width = None


class Point(object):
    """Small geometry point preserving the call-site semantics used."""

    def __init__(self, x=0.0, y=0.0):
        if hasattr(x, "x") and hasattr(x, "y"):
            x, y = x.x, x.y
        elif isinstance(x, (list, tuple)):
            x, y = x[0], x[1]
        self.x = float(x)
        self.y = float(y)

    def __iter__(self):
        return iter((self.x, self.y))

    def __eq__(self, other):
        try:
            return (self.x, self.y) == (float(other.x), float(other.y))
        except Exception:
            return NotImplemented

    def __repr__(self):
        return "Point(%g, %g)" % (self.x, self.y)

    def __mul__(self, matrix):
        return Point(
            self.x * matrix.a + self.y * matrix.c + matrix.e,
            self.x * matrix.b + self.y * matrix.d + matrix.f)


class Matrix(object):
    """Affine matrix (a, b, c, d, e, f); Matrix(z, z) is a zoom."""

    def __init__(self, *args):
        if len(args) == 0:
            values = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
        elif len(args) == 2:
            values = (float(args[0]), 0.0, 0.0, float(args[1]), 0.0, 0.0)
        elif len(args) == 1 and isinstance(args[0], Matrix):
            values = tuple(args[0])
        elif len(args) == 6:
            values = tuple(float(v) for v in args)
        else:
            raise ValueError("Matrix takes 0, 2 or 6 arguments")
        self.a, self.b, self.c, self.d, self.e, self.f = values

    def __iter__(self):
        return iter((self.a, self.b, self.c, self.d, self.e, self.f))

    def __repr__(self):
        return "Matrix(%g, %g, %g, %g, %g, %g)" % tuple(self)

    def __invert__(self):
        det = self.a * self.d - self.b * self.c
        if det == 0:
            raise ValueError("singular matrix")
        a = self.d / det
        b = -self.b / det
        c = -self.c / det
        d = self.a / det
        e = -(self.e * a + self.f * c)
        f = -(self.e * b + self.f * d)
        return Matrix(a, b, c, d, e, f)

    def __mul__(self, other):
        if isinstance(other, Matrix):
            return Matrix(
                self.a * other.a + self.b * other.c,
                self.a * other.b + self.b * other.d,
                self.c * other.a + self.d * other.c,
                self.c * other.b + self.d * other.d,
                self.e * other.a + self.f * other.c + other.e,
                self.e * other.b + self.f * other.d + other.f)
        return NotImplemented


class Rect(object):
    """Mutable rectangle preserving the call-site semantics used:
    Rect(), Rect(rect), Rect([x0, y0, x1, y1]), Rect(x0, y0, x1, y1),
    .x0/.y0/.x1/.y1 assignment, .width/.height (never negative),
    .contains(point-or-rect) and rect * matrix."""

    def __init__(self, *args):
        if len(args) == 0:
            values = (0.0, 0.0, 0.0, 0.0)
        elif len(args) == 1:
            other = args[0]
            if hasattr(other, "x0"):
                values = (other.x0, other.y0, other.x1, other.y1)
            else:
                values = tuple(other)
        elif len(args) == 2:
            p0, p1 = Point(args[0]), Point(args[1])
            values = (p0.x, p0.y, p1.x, p1.y)
        elif len(args) == 4:
            values = args
        else:
            raise ValueError("Rect takes 0, 1, 2 or 4 arguments")
        self.x0, self.y0, self.x1, self.y1 = (float(v) for v in values)

    @property
    def width(self):
        return max(0.0, self.x1 - self.x0)

    @property
    def height(self):
        return max(0.0, self.y1 - self.y0)

    @property
    def is_empty(self):
        return self.width == 0.0 or self.height == 0.0

    def contains(self, other):
        if hasattr(other, "x0"):
            return (self.x0 <= other.x0 and self.y0 <= other.y0
                    and other.x1 <= self.x1 and other.y1 <= self.y1)
        point = Point(other)
        return self.x0 <= point.x < self.x1 and self.y0 <= point.y < self.y1

    __contains__ = contains

    def get_area(self):
        return self.width * self.height

    def intersects(self, other):
        other = Rect(other)
        return (self.x0 < other.x1 and other.x0 < self.x1
                and self.y0 < other.y1 and other.y0 < self.y1)

    def __iter__(self):
        return iter((self.x0, self.y0, self.x1, self.y1))

    def __eq__(self, other):
        try:
            return tuple(self) == tuple(Rect(other))
        except Exception:
            return NotImplemented

    def __repr__(self):
        return "Rect(%g, %g, %g, %g)" % tuple(self)

    def __mul__(self, matrix):
        corners = [Point(x, y) * matrix
                   for x in (self.x0, self.x1) for y in (self.y0, self.y1)]
        return Rect(min(p.x for p in corners), min(p.y for p in corners),
                    max(p.x for p in corners), max(p.y for p in corners))


# Base-14 metrics: reportlab AFM widths (identical data to the
# original engine's) plus the ascender/descender constants measured
# from the original engine per face, so vertical centring in the
# hand-built text appearance is unchanged.
_FONT_CODE_TO_BASE = {
    "helv": "Helvetica", "hebo": "Helvetica-Bold",
    "heit": "Helvetica-Oblique", "hebi": "Helvetica-BoldOblique",
    "tiro": "Times-Roman", "tibo": "Times-Bold",
    "tiit": "Times-Italic", "tibi": "Times-BoldItalic",
    "cour": "Courier", "cobo": "Courier-Bold",
    "coit": "Courier-Oblique", "cobi": "Courier-BoldOblique",
}
_BASE_ASC_DESC = {
    "Helvetica": (1.075, -0.299), "Helvetica-Bold": (1.070, -0.307),
    "Helvetica-Oblique": (1.070, -0.284),
    "Helvetica-BoldOblique": (1.073, -0.309),
    "Times-Roman": (1.053, -0.281), "Times-Bold": (1.044, -0.341),
    "Times-Italic": (0.951, -0.270), "Times-BoldItalic": (0.972, -0.324),
    "Courier": (0.932, -0.317), "Courier-Bold": (1.007, -0.393),
    "Courier-Oblique": (0.920, -0.317),
    "Courier-BoldOblique": (0.997, -0.393),
}
_RESOURCE_TO_BASE = {
    "Helv": "Helvetica", "HeBo": "Helvetica-Bold",
    "HeOb": "Helvetica-Oblique", "HeBO": "Helvetica-BoldOblique",
    "TiRo": "Times-Roman", "TiBo": "Times-Bold",
    "TiIt": "Times-Italic", "TiBI": "Times-BoldItalic",
    "Cour": "Courier", "CoBo": "Courier-Bold",
    "CoOb": "Courier-Oblique", "CoBO": "Courier-BoldOblique",
}


class _Base14Font(object):
    """Font-metrics probe with the original engine's asc/desc values."""

    def __init__(self, fontname="helv"):
        self.basefont = _FONT_CODE_TO_BASE.get(
            str(fontname or "helv").lower(), "Helvetica")
        self.ascender, self.descender = _BASE_ASC_DESC[self.basefont]

    def text_length(self, text, fontsize=1.0):
        text = str(text or "")
        size = float(fontsize)
        if _string_width is None:
            raise RuntimeError("reportlab is not available")
        total = 0.0
        # AFM widths for the WinAnsi repertoire; characters outside it
        # measure 1 em, matching the original engine's fallback (the
        # appearance stream itself is latin-1 with replacement).
        for char in text:
            if ord(char) > 255:
                total += size
            else:
                try:
                    total += _string_width(char, self.basefont, size)
                except Exception:
                    total += size
        return total


class _LiteralString(_TextStringObject):
    """A PDF text string written as a literal string with minimal
    escaping of UTF-8 bytes - the original pdf_string behaviour -
    never as UTF-16BE."""

    def write_to_stream(self, stream):
        data = str(self).encode("utf-8")
        data = (data.replace(b"\\", b"\\\\").replace(b"(", b"\\(")
                .replace(b")", b"\\)"))
        stream.write(b"(" + data + b")")


def _decode_string_bytes(data):
    """Decode stored string bytes the way the original engine reads
    them back: UTF-16BE with BOM, else UTF-8 (its own writes), else
    latin-1/PDFDoc for legacy single-byte strings."""
    if data[:2] in (b"\xfe\xff", b"\xff\xfe"):
        try:
            return data.decode("utf-16")
        except Exception:
            pass
    try:
        return data.decode("utf-8")
    except Exception:
        return data.decode("latin-1", "replace")


def _string_value(obj):
    """The text of a stored PDF string object."""
    getter = getattr(obj, "get_original_bytes", None)
    if getter is not None:
        try:
            data = getter()
        except Exception:
            data = None
        if data is not None:
            return _decode_string_bytes(bytes(data))
    if isinstance(obj, (bytes, bytearray)):
        return _decode_string_bytes(bytes(obj))
    return str(obj)


def _fmt_number(value):
    return "%.10g" % float(value)


def _color_operator(color, stroke=False):
    vals = list(color or [0])
    if len(vals) == 1:
        return "%s %s" % (_fmt_number(vals[0]), "G" if stroke else "g")
    if len(vals) == 3:
        return "%s %s %s %s" % (
            _fmt_number(vals[0]), _fmt_number(vals[1]),
            _fmt_number(vals[2]), "RG" if stroke else "rg")
    if len(vals) == 4:
        return "%s %s %s %s %s" % (
            tuple(_fmt_number(v) for v in vals)
            + ("K" if stroke else "k",))
    return "0 G" if stroke else "0 g"


def _escape_literal(text):
    return (str(text).replace("\\", "\\\\").replace("(", "\\(")
            .replace(")", "\\)"))


class _PdfValueParser(object):
    """Parse the PDF object syntax the editor writes through
    xref_set_key / update_object (dicts, arrays, names, literal and
    hex strings, numbers, booleans, null, indirect references).
    Unparseable values (e.g. a bare DA string restored from a
    snapshot, which the original engine also stored as null) parse
    to NullObject; a truncated dict/array is auto-closed, matching
    the original promotion code's regex-extracted /DR handling."""

    def __init__(self, doc, text):
        self.doc = doc
        self.text = str(text)
        self.pos = 0

    def _skip(self):
        text, n = self.text, len(self.text)
        while self.pos < n:
            char = text[self.pos]
            if char in " \t\r\n\f\x00":
                self.pos += 1
            elif char == "%":
                while self.pos < n and text[self.pos] not in "\r\n":
                    self.pos += 1
            else:
                break

    def parse(self):
        try:
            value = self._value()
        except Exception:
            return _NullObject()
        self._skip()
        if self.pos < len(self.text):
            return _NullObject()
        return value

    def _value(self):
        self._skip()
        text = self.text
        if self.pos >= len(text):
            raise ValueError("empty value")
        if text.startswith("<<", self.pos):
            return self._dict()
        char = text[self.pos]
        if char == "[":
            return self._array()
        if char == "(":
            return _LiteralString(self._literal())
        if char == "<":
            return _LiteralString(self._hex())
        if char == "/":
            return _NameObject("/" + self._name())
        # Bare word / number / boolean / null / indirect reference.
        start = self.pos
        while self.pos < len(text) and text[self.pos] not in " \t\r\n\f\x00[]<>()/%":
            self.pos += 1
        word = text[start:self.pos]
        if word == "true":
            return _BooleanObject(True)
        if word == "false":
            return _BooleanObject(False)
        if word == "null":
            return _NullObject()
        try:
            number = int(word)
        except Exception:
            try:
                return _FloatObject(word)
            except Exception:
                raise ValueError("bare word %r" % word)
        # Indirect reference lookahead: "<int> <int> R".
        save = self.pos
        try:
            self._skip()
            start2 = self.pos
            while self.pos < len(text) and (text[self.pos].isdigit()
                                            or text[self.pos] in "+-"):
                self.pos += 1
            generation = int(text[start2:self.pos])
            self._skip()
            if self.pos < len(text) and text[self.pos] == "R":
                self.pos += 1
                return self.doc._ref_for_id(number)
        except Exception:
            pass
        self.pos = save
        return _NumberObject(number)

    def _dict(self):
        self.pos += 2
        result = _DictionaryObject()
        while True:
            self._skip()
            if self.text.startswith(">>", self.pos):
                self.pos += 2
                return result
            if self.pos >= len(self.text):
                return result  # auto-close truncated dict
            if self.text[self.pos] != "/":
                raise ValueError("dict key expected")
            key = _NameObject("/" + self._name())
            result[key] = self._value()

    def _array(self):
        self.pos += 1
        result = _ArrayObject()
        while True:
            self._skip()
            if self.pos >= len(self.text):
                return result  # auto-close truncated array
            if self.text[self.pos] == "]":
                self.pos += 1
                return result
            result.append(self._value())

    def _name(self):
        # self.text[self.pos] == "/"
        self.pos += 1
        start = self.pos
        text = self.text
        while self.pos < len(text) and text[self.pos] not in " \t\r\n\f\x00[]<>()/%":
            self.pos += 1
        raw = text[start:self.pos]
        # Decode #xx name escapes.
        out = []
        i = 0
        while i < len(raw):
            if raw[i] == "#" and i + 2 < len(raw) + 1 and i + 3 <= len(raw):
                try:
                    out.append(chr(int(raw[i + 1:i + 3], 16)))
                    i += 3
                    continue
                except Exception:
                    pass
            out.append(raw[i])
            i += 1
        return "".join(out)

    def _literal(self):
        # self.text[self.pos] == "(" ; returns the decoded text.
        self.pos += 1
        text = self.text
        depth = 1
        out = []
        while self.pos < len(text):
            char = text[self.pos]
            self.pos += 1
            if char == "\\":
                if self.pos >= len(text):
                    break
                esc = text[self.pos]
                self.pos += 1
                if esc in "nrtbf":
                    out.append({"n": "\n", "r": "\r", "t": "\t",
                                "b": "\b", "f": "\f"}[esc])
                elif esc in "()\\":
                    out.append(esc)
                elif esc in "\r\n":
                    if esc == "\r" and self.pos < len(text) \
                            and text[self.pos] == "\n":
                        self.pos += 1
                elif esc in "01234567":
                    digits = esc
                    while len(digits) < 3 and self.pos < len(text) \
                            and text[self.pos] in "01234567":
                        digits += text[self.pos]
                        self.pos += 1
                    out.append(chr(int(digits, 8) & 0xFF))
                else:
                    out.append(esc)
            elif char == "(":
                depth += 1
                out.append(char)
            elif char == ")":
                depth -= 1
                if depth == 0:
                    return "".join(out)
                out.append(char)
            else:
                out.append(char)
        return "".join(out)

    def _hex(self):
        end = self.text.find(">", self.pos)
        if end < 0:
            raise ValueError("unterminated hex string")
        raw = "".join(self.text[self.pos + 1:end].split())
        self.pos = end + 1
        if len(raw) % 2:
            raw += "0"
        return _decode_string_bytes(bytes.fromhex(raw))


def _serialize_value(doc, obj, top_level=False):
    """Serialize a stored object in the (type, value) form the
    editor's key_value helpers consume."""
    if obj is None or isinstance(obj, _NullObject):
        return "null", "null"
    if isinstance(obj, _IndirectObject):
        return "xref", "%d 0 R" % doc._id_for_ref(obj)
    if isinstance(obj, bool) or isinstance(obj, _BooleanObject):
        return "bool", "true" if obj else "false"
    if isinstance(obj, _NameObject):
        return "name", str(obj)
    if isinstance(obj, (_TextStringObject, _ByteStringObject)):
        text = _string_value(obj)
        if top_level:
            return "string", text
        return "string", "(" + _escape_literal(text) + ")"
    if isinstance(obj, _DictionaryObject):
        parts = []
        for key in obj.keys():
            _typ, val = _serialize_value(doc, _raw_get(obj, key))
            parts.append("%s%s" % (key, (" " + val) if _typ in
                                   ("xref", "name", "int", "float",
                                    "bool", "null") else val))
        return "dict", "<<" + "".join(parts) + ">>"
    if isinstance(obj, _ArrayObject) or isinstance(obj, (list, tuple)):
        vals = [_serialize_value(doc, item)[1] for item in obj]
        return "array", "[" + " ".join(vals) + "]"
    if isinstance(obj, int) or isinstance(obj, _NumberObject):
        return "int", str(int(obj))
    if isinstance(obj, float) or isinstance(obj, _FloatObject):
        return "float", _fmt_number(obj)
    if isinstance(obj, str):
        if top_level:
            return "string", obj
        return "string", "(" + _escape_literal(obj) + ")"
    return "null", "null"


def _serialize_pretty(doc, obj):
    """Spaced serialization for xref_object, so text searches such
    as the /JS (...) marker in extract_js keep working."""
    if isinstance(obj, _DictionaryObject):
        parts = []
        for key in obj.keys():
            parts.append("%s %s" % (key, _serialize_pretty(
                doc, _raw_get(obj, key))))
        return "<< " + " ".join(parts) + " >>"
    if isinstance(obj, _ArrayObject) or isinstance(obj, (list, tuple)):
        return "[ " + " ".join(
            _serialize_pretty(doc, item) for item in obj) + " ]"
    typ, val = _serialize_value(doc, obj)
    if typ == "string":
        return "(" + _escape_literal(val) + ")"
    return val


class _Pixmap(object):
    """Rendered page bitmap: width/height/n/samples + PNG bytes."""

    def __init__(self, width, height, samples):
        self.width = int(width)
        self.height = int(height)
        self.n = 3
        self.samples = bytes(samples)

    def tobytes(self, fmt="png"):
        from PIL import Image
        image = Image.frombytes("RGB", (self.width, self.height),
                                self.samples)
        buffer = _io.BytesIO()
        image.save(buffer, format="PNG")
        return buffer.getvalue()


class _NewWidget(object):
    """Creation specification, mirroring the widget attributes the
    editor sets before adding a widget to a page."""

    def __init__(self):
        self.field_name = ""
        self.field_type = 7
        self.rect = Rect()
        self.field_value = ""
        self.text_font = "Helv"
        self.text_fontsize = 0.0
        self.text_color = [0]
        self.fill_color = None
        self.border_color = None
        self.border_width = 0.0
        self.border_style = "S"
        self.choice_values = []
        self.text_format = 0
        self.xref = 0


_WIDGET_TYPE_INFO = {
    # type code -> (field type name, /FT, /Ff special bits)
    1: ("Button", "/Btn", 1 << 16),
    2: ("CheckBox", "/Btn", 0),
    3: ("ComboBox", "/Ch", 1 << 17),
    4: ("ListBox", "/Ch", 0),
    5: ("RadioButton", "/Btn", 1 << 15),
    6: ("Signature", "/Sig", 0),
    7: ("Text", "/Tx", 0),
    0: ("Unknown", None, 0),
}


def _raw_get(obj, key):
    """DictionaryObject.raw_get raises KeyError for absent keys;
    the port layer wants None."""
    try:
        return obj.raw_get(key)
    except Exception:
        return None


def _inherited_entry(doc, obj, key):
    """Resolve an inheritable key through /Parent, on raw objects."""
    seen = set()
    current = obj
    while isinstance(current, _DictionaryObject) and id(current) not in seen:
        seen.add(id(current))
        if key in current:
            value = _raw_get(current, key)
            if value is not None and not isinstance(value, _NullObject):
                return value
        parent = _raw_get(current, "/Parent")
        current = parent.get_object() if parent is not None else None
    return None


class _PdfWidget(object):
    """One enumerated widget annotation with the attribute semantics
    the editor reads (see the port-layer header)."""

    def __init__(self, doc, page, ref, obj):
        self._doc = doc
        self._page = page
        self._obj = obj
        self.xref = doc._id_for_ref(ref) if ref is not None else 0
        # Full field name: /T joined through the parent chain.
        parts = []
        seen = set()
        current = obj
        while isinstance(current, _DictionaryObject) \
                and id(current) not in seen:
            seen.add(id(current))
            title = _raw_get(current, "/T")
            if title is not None and not isinstance(title, _NullObject):
                parts.append(_string_value(title.get_object()
                                           if isinstance(title,
                                                         _IndirectObject)
                                           else title))
            parent = _raw_get(current, "/Parent")
            current = parent.get_object() if parent is not None else None
        self.field_name = ".".join(reversed(parts))
        ft = _inherited_entry(doc, obj, "/FT")
        ff = _inherited_entry(doc, obj, "/Ff")
        self.field_flags = int(ff) if ff is not None else 0
        ft = str(ft) if ft is not None else ""
        if ft == "/Tx":
            self.field_type = 7
        elif ft == "/Sig":
            self.field_type = 6
        elif ft == "/Ch":
            self.field_type = 3 if self.field_flags & (1 << 17) else 4
        elif ft == "/Btn":
            if self.field_flags & (1 << 16):
                self.field_type = 1
            elif self.field_flags & (1 << 15):
                self.field_type = 5
            else:
                self.field_type = 2
        else:
            self.field_type = 0
        self.field_type_string = _WIDGET_TYPE_INFO[self.field_type][0]
        self.field_value = self._value()
        rect = _raw_get(obj, "/Rect")
        if rect is not None:
            nums = [float(v) for v in rect.get_object()]
        else:
            nums = None
        if nums is not None and len(nums) >= 4:
            crop = page._crop_box()
            self.rect = Rect(nums[0] - crop[0], crop[3] - nums[3],
                             nums[2] - crop[0], crop[3] - nums[1])
        else:
            # The original engine's no-/Rect sentinel rectangle.
            self.rect = Rect(-2147483648.0, -2147483648.0,
                             2147483520.0, 2147483520.0)
        da = _inherited_entry(doc, obj, "/DA")
        self.text_font = "Helv"
        self.text_fontsize = 0.0
        self.text_color = (0, 0, 0)
        if da is not None:
            import re as _re
            text = _string_value(da.get_object()
                                 if isinstance(da, _IndirectObject) else da)
            match = _re.search(r"/([^\s]+)\s+([-+]?\d*\.?\d+)\s+Tf\b", text)
            if match:
                self.text_font = match.group(1)
                self.text_fontsize = float(match.group(2))
            colors = list(_re.finditer(
                r"((?:[-+]?\d*\.?\d+\s+){0,3}[-+]?\d*\.?\d+)\s+(g|rg|k)\b",
                text))
            if colors:
                nums_c = [float(v) for v in colors[-1].group(1).split()]
                if (colors[-1].group(2), len(nums_c)) in \
                        (("g", 1), ("rg", 3), ("k", 4)):
                    self.text_color = nums_c
        mk = _raw_get(obj, "/MK")
        mk = mk.get_object() if mk is not None else None
        self.fill_color = self._mk_color(mk, "/BG")
        self.border_color = self._mk_color(mk, "/BC")
        bs = _inherited_entry(doc, obj, "/BS")
        bs = bs.get_object() if bs is not None else None
        self.border_width = 1.0
        self.border_style = "S"
        if isinstance(bs, _DictionaryObject):
            if _raw_get(bs, "/W") is not None:
                self.border_width = float(_raw_get(bs, "/W").get_object())
            if _raw_get(bs, "/S") is not None:
                self.border_style = str(
                    _raw_get(bs, "/S").get_object()).lstrip("/")
        opt = _inherited_entry(doc, obj, "/Opt")
        self.choice_values = None
        if opt is not None:
            values = []
            for item in opt.get_object():
                item = item.get_object()
                if isinstance(item, (_ArrayObject, list, tuple)):
                    pair = [_string_value(v.get_object()) for v in item]
                    values.append(tuple(pair[:2]))
                else:
                    values.append(_string_value(item))
            self.choice_values = values

    @staticmethod
    def _mk_color(mk, key):
        if not isinstance(mk, _DictionaryObject):
            return None
        value = _raw_get(mk, key)
        if value is None or isinstance(value, _NullObject):
            return None
        return [float(v) for v in value.get_object()]

    def _value(self):
        value = _inherited_entry(self._doc, self._obj, "/V")
        if value is None:
            # A radio with no /V takes its value from /AS; a checkbox
            # with no /V stays ''.
            if self.field_type == 5:
                state = _raw_get(self._obj, "/AS")
                if state is not None and not isinstance(state,
                                                        _NullObject):
                    return str(state.get_object()).lstrip("/")
            return ""
        value = value.get_object()
        if isinstance(value, _NameObject):
            return str(value).lstrip("/")
        if isinstance(value, (_ArrayObject, list, tuple)):
            return ""
        return _string_value(value)


def _circle_path(cx, cy, radius):
    k = 0.5522847498 * radius
    fmt = _fmt_number
    return ("%s %s m %s %s %s %s %s %s c %s %s %s %s %s %s c "
            "%s %s %s %s %s %s c %s %s %s %s %s %s c" % tuple(
                fmt(v) for v in (
                    cx, cy + radius, cx + k, cy + radius, cx + radius,
                    cy + k, cx + radius, cy, cx + radius, cy - k,
                    cx + k, cy - radius, cx, cy - radius, cx - k,
                    cy - radius, cx - radius, cy - k, cx - radius, cy,
                    cx - radius, cy + k, cx - k, cy + radius, cx,
                    cy + radius)))


class _PdfPage(object):
    def __init__(self, doc, index):
        self._doc = doc
        self._index = int(index)
        self._page = doc._writer.pages[self._index]

    @property
    def number(self):
        return self._index

    def _box(self, key, fallback=None):
        # Boxes may be inherited from the pages tree.
        current = self._page
        seen = set()
        while isinstance(current, _DictionaryObject) \
                and id(current) not in seen:
            seen.add(id(current))
            value = _raw_get(current, key)
            if value is not None:
                return [float(v) for v in value.get_object()]
            parent = _raw_get(current, "/Parent")
            current = parent.get_object() if parent is not None else None
        return fallback

    def _media_box(self):
        return self._box("/MediaBox", [0.0, 0.0, 612.0, 792.0])

    def _crop_box(self):
        crop = self._box("/CropBox")
        return crop if crop is not None else self._media_box()

    @property
    def rotation(self):
        current = self._page
        seen = set()
        while isinstance(current, _DictionaryObject) \
                and id(current) not in seen:
            seen.add(id(current))
            value = _raw_get(current, "/Rotate")
            if value is not None:
                return int(value.get_object()) % 360
            parent = _raw_get(current, "/Parent")
            current = parent.get_object() if parent is not None else None
        return 0

    @property
    def rect(self):
        crop = self._crop_box()
        width = crop[2] - crop[0]
        height = crop[3] - crop[1]
        if self.rotation in (90, 270):
            width, height = height, width
        return Rect(0.0, 0.0, width, height)

    @property
    def mediabox(self):
        media = self._media_box()
        return Rect(0.0, 0.0, media[2] - media[0], media[3] - media[1])

    @property
    def cropbox(self):
        crop = self._crop_box()
        media = self._media_box()
        return Rect(crop[0], media[3] - crop[3], crop[2],
                    media[3] - crop[1])

    @property
    def transformation_matrix(self):
        # The original engine's frame: a plain Y-flip. Rotation 0
        # flips against the cropbox top with the cropbox x offset;
        # rotated pages flip against the cropbox height with no
        # offset - the rotated-page overlay quirk, preserved exactly.
        crop = self._crop_box()
        if self.rotation == 0:
            return Matrix(1.0, 0.0, 0.0, -1.0, -crop[0], crop[3])
        return Matrix(1.0, 0.0, 0.0, -1.0, 0.0, crop[3] - crop[1])

    def widgets(self):
        annots = _raw_get(self._page, "/Annots")
        if annots is None:
            return []
        result = []
        for entry in annots.get_object():
            if isinstance(entry, _IndirectObject):
                obj = entry.get_object()
                ref = entry
            else:
                obj = entry
                ref = None
            if not isinstance(obj, _DictionaryObject):
                continue
            subtype = _raw_get(obj, "/Subtype")
            if subtype is None or str(subtype.get_object()) != "/Widget":
                continue
            result.append(_PdfWidget(self._doc, self, ref, obj))
        return result

    def get_pixmap(self, matrix=None, alpha=False, annots=True):
        scale = float(matrix.a) if matrix is not None else 1.0
        page_rect = self.rect
        width = max(1, int(_math.ceil(page_rect.width * scale - 1e-6)))
        height = max(1, int(_math.ceil(page_rect.height * scale - 1e-6)))
        if _pdfium is None:
            raise RuntimeError("pypdfium2 is not available")
        from pypdfium2 import raw as _pdfium_c
        document = _pdfium.PdfDocument(self._doc._render_bytes())
        try:
            try:
                document.init_forms()
            except Exception:
                pass
            page = document[self._index]
            bitmap = _pdfium.PdfBitmap.new_native(
                width, height, format=_pdfium_c.FPDFBitmap_BGR,
                rev_byteorder=True)
            try:
                bitmap.fill_rect((255, 255, 255, 255), 0, 0, width, height)
                flags = _pdfium_c.FPDF_ANNOT if annots else 0
                _pdfium_c.FPDF_RenderPageBitmap(
                    bitmap, page, 0, 0, width, height, 0, flags)
                if annots and page.formenv:
                    _pdfium_c.FPDF_FFLDraw(
                        page.formenv, bitmap, page, 0, 0, width, height,
                        0, flags)
                image = bitmap.to_pil().convert("RGB")
            finally:
                bitmap.close()
            return _Pixmap(image.width, image.height, image.tobytes())
        finally:
            document.close()

    # -- creation (bench_formfield option A + the two defect fixes) --
    def _font_object(self, basefont):
        font = _DictionaryObject()
        font[_NameObject("/Type")] = _NameObject("/Font")
        font[_NameObject("/Subtype")] = _NameObject("/Type1")
        font[_NameObject("/BaseFont")] = _NameObject("/" + basefont)
        if basefont != "ZapfDingbats":
            font[_NameObject("/Encoding")] = _NameObject("/WinAnsiEncoding")
        return self._doc._add_object(font)

    def _form_xobject(self, width, height, stream, fonts=None):
        form = _StreamObject()
        form.set_data(stream.encode("latin-1", "replace"))
        form[_NameObject("/Type")] = _NameObject("/XObject")
        form[_NameObject("/Subtype")] = _NameObject("/Form")
        form[_NameObject("/BBox")] = _ArrayObject(
            [_FloatObject(0), _FloatObject(0), _FloatObject(width),
             _FloatObject(height)])
        form[_NameObject("/Matrix")] = _ArrayObject(
            [_NumberObject(v) for v in (1, 0, 0, 1, 0, 0)])
        if fonts:
            font_dict = _DictionaryObject()
            for resource, ref in fonts.items():
                font_dict[_NameObject("/" + resource)] = ref
            resources = _DictionaryObject()
            resources[_NameObject("/Font")] = font_dict
            form[_NameObject("/Resources")] = resources
        return self._doc._add_object(form)

    def _creation_streams(self, spec, width, height):
        """Return (appearance dict, parent /V or None, widget /AS)."""
        doc = self._doc
        type_code = int(spec.field_type)
        value = str(spec.field_value or "")
        size = float(spec.text_fontsize or 10)
        basefont = _RESOURCE_TO_BASE.get(str(spec.text_font or "Helv"),
                                         "Helvetica")
        fill = list(spec.fill_color or [])
        border = list(spec.border_color or [])
        border_width = float(spec.border_width or 0)
        fmt = _fmt_number
        appearance = _DictionaryObject()
        parent_value = None
        widget_state = None
        if type_code in (7, 3, 4):
            # Text/choice creation appearance; the editor immediately
            # regenerates it with its own generator on finalize.
            parts = ["/Tx BMC", "q"]
            if fill:
                parts.append(_color_operator(fill))
                parts.append("0 0 %s %s re f" % (fmt(width), fmt(height)))
            if border and border_width > 0:
                parts.append(_color_operator(border, stroke=True))
                parts.append("%s w" % fmt(border_width))
                if spec.border_style == "D":
                    parts.append("[3 2] 0 d")
                inset = border_width / 2.0
                parts.append("%s %s %s %s re S" % (
                    fmt(inset), fmt(inset), fmt(max(0.1, width - border_width)),
                    fmt(max(0.1, height - border_width))))
            pad = max(1.0, border_width + 1.0)
            font = _Base14Font(
                [code for code, base in _FONT_CODE_TO_BASE.items()
                 if base == basefont][0])
            try:
                text_width = font.text_length(value, size)
            except Exception:
                text_width = len(value) * size * 0.5
            if text_width > max(1.0, width - 2 * pad) and text_width > 0:
                size = max(4.0, size * max(1.0, width - 2 * pad)
                           / text_width)
                try:
                    text_width = font.text_length(value, size)
                except Exception:
                    text_width = len(value) * size * 0.5
            align = int(spec.text_format or 0)
            if align == 1:
                text_x = max(pad, (width - text_width) / 2.0)
            elif align == 2:
                text_x = max(pad, width - pad - text_width)
            else:
                text_x = pad
            asc, desc = font.ascender, font.descender
            text_y = height / 2.0 - (asc + desc) / 2.0 * size
            low, high = 0.5 - desc * size, height - 0.5 - asc * size
            if high >= low:
                text_y = max(low, min(high, text_y))
            parts += ["q", "0 0 %s %s re W n" % (fmt(width), fmt(height)),
                      "BT", _color_operator(spec.text_color or [0]),
                      "/F0 %s Tf" % fmt(size),
                      "1 0 0 1 %s %s Tm" % (fmt(text_x), fmt(text_y)),
                      "(%s) Tj" % _escape_literal(value), "ET", "Q",
                      "Q", "EMC"]
            font_ref = self._font_object(basefont)
            appearance[_NameObject("/N")] = self._form_xobject(
                width, height, "\n".join(parts), {"F0": font_ref})
            if value:
                parent_value = _LiteralString(value)
        elif type_code == 2:
            def checkbox_stream(checked):
                parts = ["q"]
                if fill:
                    parts.append(_color_operator(fill))
                    parts.append("0 0 %s %s re f"
                                 % (fmt(width), fmt(height)))
                if border_width > 0 and border:
                    parts.append("%s w" % fmt(border_width))
                    parts.append(_color_operator(border, stroke=True))
                    inset = border_width / 2.0
                    parts.append("%s %s %s %s re S" % (
                        fmt(inset), fmt(inset),
                        fmt(width - border_width),
                        fmt(height - border_width)))
                else:
                    parts.append("%s w" % fmt(border_width))
                if checked:
                    # Victor-approved centred check (2026-12-17, the
                    # bench option-B placement): a slightly smaller
                    # tick centred horizontally by its ZapfDingbats
                    # advance width, instead of the original engine's
                    # offset placement. No border/background is drawn
                    # unless the spec asks for them.
                    font_size = min(width, height) * 0.85
                    try:
                        tick_width = _string_width(
                            "3", "ZapfDingbats", font_size) \
                            if _string_width is not None \
                            else font_size * 0.761
                    except Exception:
                        tick_width = font_size * 0.761
                    text_x = max(0.0, (width - tick_width) / 2.0)
                    parts += ["BT",
                              _color_operator(spec.text_color or [0]),
                              "%s %s Td" % (fmt(text_x), fmt(height * 0.2)),
                              "/ZaDb %s Tf" % fmt(font_size),
                              "(3) Tj", "ET"]
                parts.append("Q")
                return "\n".join(parts)

            states = _DictionaryObject()
            states[_NameObject("/Off")] = self._form_xobject(
                width, height, checkbox_stream(False))
            zapf_ref = self._font_object("ZapfDingbats")
            states[_NameObject("/Yes")] = self._form_xobject(
                width, height, checkbox_stream(True), {"ZaDb": zapf_ref})
            appearance[_NameObject("/N")] = states
            # Documented defect fix 1: an empty value creates an
            # unchecked box (the original created it checked); an
            # explicit checked value still creates a checked box.
            state = "/Off" if value.strip() in ("", "Off", "/Off") \
                else "/Yes"
            widget_state = state
            parent_value = _NameObject(state)
        elif type_code == 5:
            def radio_stream(on):
                parts = ["q"]
                if fill:
                    parts.append(_color_operator(fill))
                    parts.append(_circle_path(
                        width / 2, height / 2,
                        min(width, height) / 2) + " f")
                if border and border_width > 0:
                    parts.append("%s w" % fmt(border_width))
                    parts.append(_color_operator(border, stroke=True))
                    parts.append(_circle_path(
                        width / 2, height / 2,
                        min(width, height) / 2
                        - border_width / 2) + " s")
                    effective_width = border_width
                else:
                    parts.append("0 w")
                    effective_width = 0.0
                if on:
                    parts.append("0 g")
                    parts.append(_circle_path(
                        width / 2, height / 2,
                        (min(width, height)
                         - 2 * effective_width) / 4.0) + " f")
                parts.append("Q")
                return "\n".join(parts)

            # Documented defect fix 2: proper /Yes (filled dot) and
            # /Off (empty) states in both cases, so a radio created
            # Off renders off and toggles on correctly (the original
            # created Off with only a dot-filled /Off state).
            states = _DictionaryObject()
            states[_NameObject("/Off")] = self._form_xobject(
                width, height, radio_stream(False))
            states[_NameObject("/Yes")] = self._form_xobject(
                width, height, radio_stream(True))
            appearance[_NameObject("/N")] = states
            state = "/Off" if value.strip() in ("", "Off", "/Off") \
                else "/Yes"
            widget_state = state
            parent_value = _NameObject(state)
        elif type_code == 1:
            def pushbutton_stream(down):
                def shade(factor):
                    if len(fill) == 3:
                        return [min(1.0, c * factor) if factor > 1
                                else c * factor for c in fill]
                    return [min(1.0, fill[0] * factor)] if fill else []

                parts = ["q", "%s w" % fmt(border_width)]
                if fill:
                    parts.append(_color_operator(fill))
                    parts.append("0 0 %s %s re f"
                                 % (fmt(width), fmt(height)))
                if border and border_width > 0:
                    stroke = border * 3 if len(border) == 1 else border
                    parts.append(_color_operator(stroke, stroke=True))
                    inset = border_width / 2
                    parts.append("%s %s %s %s re S" % (
                        fmt(inset), fmt(inset),
                        fmt(width - border_width),
                        fmt(height - border_width)))
                if fill:
                    light, dark = shade(1.088), shade(0.5)
                    top, bottom = (dark, light) if down else (light, dark)
                    b = border_width
                    parts.append(_color_operator(top))
                    parts.append(
                        "%s %s m %s %s l %s %s l %s %s l %s %s l %s %s l f"
                        % (fmt(b), fmt(b), fmt(b), fmt(height - b),
                           fmt(width - b), fmt(height - b),
                           fmt(width - b - 2), fmt(height - b - 2),
                           fmt(b + 2), fmt(height - b - 2),
                           fmt(b + 2), fmt(b + 2)))
                    parts.append(_color_operator(bottom))
                    parts.append(
                        "%s %s m %s %s l %s %s l %s %s l %s %s l %s %s l f"
                        % (fmt(b), fmt(b), fmt(b + 2), fmt(b + 2),
                           fmt(width - b - 2), fmt(b + 2),
                           fmt(width - b - 2), fmt(height - b - 2),
                           fmt(width - b), fmt(height - b),
                           fmt(width - b), fmt(b)))
                if down:
                    parts.append("1 0 0 1 2 -2 cm")
                parts += ["BT", _color_operator(spec.text_color or [0]),
                          "%s %s Td" % (fmt(width / 2),
                                         fmt(height / 2 - size * 0.3)),
                          "ET", "Q"]
                return "\n".join(parts)

            appearance[_NameObject("/N")] = self._form_xobject(
                width, height, pushbutton_stream(False))
            appearance[_NameObject("/D")] = self._form_xobject(
                width, height, pushbutton_stream(True))
            if value:
                parent_value = _LiteralString(value)
        elif type_code == 6:
            ribbon_h = height / 6.0
            ribbon_w = width * 0.1333
            notch = width * 0.0167
            font_size = ribbon_h * 0.8333
            # Background/border only when the user added them back;
            # the creation default draws neither (ribbon only).
            backdrop = []
            if fill:
                backdrop.append(_color_operator(fill))
                backdrop.append("0 0 %s %s re f"
                                % (fmt(width), fmt(height)))
            if border and border_width > 0:
                backdrop.append(_color_operator(border, stroke=True))
                backdrop.append("%s w" % fmt(border_width))
                inset = border_width / 2.0
                backdrop.append("%s %s %s %s re S" % (
                    fmt(inset), fmt(inset),
                    fmt(max(0.1, width - border_width)),
                    fmt(max(0.1, height - border_width))))
            stream = "\n".join(backdrop + [
                "0.95 0.33 0.18 rg",
                "0 %s m %s %s l %s %s l %s %s l 0 %s l h f" % (
                    fmt(height), fmt(ribbon_w), fmt(height),
                    fmt(ribbon_w + notch), fmt(height - ribbon_h / 2),
                    fmt(ribbon_w), fmt(height - ribbon_h),
                    fmt(height - ribbon_h)),
                "1 1 1 rg", "BT", "/F0 %s Tf" % fmt(font_size),
                "1 0 0 1 %s %s Tm" % (fmt(width * 0.0331),
                                       fmt(height - ribbon_h * 0.8)),
                "(SIGN) Tj", "ET"])
            font_ref = self._font_object("Helvetica")
            appearance[_NameObject("/N")] = self._form_xobject(
                width, height, stream, {"F0": font_ref})
        return appearance, parent_value, widget_state

    def add_widget(self, spec):
        """Create a standalone field/widget (parent + widget, as the
        original creation did) and return the widget's stable id."""
        doc = self._doc
        type_code = int(spec.field_type)
        _name, ft, ff = _WIDGET_TYPE_INFO.get(type_code,
                                              _WIDGET_TYPE_INFO[7])
        rect = Rect(spec.rect)
        width, height = rect.width, rect.height
        crop = self._crop_box()
        raw_rect = [rect.x0 + crop[0], crop[3] - rect.y1,
                    rect.x1 + crop[0], crop[3] - rect.y0]
        appearance, parent_value, widget_state = self._creation_streams(
            spec, width, height)
        size = float(spec.text_fontsize or 0)
        da = "%s /%s %s Tf" % (
            _color_operator(spec.text_color or [0]),
            str(spec.text_font or "Helv").lstrip("/"), _fmt_number(size))
        widget = _DictionaryObject()
        widget[_NameObject("/Type")] = _NameObject("/Annot")
        widget[_NameObject("/Subtype")] = _NameObject("/Widget")
        widget[_NameObject("/P")] = self._page.indirect_reference
        if widget_state is not None:
            widget[_NameObject("/AS")] = _NameObject(widget_state)
        widget[_NameObject("/NM")] = _LiteralString(
            "fitz-W%d" % doc._nm_counter)
        doc._nm_counter += 1
        widget[_NameObject("/Rect")] = _ArrayObject(
            [_FloatObject(v) for v in raw_rect])
        widget[_NameObject("/F")] = _NumberObject(4)
        border_style = _DictionaryObject()
        border_style[_NameObject("/S")] = _NameObject(
            "/" + str(spec.border_style or "S").lstrip("/"))
        border_style[_NameObject("/W")] = _FloatObject(
            float(spec.border_width or 0))
        widget[_NameObject("/BS")] = border_style
        widget[_NameObject("/AP")] = appearance
        widget_ref = doc._add_object(widget)
        parent = _DictionaryObject()
        parent[_NameObject("/T")] = _LiteralString(
            str(spec.field_name or ""))
        parent[_NameObject("/Kids")] = _ArrayObject([widget_ref])
        parent[_NameObject("/FT")] = _NameObject(ft)
        parent[_NameObject("/Ff")] = _NumberObject(ff)
        parent[_NameObject("/DA")] = _LiteralString(da)
        if type_code in (3, 4):
            options = _ArrayObject()
            for option in (spec.choice_values or []):
                if isinstance(option, (list, tuple)):
                    options.append(_ArrayObject(
                        [_LiteralString(str(v)) for v in option]))
                else:
                    options.append(_LiteralString(str(option)))
            parent[_NameObject("/Opt")] = options
        if parent_value is not None:
            parent[_NameObject("/V")] = parent_value
        parent_ref = doc._add_object(parent)
        widget[_NameObject("/Parent")] = parent_ref
        # Page /Annots registration.
        annots = _raw_get(self._page, "/Annots")
        if annots is None:
            self._page[_NameObject("/Annots")] = _ArrayObject([widget_ref])
        else:
            annots.get_object().append(widget_ref)
        # AcroForm registration of the parent, as the original
        # creation left it (the editor's finalize step then applies
        # its per-type /Fields quirks on top of this).
        root = doc._writer._root_object
        acro = _raw_get(root, "/AcroForm")
        if acro is None:
            direct = _DictionaryObject()
            direct[_NameObject("/Fields")] = _ArrayObject([parent_ref])
            direct[_NameObject("/NeedAppearances")] = _BooleanObject(False)
            direct[_NameObject("/SigFlags")] = _NumberObject(3)
            root[_NameObject("/AcroForm")] = direct
        else:
            acro_obj = acro.get_object()
            fields = _raw_get(acro_obj, "/Fields")
            if fields is None:
                acro_obj[_NameObject("/Fields")] = _ArrayObject(
                    [parent_ref])
            else:
                fields.get_object().append(parent_ref)
        doc._touch()
        spec.xref = doc._id_for_ref(widget_ref)
        return spec.xref


_SNAPSHOT_KEY = "/FormFieldEditorSnapshotIds"


class _PdfDoc(object):
    """A cloned pypdf writer addressed by stable integer ids."""

    def __init__(self, writer, needs_pass=False):
        self._writer = writer
        self.needs_pass = bool(needs_pass)
        self.is_encrypted = bool(needs_pass)
        self._id_to_ref = {}
        self._ref_idnum_to_id = {}
        self._next_id = 1
        self._nm_counter = 0
        self._version = 0
        self._render_cache = None
        if writer is not None:
            for index, _obj in enumerate(writer._objects):
                ref = _IndirectObject(index + 1, 0, writer)
                self._register(ref, index + 1)
            self._restore_snapshot_ids()

    # -- id map -----------------------------------------------------
    def _register(self, ref, stable_id=None):
        if ref.idnum in self._ref_idnum_to_id:
            return self._ref_idnum_to_id[ref.idnum]
        if stable_id is None or stable_id in self._id_to_ref:
            stable_id = self._next_id
        self._id_to_ref[stable_id] = ref
        self._ref_idnum_to_id[ref.idnum] = stable_id
        self._next_id = max(self._next_id, stable_id + 1)
        return stable_id

    def _id_for_ref(self, ref):
        return self._register(ref)

    def _ref_for_id(self, stable_id):
        stable_id = int(stable_id)
        ref = self._id_to_ref.get(stable_id)
        if ref is None:
            # A reference to an id this writer has not allocated
            # (e.g. restored from a snapshot): materialise an empty
            # object under that id, as the original engine would
            # address the (possibly empty) xref.
            ref = self._writer._add_object(_DictionaryObject())
            self._id_to_ref[stable_id] = ref
            self._ref_idnum_to_id[ref.idnum] = stable_id
            self._next_id = max(self._next_id, stable_id + 1)
            self._touch()
        return ref

    def _add_object(self, obj):
        ref = self._writer._add_object(obj)
        self._register(ref, self._next_id)
        self._touch()
        return ref

    def _object(self, stable_id):
        ref = self._id_to_ref.get(int(stable_id))
        return ref.get_object() if ref is not None else None

    def _touch(self):
        self._version += 1
        self._render_cache = None

    def _restore_snapshot_ids(self):
        root = self._writer._root_object
        marker = _raw_get(root, _SNAPSHOT_KEY)
        if marker is None:
            return
        try:
            marker = marker.get_object()
            ids = [int(v) for v in _raw_get(marker, "/Ids").get_object()]
            objects = list(_raw_get(marker, "/Objects").get_object())
            self._id_to_ref = {}
            self._ref_idnum_to_id = {}
            self._next_id = 1
            for stable_id, ref in zip(ids, objects):
                if isinstance(ref, _IndirectObject):
                    self._id_to_ref[stable_id] = ref
                    self._ref_idnum_to_id[ref.idnum] = stable_id
                    self._next_id = max(self._next_id, stable_id + 1)
            # Any object the snapshot did not carry (none expected)
            # keeps a fresh id above the restored range.
            for index, _obj in enumerate(self._writer._objects):
                ref = _IndirectObject(index + 1, 0, self._writer)
                if ref.idnum not in self._ref_idnum_to_id:
                    self._register(ref, self._next_id)
        finally:
            if _NameObject(_SNAPSHOT_KEY) in root:
                del root[_NameObject(_SNAPSHOT_KEY)]

    # -- document lifecycle ----------------------------------------
    @property
    def page_count(self):
        return len(self._writer.pages) if self._writer is not None else 0

    def __len__(self):
        return self.page_count

    def __iter__(self):
        for index in range(self.page_count):
            yield self.load_page(index)

    def load_page(self, index):
        return _PdfPage(self, int(index))

    def close(self):
        self._writer = None
        self._render_cache = None

    def pdf_catalog(self):
        return self._id_for_ref(self._writer._root_object
                                .indirect_reference)

    def page_xref(self, index):
        return self._id_for_ref(
            self._writer.pages[int(index)].indirect_reference)

    def xref_length(self):
        return self._next_id

    def get_new_xref(self):
        ref = self._add_object(_DictionaryObject())
        return self._id_for_ref(ref)

    # -- object graph ----------------------------------------------
    def xref_get_key(self, xref, key):
        obj = self._object(xref)
        if not isinstance(obj, _DictionaryObject):
            return "null", "null"
        current = obj
        parts = str(key).split("/")
        for index, part in enumerate(parts):
            if not isinstance(current, _DictionaryObject):
                return "null", "null"
            value = _raw_get(current, "/" + part)
            if value is None:
                return "null", "null"
            current = value
            if isinstance(current, _IndirectObject) \
                    and index < len(parts) - 1:
                current = current.get_object()
        return _serialize_value(self, current, top_level=True)

    def xref_set_key(self, xref, key, value):
        obj = self._object(xref)
        if obj is None:
            obj = self._ref_for_id(xref).get_object()
        if not isinstance(obj, _DictionaryObject):
            raise ValueError("object %s is not a dictionary" % xref)
        parsed = _PdfValueParser(self, value).parse()
        parts = str(key).split("/")
        current = obj
        for part in parts[:-1]:
            child = _raw_get(current, "/" + part)
            child_obj = child.get_object() if child is not None else None
            if not isinstance(child_obj, _DictionaryObject):
                child_obj = _DictionaryObject()
                current[_NameObject("/" + part)] = child_obj
            current = child_obj
        current[_NameObject("/" + parts[-1])] = parsed
        self._touch()

    def update_object(self, xref, text):
        ref = self._ref_for_id(xref)
        parsed = _PdfValueParser(self, text).parse()
        existing = ref.get_object()
        if isinstance(existing, _DictionaryObject) \
                and isinstance(parsed, _DictionaryObject):
            stream_data = None
            if hasattr(existing, "get_data"):
                try:
                    stream_data = existing.get_data()
                except Exception:
                    stream_data = None
            for key in list(existing.keys()):
                del existing[key]
            for key in parsed.keys():
                existing[key] = _raw_get(parsed, key)
            if stream_data is not None and hasattr(existing, "set_data"):
                existing.set_data(stream_data)
        else:
            self._writer._objects[ref.idnum - 1] = parsed
        self._touch()

    def update_stream(self, xref, data):
        ref = self._ref_for_id(xref)
        existing = ref.get_object()
        if isinstance(existing, _StreamObject):
            existing.set_data(bytes(data))
        else:
            stream = _StreamObject()
            if isinstance(existing, _DictionaryObject):
                for key in existing.keys():
                    stream[key] = _raw_get(existing, key)
            stream.set_data(bytes(data))
            self._writer._objects[ref.idnum - 1] = stream
        self._touch()

    def xref_object(self, xref, compressed=False):
        obj = self._object(xref)
        if obj is None:
            return "null"
        return _serialize_pretty(self, obj)

    def xref_stream(self, xref):
        obj = self._object(xref)
        if obj is not None and hasattr(obj, "get_data"):
            try:
                return obj.get_data()
            except Exception:
                return None
        return None

    def xref_is_stream(self, xref):
        obj = self._object(xref)
        return obj is not None and hasattr(obj, "get_data")

    # -- serialisation ---------------------------------------------
    def _write_bytes(self):
        buffer = _io.BytesIO()
        self._writer.write(buffer)
        return buffer.getvalue()

    def _render_bytes(self):
        if self._render_cache is None:
            self._render_cache = self._write_bytes()
        return self._render_cache

    def _optimised_bytes(self):
        # Optimise-A on a copy: the live writer and its stable ids
        # are never mutated by saving (the editor keeps editing the
        # live document after a validation save).
        copy_writer = _PdfWriter(clone_from=_io.BytesIO(
            self._write_bytes()))
        copy_writer.compress_identical_objects(
            remove_duplicates=True, remove_unreferenced=True)
        buffer = _io.BytesIO()
        copy_writer.write(buffer)
        return buffer.getvalue()

    def tobytes(self, garbage=0, deflate=False):
        if garbage:
            return self._optimised_bytes()
        # Undo snapshot: carry every object (including deleted,
        # now-unreferenced ones) plus the stable-id map, so ids -
        # and therefore pending keys, selection and created-widget
        # records - survive the snapshot/reopen cycle exactly.
        root = self._writer._root_object
        ids = _ArrayObject()
        objects = _ArrayObject()
        for stable_id in sorted(self._id_to_ref):
            ids.append(_NumberObject(stable_id))
            objects.append(self._id_to_ref[stable_id])
        marker = _DictionaryObject()
        marker[_NameObject("/Ids")] = ids
        marker[_NameObject("/Objects")] = objects
        root[_NameObject(_SNAPSHOT_KEY)] = marker
        try:
            return self._write_bytes()
        finally:
            if _NameObject(_SNAPSHOT_KEY) in root:
                del root[_NameObject(_SNAPSHOT_KEY)]

    def save(self, path, garbage=4, deflate=True, clean=False):
        data = self._optimised_bytes() if garbage else self._write_bytes()
        with open(path, "wb") as handle:
            handle.write(data)


def open_pdf(path=None, stream=None, filetype=None):
    """Open a PDF as an editable _PdfDoc (cloned pypdf writer).

    Encrypted files match the original engine: a non-empty user
    password means needs_pass (the editor rejects the file); an
    owner-password-only file opens normally and saves unencrypted.
    """
    if _PdfWriter is None:
        raise RuntimeError("pypdf is not available")
    if stream is not None:
        data = bytes(stream)
    else:
        with open(path, "rb") as handle:
            data = handle.read()
    reader = _PdfReader(_io.BytesIO(data))
    if reader.is_encrypted:
        try:
            decrypted = reader.decrypt("")
        except Exception:
            decrypted = 0
        if not decrypted:
            return _PdfDoc(_PdfWriter(), needs_pass=True)
    writer = _PdfWriter(clone_from=_io.BytesIO(data))
    return _PdfDoc(writer)



ALIGNMENTS = ["Left", "Center", "Right"]
ZOOM_MIN=0.25; ZOOM_MAX=3.0; MAX_MULTI_SELECT=100
BASE14_FAMILIES = ["Helvetica","Helvetica-Bold","Helvetica-Oblique","Helvetica-BoldOblique","Times-Roman","Times-Bold","Times-Italic","Times-BoldItalic","Courier","Courier-Bold","Courier-Oblique","Courier-BoldOblique"]
ADOBE_FONT_FAMILIES = list(BASE14_FAMILIES)
FONT_HEADER_ADOBE = "Adobe Font"
FONT_HEADER_OTHER = "Other Font"
FONT_SEPARATOR = "===================="
FONT_NONSELECTABLE = set([FONT_HEADER_ADOBE, FONT_HEADER_OTHER, FONT_SEPARATOR])
FIELD_TYPES = {0:"Unknown",1:"Button",2:"Checkbox",3:"Combo box",4:"List box",5:"Radio button",6:"Signature",7:"Text"}
FIELD_TYPE_VALUES = ["Button","Checkbox","Combo box","List box","Radio button","Signature","Text"]
NEW_FIELD_BASE_NAMES = {"Button":"Push Button","Checkbox":"Check Box","Radio button":"Radio Button","Combo box":"Combo Box","List box":"List Box","Signature":"Signature","Text":"Text Field"}
# Victor-approved creation default (2026-12-17): a newly created field
# of every type starts with NO border and NO background colour. Both
# remain fully settable per field afterwards (Widget tab Fill/Border
# colour + Line thickness), so the user can add them back.
NEW_FIELD_STYLE_DEFAULTS = {"fill_color":[],"border_color":[],"border_width":0.0,"line_style":"Solid"}
BUTTON_FIELD_TYPES = ("Button","Checkbox","Radio button")
# /Ff flag bit positions (0-based) matching the PDF reference and Adobe's form
# field Options tab. Inverse flags are shown as positive Adobe options.
FF_READONLY=0; FF_REQUIRED=1; FF_NOEXPORT=2
FF_MULTILINE=12; FF_PASSWORD=13; FF_NOTOGGLE=14; FF_RADIO=15; FF_PUSH=16
FF_COMBO=17; FF_EDIT=18; FF_SORT=19; FF_FILESELECT=20; FF_MULTISELECT=21
FF_NOSPELL=22; FF_NOSCROLL=23; FF_COMB=24; FF_RADIOSUNISON=25; FF_RICHTEXT=26
# (option key, label, bit, inverse) per field type, Adobe Options-tab order.
FIELD_OPTION_ROWS = {
 "Text":[("multiline","Multi-line",FF_MULTILINE,False),("scroll","Scroll long text",FF_NOSCROLL,True),("spell","Check spelling",FF_NOSPELL,True),("password","Password",FF_PASSWORD,False),("comb","Comb of N characters",FF_COMB,False),("richtext","Allow rich text formatting",FF_RICHTEXT,False),("fileselect","File select",FF_FILESELECT,False)],
 "Checkbox":[],
 "Radio button":[("allownone","Allow deselection (no toggle off)",FF_NOTOGGLE,True),("unison","Same value selects all (in unison)",FF_RADIOSUNISON,False)],
 "Combo box":[("editable","Editable (user can type)",FF_EDIT,False),("sort","Sort items",FF_SORT,False),("spell","Check spelling",FF_NOSPELL,True)],
 "List box":[("multiselect","Multiple selection",FF_MULTISELECT,False),("sort","Sort items",FF_SORT,False),("spell","Check spelling",FF_NOSPELL,True)],
 "Button":[],
 "Signature":[],
}
FIELD_OPTION_COMMON = [("readonly","Read only",FF_READONLY,False),("required","Required",FF_REQUIRED,False),("noexport","Do not export value",FF_NOEXPORT,False)]
FIELD_OPTION_MAXLEN_TYPES = ("Text","Combo box")
LINE_STYLES = ["Solid","Dashed","Beveled","Inset","Underline"]
ACTION_KEYS = [("Calculate", "C"), ("Validate", "V"), ("Format", "F"), ("Keystroke", "K"), ("Mouse enter", "E"), ("Mouse exit", "X"), ("Mouse down", "D"), ("Mouse up", "U"), ("Focus", "Fo"), ("Blur", "Bl")]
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

LIGHT={"bg":"#f3f4f6","panel":"#ffffff","panel2":"#f8fafc","text":"#111827","muted":"#374151","accent":"#005fb8","accent_text":"#ffffff","entry":"#ffffff","border":"#475569","canvas":"#d1d5db","field":"#dc2626","selected":"#2563eb","changed":"#d97706","tab":"#e2e8f0","tab_sel":"#ffffff","combo":"#ffffff","scroll_trough":"#e5e7eb","scroll_thumb":"#94a3b8","scroll_arrow":"#334155","button":"#e5e7eb","button_hover":"#d1d5db","button_pressed":"#94a3b8","check_hover":"#e2e8f0","disabled_bg":"#e5e7eb","disabled_fg":"#6b7280","menu_bg":"#ffffff","menu_fg":"#111827","menu_active_bg":"#005fb8","menu_active_fg":"#ffffff","menu_disabled_fg":"#9ca3af"}
DARK={"bg":"#000000","panel":"#111827","panel2":"#1f2937","text":"#ffffff","muted":"#d1d5db","accent":"#93c5fd","accent_text":"#000000","entry":"#030712","border":"#cbd5e1","canvas":"#030712","field":"#f87171","selected":"#60a5fa","changed":"#fbbf24","tab":"#1f2937","tab_sel":"#334155","combo":"#030712","scroll_trough":"#0f172a","scroll_thumb":"#475569","scroll_arrow":"#e5e7eb","button":"#374151","button_hover":"#4b5563","button_pressed":"#1f2937","check_hover":"#374151","disabled_bg":"#111827","disabled_fg":"#6b7280","menu_bg":"#111827","menu_fg":"#ffffff","menu_active_bg":"#60a5fa","menu_active_fg":"#000000","menu_disabled_fg":"#6b7280"}
LIGHT.update(SHARED_LIGHT);DARK.update(SHARED_DARK)

def enumerate_system_font_faces(tk_root):
    """Recursively find font files and every face inside TTC / OTC collections."""
    faces=set(BASE14_FAMILIES+[
        "Times New Roman","Times New Roman Bold","Times New Roman Italic","Times New Roman Bold Italic",
        "Helvetica","Helvetica Bold","Helvetica Oblique","Helvetica Bold Oblique",
        "Courier","Courier Bold","Courier Oblique","Courier Bold Oblique"])
    def clean(value):return " ".join(str(value or "").replace("\x00","").split()).strip()
    def best_name(font,ids):
        table=font.get("name")
        if table is None:return ""
        for name_id in ids:
            found=[]
            for record in table.names:
                if record.nameID!=name_id:continue
                try:value=clean(record.toUnicode())
                except Exception:value=""
                if value:found.append((record.platformID==3,record.langID in (0x409,0),value))
            if found:found.sort(reverse=True);return found[0][2]
        return ""
    def add_face(font):
        family=best_name(font,(16,1));style=best_name(font,(17,2));full=best_name(font,(4,))
        if family:
            face=family if not style or style.lower() in ("regular","normal","roman","book") else clean(family+" "+style)
            if face:faces.add(face)
        if full:faces.add(full)
    paths=set()
    try:
        from matplotlib import font_manager
        for ext in ("ttf","otf","ttc","otc"):
            try:paths.update(font_manager.findSystemFonts(fontpaths=None,fontext=ext))
            except Exception:pass
    except Exception:pass
    if os.name=="nt":roots=[os.path.join(os.environ.get("WINDIR",r"C:\Windows"),"Fonts"),os.path.join(os.environ.get("LOCALAPPDATA",""),"Microsoft","Windows","Fonts")]
    elif sys.platform=="darwin":roots=["/System/Library/Fonts","/Library/Fonts",os.path.expanduser("~/Library/Fonts")]
    else:roots=["/usr/share/fonts","/usr/local/share/fonts",os.path.expanduser("~/.fonts"),os.path.expanduser("~/.local/share/fonts")]
    for root in roots:
        if not root or not os.path.isdir(root):continue
        for folder,dirs,files in os.walk(root):
            for filename in files:
                if filename.lower().endswith((".ttf",".otf",".ttc",".otc")):paths.add(os.path.join(folder,filename))
    try:
        from fontTools.ttLib import TTFont,TTCollection
        for path in sorted(paths):
            try:
                if path.lower().endswith((".ttc",".otc")):
                    collection=TTCollection(path,lazy=True)
                    try:
                        for font in collection.fonts:add_face(font)
                    finally:collection.close()
                else:
                    font=TTFont(path,lazy=True)
                    try:add_face(font)
                    finally:font.close()
            except Exception:pass
    except Exception:
        try:
            from matplotlib import font_manager
            for path in paths:
                try:
                    prop=font_manager.FontProperties(fname=path);family=clean(prop.get_name());style=prop.get_style();weight=prop.get_weight()
                    if not family:continue
                    parts=[family];w=str(weight).lower()
                    if w in ("bold","heavy","black","semibold","demibold") or (w.isdigit() and int(w)>=600):parts.append("Bold")
                    if str(style).lower() in ("italic","oblique"):parts.append("Italic" if style=="italic" else "Oblique")
                    faces.add(" ".join(parts))
                except Exception:pass
        except Exception:pass
    try:
        for family in tkfont.families(tk_root):
            family=clean(family)
            if family and not family.startswith("@"):faces.add(family)
    except Exception:pass
    return sorted(faces,key=lambda x:x.lower())
def font_search_values(all_faces,text):
    q=str(text or "").strip().lower()
    if not q:return list(all_faces)
    starts=[x for x in all_faces if x.lower().startswith(q)]
    return starts or [x for x in all_faces if q in x.lower()]

# --- Phase 2e migration: shared app-dir helper (see header) ---
from workbench.core.app_dir_helpers import app_dir_for
from workbench.core.output_guards import (
    NoOutputError, reject_output_collisions, require_nonempty,
    require_positive, verify_pdf_output)
def app_dir():
    return app_dir_for(__file__)

SETTINGS_FILE = os.path.join(app_dir(), "batch_pdf_form_field_editor_settings.json")

def _validate_suffix(suffix):
    """Output suffix must be a plain name fragment, never silently fixed."""
    text = "" if suffix is None else str(suffix)
    if not text.strip():
        raise NoOutputError(
            "The output suffix is blank. Enter a suffix such as "
            "_fields_edited so outputs cannot overwrite inputs.")
    if any(ch in text for ch in '\\/:*?"<>|') or \
            any(ord(ch) < 32 for ch in text) or text.strip() in (".", ".."):
        raise NoOutputError(
            "The output suffix %r contains path separators or "
            "illegal characters. Use a plain suffix such as "
            "_fields_edited." % text)
    return text


def safe_out(path, outdir, suffix, overwrite):
    base=os.path.splitext(os.path.basename(path))[0]
    suffix=_validate_suffix(suffix)
    out=os.path.join(outdir,base+suffix+".pdf")
    if overwrite or not os.path.exists(out): return out
    n=2
    while os.path.exists(os.path.join(outdir,"%s%s_%d.pdf"%(base,suffix,n))): n+=1
    return os.path.join(outdir,"%s%s_%d.pdf"%(base,suffix,n))


def _validate_field_name(name, what="Field name"):
    text = "" if name is None else str(name).strip()
    if not text:
        raise NoOutputError(
            "%s is blank. Enter a field name; a blank name is never "
            "silently dropped or replaced." % what)
    return text


def _validate_widget_rect(rect, page_rect=None, what="Field rectangle"):
    """Finite, positive-size rectangle, intersecting the page if known."""
    try:
        values = [float(v) for v in rect]
    except Exception:
        raise NoOutputError("%s is not numeric: %r." % (what, rect))
    if len(values) != 4 or not all(_math.isfinite(v) for v in values):
        raise NoOutputError(
            "%s must be four finite numbers (got %r)." % (what, rect))
    x0, y0, x1, y1 = values
    if x1 <= x0 or y1 <= y0:
        raise NoOutputError(
            "%s has zero or negative size (%.2f x %.2f pt). Width "
            "and height must be greater than zero."
            % (what, x1 - x0, y1 - y0))
    if page_rect is not None:
        page = Rect(page_rect)
        if x1 <= page.x0 or x0 >= page.x1 or y1 <= page.y0 or y0 >= page.y1:
            raise NoOutputError(
                "%s (%.0f,%.0f)-(%.0f,%.0f) lies completely off the "
                "page (%.0f x %.0f pt); the field would be invisible."
                % (what, x0, y0, x1, y1, page.width, page.height))
        if x1 - x0 > page.width or y1 - y0 > page.height:
            raise NoOutputError(
                "%s is larger than the page (%.0f x %.0f pt vs page "
                "%.0f x %.0f pt)."
                % (what, x1 - x0, y1 - y0, page.width, page.height))
    return Rect(x0, y0, x1, y1)


def _choice_values(doc, xref):
    """Existing /Opt choices for a widget, as plain strings."""
    typ, value, _owner = inherited_key(doc, int(xref), "Opt")
    if typ != "array":
        return []
    # Reuse the validation array parser: values come back as text.
    import re as _re
    text = str(value)
    # pypdf-port xref_get_key renders arrays; literal strings are
    # parenthesised, nested [export display] pairs keep both parts.
    # Tokenise: plain strings are options; a nested
    # [ (export) (display) ] pair contributes its export value,
    # which is what /V matching needs on duplicate/paste.
    values = []
    pos = 0
    depth = 0
    group = None
    while pos < len(text):
        ch = text[pos]
        if ch == "[":
            depth += 1
            if depth == 2:
                group = []
            pos += 1
        elif ch == "]":
            if depth == 2 and group:
                values.append(group[0])
                group = None
            depth = max(0, depth - 1)
            pos += 1
        elif ch == "(":
            match = _re.match(r'\((?:\\.|[^()\\])*\)', text[pos:])
            if not match:
                break
            value = pdf_text(match.group(0))
            if group is not None:
                group.append(value)
            elif depth == 1:
                values.append(value)
            pos += match.end()
        else:
            pos += 1
    return values


def pdf_string(value):
    return "("+str(value or "").replace("\\","\\\\").replace("(","\\(").replace(")","\\)")+")"

def pdf_text(value):
    """Decode the common PDF literal-string escapes returned by xref_get_key."""
    text=str(value or "")
    if len(text)>=2 and text[0]=="(" and text[-1]==")": text=text[1:-1]
    out=[];i=0
    while i<len(text):
        if text[i]!="\\":out.append(text[i]);i+=1;continue
        i+=1
        if i>=len(text):break
        c=text[i]
        if c in "nrtbf":out.append({"n":"\n","r":"\r","t":"\t","b":"\b","f":"\f"}[c]);i+=1
        elif c in "()\\":out.append(c);i+=1
        elif c in "\r\n":
            if c=="\r" and i+1<len(text) and text[i+1]=="\n":i+=1
            i+=1
        elif c in "01234567":
            j=i
            while j<min(i+3,len(text)) and text[j] in "01234567":j+=1
            code=int(text[i:j],8);out.append(chr(code) if 0<=code<256 else "?");i=j
        else:out.append(c);i+=1
    return "".join(out)

def field_owner(doc,xref,key):
    """Return the object owning an inheritable field key, with a stable widget fallback."""
    try: fallback=int(xref)
    except Exception: return 0
    try:
        typ,val,owner=inherited_key(doc,fallback,key)
        return int(owner) if owner else fallback
    except Exception:
        return fallback

def js_action_object(doc, script):
    xref=doc.get_new_xref()
    doc.update_object(xref, "<< /S /JavaScript /JS %s >>" % pdf_string(script))
    return xref

def key_value(doc, xref, key):
    try: return doc.xref_get_key(int(xref),key)
    except Exception: return ("null","null")

def array_refs_resolved(doc, typ, value):
    """Parse indirect-reference arrays such as /Annots, /Kids, /Fields, /CO.

    These lists are usually direct arrays but may legally be indirect objects
    ("15 0 R"). Returning [] for an indirect list made delete/move rewrite the
    key with an empty array, wiping every entry on the page or field.
    """
    import re
    if typ=="array":
        return [int(x) for x in re.findall(r'(\d+)\s+0\s+R',str(value))]
    if typ=="xref":
        try:target=int(str(value).split()[0])
        except Exception:return []
        try:obj=doc.xref_object(target)
        except Exception:return []
        return [int(x) for x in re.findall(r'(\d+)\s+0\s+R',str(obj))]
    return []

def inherited_key(doc, xref, key):
    seen=set(); cur=int(xref)
    while cur and cur not in seen:
        seen.add(cur); typ,val=key_value(doc,cur,key)
        if typ not in ("null","none") and str(val).strip() not in ("","null"): return typ,val,cur
        typ,val=key_value(doc,cur,"Parent")
        cur=int(str(val).split()[0]) if typ=="xref" else 0
    try:
        typ,val=key_value(doc,doc.pdf_catalog(),"AcroForm")
        if typ=="xref":
            ax=int(str(val).split()[0]); typ,val=key_value(doc,ax,key)
            if typ not in ("null","none"): return typ,val,ax
    except Exception: pass
    return "null","null",None

def extract_js(doc, xref, event_key):
    """Read direct or inherited /AA action and fully decode its PDF string."""
    typ,val,action_owner=inherited_key(doc,xref,"AA/"+event_key)
    if typ=="xref":
        ax=int(str(val).split()[0]);jt,jv=key_value(doc,ax,"JS")
        if jt in ("string","name"):return pdf_text(jv)
        try:
            raw=doc.xref_object(ax,compressed=False);marker="/JS (";pos=raw.find(marker)
            if pos>=0:return pdf_text("("+raw[pos+len(marker):].rsplit(")",1)[0]+")")
        except Exception:pass
    return ""
def rect_tuple(rect): return [round(float(rect.x0),3),round(float(rect.y0),3),round(float(rect.x1),3),round(float(rect.y1),3)]

def font_style_from_resource(resource):
    text=str(resource or "").lower()
    bold=("bold" in text) or text.endswith("bd")
    italic=("italic" in text) or ("oblique" in text) or text.endswith("it")
    if bold and italic: return "Bold Italic"
    if bold: return "Bold"
    if italic: return "Italic"
    return "Regular"

def font_family_from_resource(resource):
    text=str(resource or "").lower()
    if "times" in text: return "Times New Roman"
    if "cour" in text: return "Courier"
    if "helv" in text or "arial" in text: return "Helvetica"
    return str(resource or "Helvetica")

def base14_resource(face, style=None):
    f=str(face or "Helvetica").lower().replace(" ","")
    if "times" in f:
        if "bolditalic" in f or ("bold" in f and ("italic" in f or "oblique" in f)):return "TiBI"
        if "bold" in f:return "TiBo"
        if "italic" in f or "oblique" in f:return "TiIt"
        return "TiRo"
    if "cour" in f:
        if "boldoblique" in f or ("bold" in f and ("italic" in f or "oblique" in f)):return "CoBO"
        if "bold" in f:return "CoBo"
        if "italic" in f or "oblique" in f:return "CoOb"
        return "Cour"
    if "boldoblique" in f or ("bold" in f and ("italic" in f or "oblique" in f)):return "HeBO"
    if "bold" in f:return "HeBo"
    if "italic" in f or "oblique" in f:return "HeOb"
    return "Helv"
def da_color_operator(color):
    vals=list(color or [0])
    if len(vals)==1:return "%g g"%vals[0]
    if len(vals)==3:return "%g %g %g rg"%tuple(vals)
    if len(vals)==4:return "%g %g %g %g k"%tuple(vals)
    return "0 g"
def pdf_color_to_hex(color, empty=""):
    """Convert PDF color components to a user-facing #RRGGBB value."""
    vals=list(color or [])
    if not vals:return empty
    if len(vals)==1:
        rgb=[vals[0],vals[0],vals[0]]
    elif len(vals)==3:
        rgb=vals
    elif len(vals)==4:
        c,m,y,k=[max(0.0,min(1.0,float(v))) for v in vals]
        rgb=[(1-c)*(1-k),(1-m)*(1-k),(1-y)*(1-k)]
    else:return empty
    nums=[max(0,min(255,int(round(float(v)*255)))) for v in rgb]
    return "#%02X%02X%02X"%tuple(nums)

def hex_to_pdf_color(text, allow_empty=True):
    """Convert #RGB or #RRGGBB to PDF RGB components in the 0..1 range."""
    value=str(text or "").strip()
    if not value:
        if allow_empty:return []
        raise ValueError("Enter a hex color such as #336699.")
    if value.startswith("#"):value=value[1:]
    if len(value)==3:value="".join(ch*2 for ch in value)
    if len(value)!=6 or any(ch not in "0123456789abcdefABCDEF" for ch in value):
        raise ValueError("Color must be #RGB or #RRGGBB.")
    return [int(value[i:i+2],16)/255.0 for i in (0,2,4)]

def normalize_hex_color(text, allow_empty=True):
    value=str(text or "").strip()
    if not value and allow_empty:return ""
    return pdf_color_to_hex(hex_to_pdf_color(value,allow_empty=False))

def parse_da(value):
    import re
    text=pdf_text(value) if str(value or "").startswith("(") else str(value or "")
    m=re.search(r'/([^\s]+)\s+([-+]?\d*\.?\d+)\s+Tf\b',text);resource=m.group(1) if m else "";size=float(m.group(2)) if m else 0
    cm=list(re.finditer(r'((?:[-+]?\d*\.?\d+\s+){0,3}[-+]?\d*\.?\d+)\s+(g|rg|k)\b',text));color=[]
    if cm:
        nums=[float(x) for x in cm[-1].group(1).split()];op=cm[-1].group(2)
        if (op,len(nums)) in (("g",1),("rg",3),("k",4)):color=nums
    return resource,size,color

def font_display(resource):
    raw=str(resource or "").strip().lstrip("/")
    names={"Helv":"Helvetica","HeBo":"Helvetica Bold","HeOb":"Helvetica Oblique","HeBO":"Helvetica Bold Oblique","TiRo":"Times New Roman","TiBo":"Times New Roman Bold","TiIt":"Times New Roman Italic","TiBI":"Times New Roman Bold Italic","Cour":"Courier","CoBo":"Courier Bold","CoOb":"Courier Oblique","CoBO":"Courier Bold Oblique"}
    if raw in names:return names[raw]
    if "," in raw:family,style=raw.split(",",1)
    else:family,style=raw,""
    family=family.replace("TimesNewRoman","Times New Roman")
    return (family+(" "+style.replace("BoldItalic","Bold Italic").replace("BoldOblique","Bold Oblique") if style else "")).strip() or "Helvetica"

def selected_font_resource(face):
    names={"Helvetica":"Helv","Helvetica Bold":"HeBo","Helvetica Oblique":"HeOb","Helvetica Bold Oblique":"HeBO","Times New Roman":"TiRo","Times New Roman Bold":"TiBo","Times New Roman Italic":"TiIt","Times New Roman Bold Italic":"TiBI","Courier":"Cour","Courier Bold":"CoBo","Courier Oblique":"CoOb","Courier Bold Oblique":"CoBO"}
    return names.get(str(face),base14_resource(face))

def pdf_array(values):return "["+" ".join("%g"%max(0,min(1,float(v))) for v in values)+"]"
def replace_da(da,resource=None,size=None,color=None):
    import re
    text=pdf_text(da) if str(da or "").startswith("(") else str(da or "");oldr,olds,oldc=parse_da(text)
    if resource is not None or size is not None:
        tf="/%s %g Tf"%(str(resource or oldr or "Helv").lstrip("/"),float(olds if size is None else size))
        text=re.sub(r'/[^\s]+\s+[-+]?\d*\.?\d+\s+Tf\b',tf,text,count=1) if re.search(r'/[^\s]+\s+[-+]?\d*\.?\d+\s+Tf\b',text) else text+" "+tf
    if color is not None:
        text=re.sub(r'(?<![\w.])(?:[-+]?\d*\.?\d+\s+){0,3}[-+]?\d*\.?\d+\s+(?:g|rg|k)\b\s*','',text).strip();text=da_color_operator(color)+" "+text
    return text.strip()

def apply_field_text_color(doc,owner,color):
    """Store text color on the logical field /DA so every Kid inherits it."""
    typ,da,src=inherited_key(doc,owner,"DA")
    if typ in ("null","none"):da="0 g /Helv 0 Tf"
    doc.xref_set_key(int(owner),"DA",pdf_string(replace_da(da,color=color)))

def synchronize_logical_field_colors(doc,owner,colors):
    """Apply common colors to the field and all widgets, then invalidate every /AP.

    Text color is a field attribute in /DA. Fill and border colors are widget
    appearance characteristics in /MK and therefore must be copied to every Kid.
    """
    colors=dict(colors or {})
    if "text_color" in colors:apply_field_text_color(doc,owner,colors["text_color"])
    for page in doc:
        for widget in list(page.widgets() or []):
            if field_owner(doc,widget.xref,"T")!=int(owner):continue
            x=int(widget.xref)
            if "text_color" in colors:
                # Remove a widget override so rebuilt appearances inherit field /DA.
                doc.xref_set_key(x,"DA","null")
            if "fill_color" in colors:
                value=colors["fill_color"]
                doc.xref_set_key(x,"MK/BG",pdf_array(value) if value else "null")
            if "border_color" in colors:
                value=colors["border_color"]
                doc.xref_set_key(x,"MK/BC",pdf_array(value) if value else "null")
            if not regenerate_button_appearance(doc,x):
                doc.xref_set_key(x,"AP","null")
    mark_need_appearances(doc,True)

def ensure_widget_appearance_field(doc,widget_xref):
    """Return the widget itself as the terminal field appearance owner.

    A Widget annotation may also be the terminal field dictionary. Keeping
    widget-specific /DA and /Q directly on that terminal widget is both simpler
    and more interoperable than inserting an unnamed intermediate field node.
    /T, /FT, /Ff and /V continue to inherit from the logical parent, while the
    selected widget's font, size, text color, and alignment remain independent.
    """
    return int(widget_xref)

def apply_appearance(doc,xref,ch):
    """Write widget appearance dictionaries and invalidate the stale normal appearance."""
    xref=int(xref)
    appearance_owner=ensure_widget_appearance_field(doc,xref) if any(k in ch for k in ("font","fontsize","text_color","align")) else xref
    typ,da,src=inherited_key(doc,xref,"DA");da="0 g /Helv 0 Tf" if typ in ("null","none") else da
    if any(k in ch for k in ("font","fontsize","text_color")):
        da=replace_da(da,selected_font_resource(ch["font"]) if "font" in ch else None,float(ch["fontsize"]) if "fontsize" in ch else None,ch.get("text_color") if "text_color" in ch else None)
        synchronize_da_and_font_resource(doc,appearance_owner,da)
    if "align" in ch:doc.xref_set_key(appearance_owner,"Q",str(max(0,min(2,int(ch["align"])))))
    if "fill_color" in ch:doc.xref_set_key(xref,"MK/BG",pdf_array(ch["fill_color"]) if ch["fill_color"] else "null")
    if "border_color" in ch:doc.xref_set_key(xref,"MK/BC",pdf_array(ch["border_color"]) if ch["border_color"] else "null")
    if "border_width" in ch:doc.xref_set_key(xref,"BS/W","%g"%max(0,float(ch["border_width"])))
    if "line_style" in ch:doc.xref_set_key(xref,"BS/S","/"+{"Solid":"S","Dashed":"D","Beveled":"B","Inset":"I","Underline":"U"}.get(ch["line_style"],"S"))
    if ch:
        # Button/signature widgets get a concrete regenerated /AP so a
        # border/background added back (or removed again) shows in
        # every reader; text/choice keep the invalidate-and-regenerate
        # path (generate_text_widget_appearance).
        if not regenerate_button_appearance(doc,xref):
            doc.xref_set_key(xref,"AP","null")
        mark_need_appearances(doc,True)
def _base14_font_info(resource):
    """Return (PDF BaseFont, built-in font code) for an effective /DA font.

    Four-letter DA resources are case-sensitive short codes (this editor writes
    Helv/HeBo/HeOb/HeBO, Cour/CoBo/CoOb/CoBO, TiRo/TiBo/TiIt/TiBI), where the
    suffix casing distinguishes Bold ("Bo") from BoldOblique ("BO"). Longer
    names are matched word-wise on the lowercased text.
    """
    raw=str(resource or "Helv").strip().lstrip("/")
    r=raw.lower().replace(" ","")
    if len(raw)==4 and raw[:2].lower() in ("he","co","ti"):
        fam,suffix=raw[:2].lower(),raw[2:]
        if fam=="ti":
            if suffix=="Ro":return ("Times-Roman","tiro")
            if suffix=="Bo":return ("Times-Bold","tibo")
            if suffix=="It":return ("Times-Italic","tiit")
            if suffix=="BI":return ("Times-BoldItalic","tibi")
        elif fam=="co":
            if suffix=="ur":return ("Courier","cour")
            if suffix=="Bo":return ("Courier-Bold","cobo")
            if suffix=="Ob":return ("Courier-Oblique","coit")
            if suffix in ("BO","BI"):return ("Courier-BoldOblique","cobi")
        else:
            if suffix=="lv":return ("Helvetica","helv")
            if suffix=="Bo":return ("Helvetica-Bold","hebo")
            if suffix=="Ob":return ("Helvetica-Oblique","heit")
            if suffix in ("BO","BI"):return ("Helvetica-BoldOblique","hebi")
    def style_flags(text):
        bold="bold" in text;ital="italic" in text or "oblique" in text
        if text.endswith("bi"):bold=True;ital=True
        elif text.endswith("bo"):bold=True
        elif text.endswith(("it","ob")):ital=True
        return bold,ital
    if "times" in r or r.startswith("ti"):
        bold,ital=style_flags(r)
        if bold and ital:return "Times-BoldItalic","tibi"
        if bold:return "Times-Bold","tibo"
        if ital:return "Times-Italic","tiit"
        return "Times-Roman","tiro"
    if "cour" in r or r.startswith("co"):
        bold,ital=style_flags(r)
        if bold and ital:return "Courier-BoldOblique","cobi"
        if bold:return "Courier-Bold","cobo"
        if ital:return "Courier-Oblique","coit"
        return "Courier","cour"
    bold,ital=style_flags(r)
    if bold and ital:return "Helvetica-BoldOblique","hebi"
    if bold:return "Helvetica-Bold","hebo"
    if ital:return "Helvetica-Oblique","heit"
    return "Helvetica","helv"

def _pdf_stream_text(value):
    return str(value or "").replace("\\","\\\\").replace("(","\\(").replace(")","\\)").replace("\r"," ").replace("\n"," ")

def _effective_number(doc,xref,key,default=0.0):
    t,v,o=inherited_key(doc,xref,key)
    try:return float(v)
    except Exception:return float(default)

def _effective_array(doc,xref,key):
    import re
    t,v,o=inherited_key(doc,xref,key)
    if t!="array":return []
    try:return [float(x) for x in re.findall(r'[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?',str(v))]
    except Exception:return []

def _effective_line_style(doc,xref):
    t,v,o=inherited_key(doc,xref,"BS/S")
    return str(v).strip("/") if t not in ("null","none") else "S"

def _text_width(text,font_code,size):
    try:return _Base14Font(fontname=font_code).text_length(str(text or ""),fontsize=float(size))
    except Exception:return len(str(text or ""))*float(size)*0.5

def ensure_acroform_font_resource(doc, resource):
    """Ensure the /DA font resource is resolvable through /AcroForm /DR /Font."""
    resource=str(resource or "Helv").strip().lstrip("/") or "Helv"
    acro=doc_acroform_xref(doc)
    if not acro:
        acro=doc.get_new_xref()
        doc.update_object(acro,"<< /Fields [] /NeedAppearances false >>")
        doc.xref_set_key(doc.pdf_catalog(),"AcroForm","%d 0 R"%acro)
    dr_type,dr_value=key_value(doc,acro,"DR")
    if dr_type in ("null","none"):
        doc.xref_set_key(acro,"DR","<< /Font << >> >>")
    font_type,font_value=key_value(doc,acro,"DR/Font")
    if font_type in ("null","none"):
        doc.xref_set_key(acro,"DR/Font","<< >>")
    existing_type,existing_value=key_value(doc,acro,"DR/Font/"+resource)
    if existing_type=="xref":return int(str(existing_value).split()[0])
    basefont,fontcode=_base14_font_info(resource)
    font_xref=doc.get_new_xref()
    doc.update_object(font_xref,"<< /Type /Font /Subtype /Type1 /BaseFont /%s /Encoding /WinAnsiEncoding >>"%basefont)
    doc.xref_set_key(acro,"DR/Font/"+resource,"%d 0 R"%font_xref)
    return font_xref
def synchronize_da_and_font_resource(doc,xref,da):
    resource,size,color=parse_da(da)
    resource=resource or "Helv"
    ensure_acroform_font_resource(doc,resource)
    doc.xref_set_key(int(xref),"DA",pdf_string(str(da)))
    return resource
def _appearance_rotation_matrix(rotation, display_w, display_h):
    """Return the /Matrix string for a Form XObject that compensates for page rotation.
    The XObject draws content in display space (after rotation); the matrix transforms
    from display space back to the raw (unrotated) page coordinate space where the
    widget's /Rect is defined."""
    if rotation == 90:
        return "[0 1 -1 0 %g 0]" % display_h
    elif rotation == 180:
        return "[-1 0 0 -1 %g %g]" % (display_w, display_h)
    elif rotation == 270:
        return "[0 -1 1 0 0 %g]" % display_w
    return "[1 0 0 1 0 0]"

def generate_text_widget_appearance(doc,page,widget_xref):
    """Create a concrete widget-specific /AP/N Form XObject for a text widget.
    Accounts for page rotation: content is drawn in display space (after rotation)
    and a compensating Matrix transforms it back to the raw (unrotated) page
    coordinate space where the widget /Rect lives."""
    x=int(widget_xref)
    rt,rv=key_value(doc,x,"Rect")
    if rt!="array":return None
    import re
    nums=[float(n) for n in re.findall(r'[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?',str(rv))]
    if len(nums)!=4:return None
    raw_w=max(0.1,abs(nums[2]-nums[0]));raw_h=max(0.1,abs(nums[3]-nums[1]))
    rotation=int(getattr(page,"rotation",0) or 0)%360
    if rotation in(90,270):
        width,height=raw_h,raw_w
    else:
        width,height=raw_w,raw_h
    dt,dv,ds=inherited_key(doc,x,"DA");resource,size,color=parse_da(dv)
    size=float(size or 0)
    if size<=0:size=max(4.0,min(12.0,height*0.65))
    resource=resource or "Helv"
    ensure_acroform_font_resource(doc,resource)
    basefont,fontcode=_base14_font_info(resource)
    color=list(color or [0])
    value_type,value_raw,value_owner=inherited_key(doc,x,"V")
    value=pdf_text(value_raw) if value_type not in ("null","none") else ""
    qt,qv,qo=inherited_key(doc,x,"Q")
    try:align=max(0,min(2,int(qv)))
    except Exception:align=0
    fill=_effective_array(doc,x,"MK/BG")
    border=_effective_array(doc,x,"MK/BC")
    bw=max(0.0,_effective_number(doc,x,"BS/W",0.0))
    line_style=_effective_line_style(doc,x)
    parts=["/Tx BMC","q"]
    if fill:
        parts.append(da_color_operator(fill));parts.append("0 0 %g %g re f"%(width,height))
    if border and bw>0:
        parts.append(da_color_operator(border).replace(" rg"," RG").replace(" g"," G").replace(" k"," K"))
        parts.append("%g w"%bw)
        if line_style=="D":parts.append("[3 2] 0 d")
        inset=bw/2.0
        parts.append("%g %g %g %g re S"%(inset,inset,max(0.1,width-bw),max(0.1,height-bw)))
    pad=max(1.0,bw+1.0)
    tw=_text_width(value,fontcode,size)
    # Shrink-to-fit like Acrobat: keep single-line text inside the widget width.
    if tw>max(1.0,width-2.0*pad) and tw>0:
        size=max(4.0,size*max(1.0,width-2.0*pad)/tw)
        tw=_text_width(value,fontcode,size)
    if align==1:tx=max(pad,(width-tw)/2.0)
    elif align==2:tx=max(pad,width-pad-tw)
    else:tx=pad
    # True vertical center-center: center the font ink box (ascender+descender),
    # not the baseline. Falls back to 0.8/-0.2 when metrics are unavailable.
    try:
        _probe=_Base14Font(fontname=fontcode)
        _asc=float(_probe.ascender if _probe.ascender else 0.8)
        _desc=float(_probe.descender if _probe.descender else -0.2)
        del _probe
    except Exception:_asc,_desc=0.8,-0.2
    if _asc<=0:_asc=0.8
    if _desc>=0:_desc=-0.2
    _center_baseline=height/2.0-(_asc+_desc)/2.0*size
    _low=0.5-_desc*size
    _high=height-0.5-_asc*size
    if _high>=_low:ty=max(_low,min(_high,_center_baseline))
    else:ty=max(0.5,min(max(0.5,height-size*0.20),(height-size)/2.0+size*0.20))
    parts.extend(["q","0 0 %g %g re W n"%(width,height),
                  "BT",da_color_operator(color),"/F0 %g Tf"%size,
                  "1 0 0 1 %g %g Tm"%(tx,ty),"(%s) Tj"%_pdf_stream_text(value),"ET","Q","Q","EMC"])
    font_xref=doc.get_new_xref()
    doc.update_object(font_xref,"<< /Type /Font /Subtype /Type1 /BaseFont /%s /Encoding /WinAnsiEncoding >>"%basefont)
    ap_xref=doc.get_new_xref()
    matrix=_appearance_rotation_matrix(rotation,width,height)
    ap_dict="<< /Type /XObject /Subtype /Form /FormType 1 /BBox [0 0 %g %g] /Matrix %s /Resources << /Font << /F0 %d 0 R >> >> >>"%(width,height,matrix,font_xref)
    doc.update_object(ap_xref,ap_dict)
    doc.update_stream(ap_xref,"\n".join(parts).encode("latin-1","replace"))
    doc.xref_set_key(x,"AP","<< /N %d 0 R >>"%ap_xref)
    doc.xref_set_key(x,"AS","null")
    return ap_xref

def regenerate_text_appearances(doc,owner_xrefs=None,widget_keys=None):
    """Regenerate explicit /AP/N streams for text and choice field owners or widgets."""
    owners=set(int(x) for x in (owner_xrefs or []));keys=set(widget_keys or [])
    made=[]
    for pg in range(doc.page_count):
        page=doc.load_page(pg)
        for widget in list(page.widgets() or []):
            x=int(widget.xref);owner=field_owner(doc,x,"T")
            ft=inherited_key(doc,x,"FT")[1]
            if str(ft) not in ("/Tx","/Ch"):continue
            if owner in owners or (pg,x) in keys:
                ap=generate_text_widget_appearance(doc,page,x)
                if ap:made.append((pg,x,ap))
    return made

def regenerate_button_appearance(doc,widget_xref):
    """Regenerate the stored /AP for a button/signature widget from its
    current /MK /BG /BC, /BS, /DA and state, using the creation recipes.

    Text/choice appearances are regenerated by
    generate_text_widget_appearance; button and signature widgets used
    to have their /AP nulled on an appearance edit, leaving the look
    (including a border/background the user added back, and the
    centred checkbox tick) to each reader's regeneration - and a
    signature field rendered blank. Writing the concrete appearance
    keeps the add-back controls honest in every reader. Returns True
    when an appearance was written."""
    x=int(widget_xref)
    ft=str(inherited_key(doc,x,"FT")[1] or "")
    if ft not in ("/Btn","/Sig"):return False
    for pg in range(doc.page_count):
        page=doc.load_page(pg)
        for widget in list(page.widgets() or []):
            if int(widget.xref)!=x:continue
            spec=_NewWidget()
            spec.field_type=int(widget.field_type)
            spec.rect=Rect(widget.rect)
            state=str(key_value(doc,x,"AS")[1] or "")
            value=widget.field_value
            if spec.field_type in (2,5):
                spec.field_value="Yes" if state=="/Yes" or str(value)=="Yes" else "Off"
            else:
                spec.field_value="" if value is None else str(value)
            dt,dv,ds=inherited_key(doc,x,"DA");resource,size,color=parse_da(dv)
            spec.text_font=resource or "Helv"
            spec.text_fontsize=float(size or 10)
            spec.text_color=list(color or [0])
            spec.fill_color=list(_effective_array(doc,x,"MK/BG") or []) or None
            spec.border_color=list(_effective_array(doc,x,"MK/BC") or []) or None
            spec.border_width=max(0.0,_effective_number(doc,x,"BS/W",0.0))
            spec.border_style=_effective_line_style(doc,x) or "S"
            appearance,parent_value,widget_state=page._creation_streams(
                spec,widget.rect.width,widget.rect.height)
            obj=doc._id_to_ref[x].get_object()
            obj[_NameObject("/AP")]=appearance
            if widget_state is not None:
                obj[_NameObject("/AS")]=_NameObject(widget_state)
            doc._touch()
            return True
    return False

def all_field_owners(doc):
    out={}
    for page in doc:
        for w in list(page.widgets() or []):
            if w.field_name:out.setdefault(w.field_name,field_owner(doc,w.xref,"T"))
    return out

def set_live_value(doc,owner,value):doc.xref_set_key(owner,"V",pdf_string(value))

def field_accepts_text_value(doc,xref):
    """Button and signature fields carry /V as a PDF name; writing a string corrupts them."""
    ft=str(inherited_key(doc,int(xref),"FT")[1] or "")
    return ft not in ("/Btn","/Sig")

def remember_original_value(doc,path,owner,store):
    """Record the pre-edit effective /V once so Reset can restore it exactly."""
    if owner in store.setdefault(path,{}):return
    typ,val,_=inherited_key(doc,int(owner),"V")
    store[path][owner]=(typ,val)
def _safe_numeric_expression(expression):
    """Evaluate arithmetic only. No names, calls, attributes, or subscripts are allowed."""
    import ast,operator
    binary={ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,ast.Div:operator.truediv,ast.Mod:operator.mod,ast.Pow:operator.pow}
    unary={ast.UAdd:operator.pos,ast.USub:operator.neg}
    def walk(node):
        if isinstance(node,ast.Expression):return walk(node.body)
        if isinstance(node,ast.Constant) and isinstance(node.value,(int,float)):return node.value
        if isinstance(node,ast.BinOp) and type(node.op) in binary:return binary[type(node.op)](walk(node.left),walk(node.right))
        if isinstance(node,ast.UnaryOp) and type(node.op) in unary:return unary[type(node.op)](walk(node.operand))
        raise ValueError("unsupported expression")
    value=walk(ast.parse(expression,mode="eval"))
    if not isinstance(value,(int,float)) or value!=value or abs(value)>1e308:raise ValueError("invalid result")
    return value

def evaluate_calculation_script(script,get_value):
    """Evaluate common Acrobat Calculate scripts and return (supported, result)."""
    import re
    text=str(script or "").replace("\r","\n")
    # Resolve simple variables assigned from this.getField(...).value.
    variables={}
    for var,name in re.findall(r'(?:var\s+)?([A-Za-z_$][\w$]*)\s*=\s*(?:this\.)?getField\s*\(\s*["\']([^"\']+)["\']\s*\)\.value\s*;',text):
        variables[var]=str(get_value(name))
    matches=re.findall(r'event\.value\s*=\s*(.+?)(?:;|$)',text,re.S)
    if not matches:return False,None
    expr=matches[-1].strip()
    # String prefix + field value, e.g. "LOT " + text1Value.
    m=re.fullmatch(r'["\']([^"\']*)["\']\s*\+\s*([A-Za-z_$][\w$]*)',expr)
    if m and m.group(2) in variables:return True,m.group(1)+variables[m.group(2)]
    # Direct variable copy.
    if re.fullmatch(r'[A-Za-z_$][\w$]*',expr) and expr in variables:return True,variables[expr]
    # A direct field copy must remain text. Test it before numeric coercion,
    # otherwise a date such as 01-01-2030 fails float conversion and becomes 0.
    direct=re.fullmatch(r'(?:this\.)?getField\s*\(\s*["\']([^"\']+)["\']\s*\)\.value',expr)
    if direct:return True,str(get_value(direct.group(1)))
    # Replace field reads with numeric literals only for genuine arithmetic.
    def field_number(match):
        try:return repr(float(str(get_value(match.group(1))).strip() or 0))
        except Exception:return "0.0"
    numeric=re.sub(r'(?:AFMakeNumber\s*\(\s*)?(?:this\.)?getField\s*\(\s*["\']([^"\']+)["\']\s*\)\.value\s*\)?',field_number,expr)
    for name,value in variables.items():
        try:number=repr(float(str(value).strip() or 0))
        except Exception:number="0.0"
        numeric=re.sub(r'\b'+re.escape(name)+r'\b',number,numeric)
    numeric=re.sub(r'AFMakeNumber\s*\(\s*([^()]+)\s*\)',r'(\1)',numeric)
    if re.fullmatch(r'[0-9eE+\-*/%.()\s]+',numeric):
        try:
            result=_safe_numeric_expression(numeric)
            return True,("%g"%result)
        except Exception:pass
    return False,None

def recalculate_all_fields(doc):
    """Recalculate supported /AA/C scripts in /CO order and invalidate changed appearances."""
    import re
    acro=doc_acroform_xref(doc)
    if not acro:return [],[]
    typ,co=key_value(doc,acro,"CO");owners=all_field_owners(doc);changed=[];unsupported=[]
    if typ!="array":return changed,unsupported
    by_owner={owner:name for name,owner in owners.items()}
    def getv(name):
        owner=owners.get(name)
        if not owner:return ""
        t,v=inherited_key(doc,owner,"V")[:2]
        return pdf_text(v) if t not in ("null","none") else ""
    for owner in map(int,re.findall(r'(\d+)\s+0\s+R',str(co))):
        script=extract_js(doc,owner,"C")
        if not script:continue
        supported,result=evaluate_calculation_script(script,getv)
        if not supported:
            unsupported.append(by_owner.get(owner,str(owner)));continue
        old=getv(by_owner.get(owner,"")) if owner in by_owner else ""
        set_live_value(doc,owner,result)
        if str(old)!=str(result):changed.append(owner)
        # Do not delete /AP here. Output regenerates explicit appearances after
        # the complete calculation order has finished.
    return changed,unsupported

def install_open_recalculation(doc):
    """Ask Acrobat/Reader to execute the document calculation order immediately on open."""
    catalog=doc.pdf_catalog();typ,current=key_value(doc,catalog,"OpenAction")
    script='try { this.calculateNow(); } catch (e) {}'
    action=js_action_object(doc,script)
    # Chain any pre-existing OpenAction (JavaScript or otherwise) as Next so
    # the original open-time behavior is preserved after calculateNow().
    if typ=="xref":
        try:doc.xref_set_key(action,"Next",str(current))
        except Exception:pass
    doc.xref_set_key(catalog,"OpenAction","%d 0 R"%action)
    return action

def effective_field_value(doc, xref, widget_value):
    # /V is inheritable. A widget can have no direct /V while its parent owns it.
    typ,val,src=inherited_key(doc,xref,"V")
    if typ not in ("null","none"):
        return pdf_text(val)
    return "" if widget_value is None else str(widget_value)

def doc_acroform_xref(doc):
    typ,val=key_value(doc,doc.pdf_catalog(),"AcroForm")
    if typ=="xref":
        try:return int(str(val).split()[0])
        except Exception:return None
    return None

def extract_getfield_names(script):
    import re
    return re.findall(r'getField\s*\(\s*["\']([^"\']+)["\']\s*\)',str(script or ""))

def repair_missing_short_field_calculations(doc):
    """Restore missing Short EXP / Short LOT /AA/C actions without changing values or appearances."""
    by_name={}
    for page in doc:
        for widget in list(page.widgets() or []):
            name=widget.field_name or ""
            if name:by_name.setdefault(name,[]).append(widget)
    repaired=[]
    for short_name in ("Short EXP","Short LOT"):
        shorts=by_name.get(short_name,[])
        if not shorts:continue
        short_widget=shorts[0];short_owner=field_owner(doc,short_widget.xref,"T")
        # Accept a valid action on either the logical owner or terminal widget.
        existing=extract_js(doc,short_owner,"C") or extract_js(doc,short_widget.xref,"C")
        if existing:continue
        long_name="Long "+short_name[6:];source=None
        for long_widget in by_name.get(long_name,[]):
            long_owner=field_owner(doc,long_widget.xref,"T")
            script=extract_js(doc,long_owner,"C") or extract_js(doc,long_widget.xref,"C")
            names=extract_getfield_names(script)
            if names:
                source=names[0];break
        # These are safe form-specific fallbacks when the paired Long action is absent.
        fallback={"Short EXP":"Text5","Short LOT":"Text1"}.get(short_name)
        if not source and fallback in by_name:source=fallback
        if not source:continue
        script='event.value = this.getField("%s").value;' % source.replace('"','\\"')
        ax=js_action_object(doc,script)
        doc.xref_set_key(short_owner,"AA/C","%d 0 R"%ax)
        repaired.append(short_owner)
    acro=doc_acroform_xref(doc)
    if acro and repaired:
        import re
        typ,value=key_value(doc,acro,"CO")
        refs=[int(x) for x in re.findall(r'(\d+)\s+0\s+R',str(value))] if typ=="array" else []
        for owner in repaired:
            if owner not in refs:refs.append(owner)
        doc.xref_set_key(acro,"CO","["+" ".join("%d 0 R"%x for x in refs)+"]")
    return repaired
def check_and_repair_calculation_order(doc, repair=False, recalculate=False):
    """Audit /AA/C actions against /AcroForm /CO and optionally repair them.

    The existing valid /CO order is preserved. Duplicate, stale and invalid
    references are removed only in repair mode. Missing calculated owners are
    appended in document encounter order. A Calculate action found directly on
    a child widget is copied to its logical field owner without deleting the
    original entry.
    """
    import re
    acro=doc_acroform_xref(doc)
    report={"acroform_xref":acro,"calculated":[],"co_before":[],"co_after":[],
            "missing":[],"duplicates":[],"stale":[],"invalid":[],
            "promoted":[],"recalculated":[],"unsupported":[],"changed":False}
    if not acro:
        report["invalid"].append("Document has no /AcroForm dictionary.")
        return report
    owners=[];owner_names={};direct_action_refs={}
    for pg in range(doc.page_count):
        page=doc.load_page(pg)
        for widget in list(page.widgets() or []):
            x=int(widget.xref);owner=field_owner(doc,x,"T")
            if owner not in owners:owners.append(owner)
            if owner not in owner_names:owner_names[owner]=widget.field_name or "(unnamed)"
            ot,ov=inherited_key(doc,owner,"AA/C")[:2]
            wt,wv=key_value(doc,x,"AA/C")
            owner_script=extract_js(doc,owner,"C")
            widget_script=extract_js(doc,x,"C") if x!=owner else owner_script
            if not owner_script and widget_script and wt=="xref":
                direct_action_refs[owner]=(int(str(wv).split()[0]),x)
        del page
    calculated=[]
    for owner in owners:
        script=extract_js(doc,owner,"C")
        if not script and owner in direct_action_refs:
            action_xref,child_xref=direct_action_refs[owner]
            if repair:
                doc.xref_set_key(owner,"AA/C","%d 0 R"%action_xref)
                report["promoted"].append({"owner":owner,"name":owner_names.get(owner,""),"child":child_xref})
                script=extract_js(doc,owner,"C")
            else:
                script=extract_js(doc,child_xref,"C")
        if script:
            calculated.append(owner)
            report["calculated"].append({"owner":owner,"name":owner_names.get(owner,""),"script":script})
    typ,value=key_value(doc,acro,"CO")
    before=[int(x) for x in re.findall(r'(\d+)\s+0\s+R',str(value))] if typ=="array" else []
    report["co_before"]=list(before)
    seen=set();valid=[]
    calculated_set=set(calculated);owner_set=set(owners)
    for ref in before:
        if ref in seen:
            report["duplicates"].append(ref);continue
        seen.add(ref)
        if ref not in owner_set:
            report["invalid"].append(ref);continue
        if ref not in calculated_set:
            report["stale"].append(ref);continue
        valid.append(ref)
    report["missing"]=[owner for owner in calculated if owner not in seen]
    after=list(valid)
    for owner in calculated:
        if owner not in after:after.append(owner)
    report["co_after"]=after
    if repair:
        doc.xref_set_key(acro,"CO","["+" ".join("%d 0 R"%x for x in after)+"]")
        report["changed"]=bool(report["missing"] or report["duplicates"] or report["stale"] or report["invalid"] or report["promoted"] or before!=after)
        if recalculate:
            changed,unsupported=recalculate_all_fields(doc)
            report["recalculated"]=list(changed)
            report["unsupported"]=list(unsupported)
            if changed:
                regenerate_text_appearances(doc,owner_xrefs=set(changed))
            if unsupported:
                install_open_recalculation(doc)
            acro=doc_acroform_xref(doc)
            if acro:doc.xref_set_key(acro,"NeedAppearances","false")
    return report
def set_widget_rect_low_level(doc, page, widget_xref, page_rect):
    """Write /Rect without calling Widget.update(), which can reset inherited /DA and /Q."""
    r=_validate_widget_rect(page_rect, what="Widget rectangle")
    try:
        pdf_rect=r * ~page.transformation_matrix
    except Exception as exc:
        import logging; logging.warning("set_widget_rect_low_level de-rotation failed (xref %s): %s", widget_xref, exc)
        pdf_rect=r
    value="[%g %g %g %g]"%(pdf_rect.x0,pdf_rect.y0,pdf_rect.x1,pdf_rect.y1)
    doc.xref_set_key(int(widget_xref),"Rect",value)

def mark_need_appearances(doc, enabled=True):
    acro=doc_acroform_xref(doc)
    if acro:
        doc.xref_set_key(acro,"NeedAppearances","true" if enabled else "false")

def remove_widget_appearance(doc, widget_xref):
    """Force Acrobat to rebuild from the effective field /DA and /Q after a value edit."""
    doc.xref_set_key(int(widget_xref),"AP","null")

def snapshot_direct_keys(doc, xref, keys=("DA","Q")):
    return {k:key_value(doc,xref,k) for k in keys}

def restore_direct_keys(doc, xref, snapshot):
    for key,(typ,val) in snapshot.items():
        doc.xref_set_key(int(xref),key,"null" if typ in ("null","none") else str(val))

def translate_rect_within_page(rect,page_rect,dx,dy):
    """Translate a rectangle without changing its size and keep it on the page."""
    r=Rect(rect);p=Rect(page_rect)
    dx=float(dx);dy=float(dy)
    if dx<0:dx=max(dx,p.x0-r.x0)
    elif dx>0:dx=min(dx,p.x1-r.x1)
    if dy<0:dy=max(dy,p.y0-r.y0)
    elif dy>0:dy=min(dy,p.y1-r.y1)
    return Rect(r.x0+dx,r.y0+dy,r.x1+dx,r.y1+dy)

# ---------------------------------------------------------------------------
# Post-generation validation and bounded automatic repair
# ---------------------------------------------------------------------------
def _validation_refs(doc,xref,key):
    typ,value=key_value(doc,int(xref),key)
    return array_refs_resolved(doc,typ,value)

def _validation_write_refs(doc,xref,key,refs):
    unique=[]
    for ref in refs:
        ref=int(ref)
        if ref not in unique:unique.append(ref)
    doc.xref_set_key(int(xref),key,"["+" ".join("%d 0 R"%x for x in unique)+"]")

def _validation_ap_info(doc,widget_xref):
    import re
    result={"exists":False,"xref":None,"bbox":None,"has_text_operator":False,"font_resolves":False,"stream_length":0}
    typ,value=key_value(doc,int(widget_xref),"AP/N")
    if typ!="xref":
        ap_type,ap_value=key_value(doc,int(widget_xref),"AP")
        if ap_type=="dict":
            m=re.search(r'/N\s+(\d+)\s+0\s+R',str(ap_value))
            if m:typ,value="xref",m.group(1)+" 0 R"
    if typ!="xref":return result
    try:ax=int(str(value).split()[0])
    except Exception:return result
    result["exists"]=True;result["xref"]=ax
    bt,bv=key_value(doc,ax,"BBox")
    if bt=="array":
        nums=[float(x) for x in re.findall(r'[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?',str(bv))]
        if len(nums)>=4:result["bbox"]=nums[:4]
    try:
        stream=doc.xref_stream(ax) or b""
        text=stream.decode("latin-1","ignore")
        result["stream_length"]=len(stream)
        result["has_text_operator"]=(" Tj" in text or " TJ" in text)
    except Exception:pass
    ft,fv=key_value(doc,ax,"Resources/Font/F0")
    result["font_resolves"]=(ft=="xref")
    return result

def _validation_widget_style(doc,xref):
    dt,dv,_=inherited_key(doc,xref,"DA");resource,size,color=parse_da(dv)
    qt,qv,_=inherited_key(doc,xref,"Q")
    try:align=int(qv)
    except Exception:align=0
    return {"font":resource or "Helv","font_size":round(float(size or 0),4),
            "text_color":[round(float(x),6) for x in (color or [0])],"align":align,
            "fill_color":[round(float(x),6) for x in _effective_array(doc,xref,"MK/BG")],
            "border_color":[round(float(x),6) for x in _effective_array(doc,xref,"MK/BC")],
            "border_width":round(float(_effective_number(doc,xref,"BS/W",0)),4),
            "line_style":_effective_line_style(doc,xref)}

def build_pdf_validation_manifest(doc,affected_owners=None,affected_widgets=None):
    """Capture the intended final form state before saving and xref renumbering."""
    affected_owners=set(int(x) for x in (affected_owners or []))
    affected_widgets=set((int(p),int(x)) for p,x in (affected_widgets or []))
    fields={};widgets=[];owner_names={}
    acro=doc_acroform_xref(doc);co_refs=_validation_refs(doc,acro,"CO") if acro else []
    for pg in range(doc.page_count):
        page=doc.load_page(pg)
        for widget in list(page.widgets() or []):
            x=int(widget.xref);owner=field_owner(doc,x,"T");name=widget.field_name or "(unnamed:%d)"%owner
            owner_names[owner]=name
            ft=inherited_key(doc,x,"FT")[1]
            vt,vv,_=inherited_key(doc,x,"V");value=pdf_text(vv) if vt not in ("null","none") else ""
            field=fields.setdefault(name,{"name":name,"type":str(ft),"value":str(value),
                "flags":int(getattr(widget,"field_flags",0) or 0),"calculate":extract_js(doc,owner,"C"),
                "in_calculation_order":owner in co_refs,"widget_count":0,"affected":owner in affected_owners})
            field["widget_count"]+=1;field["affected"]=field["affected"] or (pg,x) in affected_widgets
            style=_validation_widget_style(doc,x);ap=_validation_ap_info(doc,x)
            widgets.append({"field":name,"page":pg,"rect":rect_tuple(widget.rect),"type":str(ft),
                "affected":((pg,x) in affected_widgets or owner in affected_owners),"style":style,"ap":ap})
        del page
    owners_by_name={}
    for owner,name in owner_names.items():owners_by_name.setdefault(name,[]).append(owner)
    duplicate_names=sorted(name for name,owners in owners_by_name.items() if len(owners)>1)
    return {"page_count":doc.page_count,"fields":fields,"widgets":widgets,
            "duplicate_field_names":duplicate_names,
            "calculation_order_names":[owner_names.get(x,"xref:%d"%x) for x in co_refs]}

def _validation_nearest_widget(expected,candidates,tolerance=2.0):
    same=[w for w in candidates if w["field"]==expected["field"] and int(w["page"])==int(expected["page"])]
    if not same:return None
    er=expected["rect"]
    return min(same,key=lambda w:sum(abs(float(a)-float(b)) for a,b in zip(er,w["rect"])))

def _validation_render_difference(doc,page_index,rect,dpi=108):
    """Return annotation-vs-clean average difference in a widget region."""
    try:
        page=doc.load_page(int(page_index));scale=float(dpi)/72.0
        full=page.get_pixmap(matrix=Matrix(scale,scale),alpha=False,annots=True)
        clean=page.get_pixmap(matrix=Matrix(scale,scale),alpha=False,annots=False)
        r=Rect(rect);x0=max(0,int(r.x0*scale));y0=max(0,int(r.y0*scale));x1=min(full.width,int(r.x1*scale)+1);y1=min(full.height,int(r.y1*scale)+1)
        if x1<=x0 or y1<=y0:return 0.0
        a=full.samples;b=clean.samples;n=full.n;stride=full.width*n;total=count=0
        step=max(1,int(max(x1-x0,y1-y0)/160))
        for y in range(y0,y1,step):
            row=y*stride
            for x in range(x0,x1,step):
                pos=row+x*n
                for c in range(min(3,n)):
                    total+=abs(a[pos+c]-b[pos+c]);count+=1
        return float(total)/max(1,count)
    except Exception:return 0.0

def validate_pdf_against_manifest(doc,manifest,visual_check=True):
    """Return a JSON-safe report. Errors block finalization; warnings do not."""
    report={"passed":True,"errors":[],"warnings":[],"repairs":[],"stats":{}}
    actual=build_pdf_validation_manifest(doc)
    for name in actual.get("duplicate_field_names",[]):
        report["errors"].append(
            "Duplicate logical field name '%s': two separate fields "
            "share one name, so values would merge. Rename one field."%name)
    for widget in actual.get("widgets",[]):
        rect=widget.get("rect") or (0,0,0,0)
        if rect[2]<=rect[0] or rect[3]<=rect[1]:
            report["errors"].append(
                "Widget for field '%s' page %d has zero or negative size."
                %(widget.get("field"),int(widget.get("page",0))+1))
    if actual["page_count"]!=manifest.get("page_count"):
        report["errors"].append("Page count changed: expected %s, actual %s."%(manifest.get("page_count"),actual["page_count"]))
    # Field values, types, widget counts and calculation registration.
    for name,expected in manifest.get("fields",{}).items():
        got=actual["fields"].get(name)
        if not got:
            report["errors"].append("Logical field '%s' is missing."%name);continue
        if str(got.get("type"))!=str(expected.get("type")):report["errors"].append("Field '%s' type changed."%name)
        if str(got.get("value"))!=str(expected.get("value")):report["errors"].append("Field '%s' value mismatch: expected %r, actual %r."%(name,expected.get("value"),got.get("value")))
        if int(got.get("widget_count",0))!=int(expected.get("widget_count",0)):report["errors"].append("Field '%s' widget count mismatch."%name)
        if expected.get("calculate"):
            if not got.get("calculate"):report["errors"].append("Field '%s' lost its Calculate script."%name)
            if not got.get("in_calculation_order"):report["errors"].append("Calculated field '%s' is missing from /AcroForm /CO."%name)
    # Structural references and duplicate /CO checks.
    acro=doc_acroform_xref(doc);root_fields=set(_validation_refs(doc,acro,"Fields")) if acro else set();co=_validation_refs(doc,acro,"CO") if acro else []
    if len(co)!=len(set(co)):report["errors"].append("/AcroForm /CO contains duplicate references.")
    calc_owners=set()
    for pg in range(doc.page_count):
        page_xref=doc.page_xref(pg);annots=set(_validation_refs(doc,page_xref,"Annots"));page=doc.load_page(pg)
        for widget in list(page.widgets() or []):
            x=int(widget.xref);owner=field_owner(doc,x,"T")
            if x not in annots:report["errors"].append("Widget xref %d is missing from page %d /Annots."%(x,pg+1))
            pt,pv=key_value(doc,x,"P")
            if pt!="xref" or int(str(pv).split()[0])!=int(page_xref):report["errors"].append("Widget xref %d has an invalid /P page reference."%x)
            if owner!=x:
                if x not in _validation_refs(doc,owner,"Kids"):report["errors"].append("Widget xref %d is absent from parent xref %d /Kids."%(x,owner))
                if x in root_fields:report["errors"].append("Child widget xref %d is incorrectly top-level in /Fields."%x)
            if owner not in root_fields:report["errors"].append("Logical owner xref %d is missing from /AcroForm /Fields."%owner)
            if extract_js(doc,owner,"C"):calc_owners.add(owner)
        del page
    for owner in calc_owners:
        if co.count(owner)!=1:report["errors"].append("Calculated owner xref %d occurs %d times in /CO."%(owner,co.count(owner)))
    for owner in co:
        if owner not in calc_owners:report["errors"].append("Stale or invalid /CO reference xref %d."%owner)
    # Widget properties and appearances.
    actual_widgets=actual.get("widgets",[])
    used=set()
    for expected in manifest.get("widgets",[]):
        got=_validation_nearest_widget(expected,[w for i,w in enumerate(actual_widgets) if i not in used])
        if not got:
            report["errors"].append("Widget for field '%s' on page %d is missing."%(expected["field"],expected["page"]+1));continue
        idx=actual_widgets.index(got);used.add(idx)
        if any(abs(float(a)-float(b))>0.35 for a,b in zip(expected["rect"],got["rect"])):
            report["errors"].append("Widget '%s' page %d rectangle mismatch."%(expected["field"],expected["page"]+1))
        if expected.get("affected"):
            for key in ("font","font_size","align","fill_color","border_color","border_width","line_style"):
                if got["style"].get(key)!=expected["style"].get(key):
                    report["errors"].append("Widget '%s' page %d %s mismatch."%(expected["field"],expected["page"]+1,key))
            if expected["type"] in ("/Tx","/Ch"):
                ap=got.get("ap",{})
                if not ap.get("exists"):report["errors"].append("Widget '%s' page %d has no /AP/N."%(expected["field"],expected["page"]+1))
                else:
                    bbox=ap.get("bbox");width=abs(expected["rect"][2]-expected["rect"][0]);height=abs(expected["rect"][3]-expected["rect"][1])
                    if not bbox or abs(abs(bbox[2]-bbox[0])-width)>0.5 or abs(abs(bbox[3]-bbox[1])-height)>0.5:
                        report["errors"].append("Widget '%s' page %d appearance /BBox does not match /Rect."%(expected["field"],expected["page"]+1))
                    if expected["field"] in manifest["fields"] and manifest["fields"][expected["field"]].get("value") and not ap.get("has_text_operator"):
                        report["errors"].append("Widget '%s' page %d appearance has no text drawing operator."%(expected["field"],expected["page"]+1))
                    if not ap.get("font_resolves"):report["errors"].append("Widget '%s' page %d appearance font resource is unresolved."%(expected["field"],expected["page"]+1))
                if visual_check:
                    diff=_validation_render_difference(doc,expected["page"],expected["rect"])
                    if diff<0.35 and (manifest["fields"].get(expected["field"],{}).get("value") or expected["style"].get("fill_color") or expected["style"].get("border_color")):
                        report["warnings"].append("Widget '%s' page %d is structurally present but visually close to the annotation-free page; verify very small or low-contrast text in Acrobat."%(expected["field"],expected["page"]+1))
    report["stats"]={"expected_fields":len(manifest.get("fields",{})),"actual_fields":len(actual.get("fields",{})),"expected_widgets":len(manifest.get("widgets",[])),"actual_widgets":len(actual_widgets),"errors":len(report["errors"]),"warnings":len(report["warnings"])}
    report["passed"]=not report["errors"]
    return report

def repair_pdf_for_manifest(doc,manifest,report=None):
    """Perform conservative repairs: references, /CO, fonts and text appearances."""
    repaired=[];acro=doc_acroform_xref(doc)
    if not acro:
        acro=doc.get_new_xref();doc.update_object(acro,"<< /Fields [] /CO [] /NeedAppearances false >>");doc.xref_set_key(doc.pdf_catalog(),"AcroForm","%d 0 R"%acro);repaired.append("Created /AcroForm.")
    roots=_validation_refs(doc,acro,"Fields")
    owner_widgets={};widget_pages={}
    for pg in range(doc.page_count):
        page_xref=doc.page_xref(pg);annots=_validation_refs(doc,page_xref,"Annots");page=doc.load_page(pg)
        for widget in list(page.widgets() or []):
            x=int(widget.xref);owner=field_owner(doc,x,"T");owner_widgets.setdefault(owner,[]).append(x);widget_pages[x]=pg
            if x not in annots:annots.append(x);repaired.append("Restored widget %d to page %d /Annots."%(x,pg+1))
            doc.xref_set_key(x,"P","%d 0 R"%page_xref)
            if owner not in roots:roots.append(owner);repaired.append("Restored logical owner %d to /Fields."%owner)
        _validation_write_refs(doc,page_xref,"Annots",annots);del page
    for owner,kids in owner_widgets.items():
        if owner in kids and len(kids)==1:continue
        child_kids=[x for x in kids if x!=owner]
        if child_kids:
            _validation_write_refs(doc,owner,"Kids",child_kids)
            for x in child_kids:
                doc.xref_set_key(x,"Parent","%d 0 R"%owner)
                roots=[r for r in roots if r!=x]
    _validation_write_refs(doc,acro,"Fields",roots)
    calc_report=check_and_repair_calculation_order(doc,repair=True,recalculate=True)
    if calc_report.get("changed") or calc_report.get("recalculated"):repaired.append("Repaired calculation order and supported calculated values.")
    affected_fields={name for name,f in manifest.get("fields",{}).items() if f.get("affected")}
    for pg in range(doc.page_count):
        page=doc.load_page(pg)
        for widget in list(page.widgets() or []):
            if (widget.field_name or "") not in affected_fields:continue
            if str(inherited_key(doc,widget.xref,"FT")[1]) not in ("/Tx","/Ch"):continue
            dt,dv,_=inherited_key(doc,widget.xref,"DA");resource,size,color=parse_da(dv);ensure_acroform_font_resource(doc,resource or "Helv")
            generate_text_widget_appearance(doc,page,int(widget.xref));repaired.append("Regenerated appearance for %s on page %d."%(widget.field_name,pg+1))
        del page
    doc.xref_set_key(acro,"NeedAppearances","false")
    return repaired

class FieldRecord(object):
    def __init__(self, page_index, widget, doc):
        self.page_index=page_index; self.xref=int(widget.xref); self.name=widget.field_name or "(unnamed)"
        self.type_code=int(getattr(widget,"field_type",0) or 0); self.type=FIELD_TYPES.get(self.type_code,"Unknown"); self.type_name=getattr(widget,"field_type_string",None) or FIELD_TYPES.get(self.type_code,"Unknown")
        self.rect=Rect(widget.rect); self.value=effective_field_value(doc,self.xref,getattr(widget,"field_value",None))
        dt,dv,ds=inherited_key(doc,self.xref,"DA");raw_font,da_size,da_color=parse_da(dv);raw_font=raw_font or getattr(widget,"text_font","") or ""
        self.font=font_display(raw_font); self.font_style=font_style_from_resource(raw_font); self.font_resource=raw_font
        self.fontsize=float(da_size or getattr(widget,"text_fontsize",0) or 0)
        self.text_color=list(da_color or getattr(widget,"text_color",[]) or [])
        direct_fill=_effective_array(doc,self.xref,"MK/BG");direct_border=_effective_array(doc,self.xref,"MK/BC")
        self.fill_color=list(direct_fill or getattr(widget,"fill_color",[]) or []);self.border_color=list(direct_border or getattr(widget,"border_color",[]) or [])
        self.border_width=float(_effective_number(doc,self.xref,"BS/W",getattr(widget,"border_width",0) or 0));self.flags=int(getattr(widget,"field_flags",0) or 0)
        try:self.maxlen=int(inherited_key(doc,self.xref,"MaxLen")[1])
        except Exception:self.maxlen=0
        if self.maxlen<0:self.maxlen=0
        bs=inherited_key(doc,self.xref,"BS/S");bsv=str(bs[1]).strip("/") if bs[0] not in ("null","none") else "S"
        self.line_style={"S":"Solid","D":"Dashed","B":"Beveled","I":"Inset","U":"Underline"}.get(bsv,"Solid")
        typ,val,src=inherited_key(doc,self.xref,"Q")
        try: self.align=int(val)
        except Exception: self.align=0
        self.actions={}
        logical_owner=field_owner(doc,self.xref,"T")
        for label,key in ACTION_KEYS:
            source=logical_owner if label in ("Calculate","Validate","Format","Keystroke") else self.xref
            self.actions[label]=extract_js(doc,source,key)

def pdf_type_config(type_name):
    # /Btn variants and /Ch variants are distinguished with /Ff bits.
    return {"Button":("Btn",1<<16),"Checkbox":("Btn",0),"Radio button":("Btn",1<<15),
            "Combo box":("Ch",1<<17),"List box":("Ch",0),"Signature":("Sig",0),"Text":("Tx",0)}.get(type_name,(None,0))
def set_field_type(doc,owner,type_name,current_flags):
    ft,special=pdf_type_config(type_name)
    if not ft:
        raise NoOutputError(
            "Unknown field type %r. Choose one of: %s."
            % (type_name, ", ".join(FIELD_TYPE_VALUES)))
    oldft=key_value(doc,owner,"FT")[1].strip("/")
    flags=int(current_flags or 0)
    # Clear button subtype and choice combo/edit bits, then set requested subtype bit.
    flags &= ~((1<<15)|(1<<16)|(1<<17)|(1<<18))
    flags |= special
    doc.xref_set_key(owner,"FT","/"+ft);doc.xref_set_key(owner,"Ff",str(flags))
    # Remove keys that are invalid across major families, while keeping the field object and Kids.
    if ft!="Ch":
        for k in ("Opt","I","TI"):doc.xref_set_key(owner,k,"null")
    else:
        # A choice field with no /Opt is an empty, unusable dropdown.
        # Keep existing options; otherwise install explicit
        # placeholders the user can edit, instead of empty /Opt.
        typ,value=key_value(doc,owner,"Opt")
        if typ!="array" or not str(value).strip("[] "):
            doc.xref_set_key(owner,"Opt","[(Option 1) (Option 2)]")
    if ft not in ("Tx","Ch"):
        # MaxLen also applies to editable combo boxes, so it is kept for /Ch.
        for k in ("MaxLen","RV"):doc.xref_set_key(owner,k,"null")
    return flags
class AutoScrollbar(ttk.Scrollbar):
    def set(self,first,last):
        first=float(first);last=float(last)
        if first<=0.0 and last>=1.0:self.grid_remove()
        else:self.grid()
        ttk.Scrollbar.set(self,first,last)
    def pack(self,**kw):raise tk.TclError("AutoScrollbar uses grid")
    def place(self,**kw):raise tk.TclError("AutoScrollbar uses grid")
class ToolTip(object):
    """Small themed tooltip that follows the palette of the running app."""
    def __init__(self,widget,app,text,delay=550):
        self.widget=widget;self.app=app;self.text=text;self.delay=delay;self._after=None;self._tip=None
        widget.bind("<Enter>",self._enter,add="+");widget.bind("<Leave>",self._leave,add="+")
        widget.bind("<ButtonPress>",self._leave,add="+")
    def _cancel(self):
        if self._after:
            try:self.widget.after_cancel(self._after)
            except Exception:pass
            self._after=None
    def _enter(self,event=None):
        if not self.text:return
        self._cancel();self._after=self.widget.after(self.delay,self._show)
    def _leave(self,event=None):
        self._cancel()
        if self._tip is not None:
            try:self._tip.destroy()
            except Exception:pass
            self._tip=None
    def _show(self):
        if self._tip is not None or not self.text:return
        t=DARK if self.app.var_dark.get() else LIGHT
        x=self.widget.winfo_rootx()+max(0,self.widget.winfo_width()//2-40)
        y=self.widget.winfo_rooty()+self.widget.winfo_height()+6
        self._tip=tk.Toplevel(self.widget);self._tip.wm_overrideredirect(True)
        try:self._tip.attributes("-topmost",True)
        except Exception:pass
        tk.Label(self._tip,text=self.text,justify=tk.LEFT,bg=t["menu_bg"],fg=t["menu_fg"],
                 relief=tk.SOLID,borderwidth=1,highlightthickness=1,
                 highlightbackground=t["border"],padx=7,pady=3,
                 font=(self.app.ui_font(),9)).pack()
        self._tip.wm_geometry("+%d+%d"%(x,y))

class FloatingToolbar(tk.Frame):
    """Semi-transparent floating toolbar for alignment and distribution of selected widgets."""
    def __init__(self, canvas, on_action, get_theme, app=None):
        super().__init__(canvas, bg="#2b2b2b", bd=0, highlightthickness=1, highlightbackground="#555")
        self._canvas = canvas
        self._on_action = on_action
        self._get_theme = get_theme
        self._app = app
        self._drag_data = {"x": 0, "y": 0}
        self._visible = False
        self._build_ui()
        self.bind("<Button-1>", self._start_drag)
        self.bind("<B1-Motion>", self._do_drag)

    def _build_ui(self):
        t = self._get_theme()
        btn_style = {"bg": t.get("button", "#374151"), "fg": t.get("text", "#ffffff"),
                     "activebackground": t.get("button_hover", "#4b5563"),
                     "activeforeground": t.get("text", "#ffffff"),
                     "relief": "flat", "padx": 4, "pady": 2, "font": ("Segoe UI", 9),
                     "cursor": "hand2", "bd": 0}
        # Line 1215-1220: Change alignment symbols here
        #   Left:  \u22a3 (⊣ left tack) or \u22a2 (⊢ right tack)
        #   Center: \u27f7 (⟷ long left right arrow)
        #   Right: \u22a2 (⊢ right tack) or \u22a3 (⊣ left tack)
        #   Top:   \u22a4 (⊤ down tack) or \u22a5 (⊥ up tack)
        #   Center V: \u21d5 (⇕ up down double arrow)
        #   Bottom: \u22a5 (⊥ up tack) or \u22a4 (⊤ down tack)
        align_left_btns = [
            ("\u2b70", "align_left", "Align Left"),
            ("\u2b72", "align_right", "Align Right"),
        ]
        align_center_btns = [
            ("\u256a", "align_center_h", "Center Horizontal"),
            ("\u256b", "align_center_v", "Center Vertical"),
        ]
        align_top_bottom_btns = [
            ("\u2b71", "align_top", "Align Top"),
            ("\u2b73", "align_bottom", "Align Bottom"),
        ]
        sep = tk.Frame(self, bg="#555", width=1, pady=2)
        sep.pack(side=tk.LEFT, fill=tk.Y, padx=2)
        for label, action, tooltip in align_left_btns:
            btn = tk.Button(self, text=label, command=lambda a=action: self._on_action(a),
                            **btn_style)
            btn.pack(side=tk.LEFT, padx=1)
            ToolTip(btn, self._app, tooltip)
        sep_c = tk.Frame(self, bg="#555", width=1, pady=2)
        sep_c.pack(side=tk.LEFT, fill=tk.Y, padx=2)
        for label, action, tooltip in align_center_btns:
            btn = tk.Button(self, text=label, command=lambda a=action: self._on_action(a),
                            **btn_style)
            btn.pack(side=tk.LEFT, padx=1)
            ToolTip(btn, self._app, tooltip)
        sep_tb = tk.Frame(self, bg="#555", width=1, pady=2)
        sep_tb.pack(side=tk.LEFT, fill=tk.Y, padx=2)
        for label, action, tooltip in align_top_bottom_btns:
            btn = tk.Button(self, text=label, command=lambda a=action: self._on_action(a),
                            **btn_style)
            btn.pack(side=tk.LEFT, padx=1)
            ToolTip(btn, self._app, tooltip)
        sep2 = tk.Frame(self, bg="#555", width=1, pady=2)
        sep2.pack(side=tk.LEFT, fill=tk.Y, padx=2)
        for label, action, tooltip in [("\u2b7e", "dist_h", "Distribute Horizontal"),
                                        ("\u2b7f", "dist_v", "Distribute Vertical")]:
            btn = tk.Button(self, text=label, command=lambda a=action: self._on_action(a),
                            **btn_style)
            btn.pack(side=tk.LEFT, padx=1)
            ToolTip(btn, self._app, tooltip)

    def show_if_needed(self, num_selected):
        if num_selected >= 2:
            if not self._visible:
                self._visible = True
                self.place(x=10, y=10)
        else:
            if self._visible:
                self._visible = False
                self.place_forget()

    def _start_drag(self, event):
        self._drag_data["x"] = event.x
        self._drag_data["y"] = event.y

    def _do_drag(self, event):
        dx = event.x - self._drag_data["x"]
        dy = event.y - self._drag_data["y"]
        x = self.winfo_x() + dx
        y = self.winfo_y() + dy
        cw = self._canvas.winfo_width()
        ch = self._canvas.winfo_height()
        if x < 5: x = 0
        elif x > cw - self.winfo_width() - 5: x = max(0, cw - self.winfo_width())
        if y < 5: y = 0
        elif y > ch - self.winfo_height() - 5: y = max(0, ch - self.winfo_height())
        self.place(x=x, y=y)

class App(APP_BASE_CLASS):
    def __init__(self):
        APP_BASE_CLASS.__init__(self)
        self.title("%s %s"%(APP_NAME,APP_VERSION))
        sw=max(800,int(self.winfo_screenwidth()));sh=max(600,int(self.winfo_screenheight()))
        w=min(1460,sw-80);h=min(900,sh-110)
        self.geometry("%dx%d+%d+%d"%(w,h,max(0,(sw-w)//2),max(0,(sh-h)//2)));self.minsize(1090,700)
        self.settings=self.load_settings(); self.files=[]; self.docs={}; self.current_path=None; self.page_index=0; self.page_count=0; self.page_memory={}
        self.current_records=[]; self.selected_xref=None; self.selected_xrefs=set(); self._last_clicked_xref=None; self._marquee_start=None; self._marquee_rect=None; self._marquee_active=False; self._multi_select_recs=[]; self.pending={}; self.undo=[]; self.redo=[]; self.image=None; self.scale=1.0; self.offset=(0,0); self.drag=None; self.resize_handle=None; self.linked_cache={}; self.drag_threshold=3; self._multi_drag_originals=None; self.widget_clipboard=[]; self._paste_count=0
        self.var_dark=tk.BooleanVar(value=self.settings.get("dark",True)); self.var_out=tk.StringVar(value=self.settings.get("out",os.path.expanduser("~"))); self.var_suffix=tk.StringVar(value=self.settings.get("suffix","_fields_edited")); self.var_over=tk.BooleanVar(value=self.settings.get("overwrite",False)); self.var_inplace=tk.BooleanVar(value=self.settings.get("inplace",False)); self.var_validate_output=tk.BooleanVar(value=self.settings.get("validate_output",True)); self.var_block_invalid=tk.BooleanVar(value=self.settings.get("block_invalid",True)); self.var_step=tk.DoubleVar(value=float(self.settings.get("step",1.0))); self.var_zoom=tk.DoubleVar(value=float(self.settings.get("zoom",1.0)))
        self.var_page=tk.StringVar(value="1")
        self.var_status=tk.StringVar(value="Add one or more PDFs to begin.")
        self.loading_properties=False; self.auto_after=None; self.dirty_properties=set(); self.color_swatches={}
        self._preview_snapshots={}
        self._live_value_original={}  # path -> {owner_xref: (type, raw value) before live edits}
        self.created_widgets={}  # path -> creation specifications with live xref mappings
        self.widget_page_moves={}  # path -> ordered source/target/xref transfer records
        self.deleted_widgets={}  # path -> source widgets removed during output replay
        self.calculation_repair_paths=set()  # paths explicitly repaired through Tools
        self._input_fingerprints={}  # path -> (mtime_ns, size) at load, for changed-on-disk guard
        self.handle_centers={}
        self.system_fonts=enumerate_system_font_faces(self)
        adobe=[f for f in BASE14_FAMILIES if f in self.system_fonts]
        other=[f for f in self.system_fonts if f not in set(adobe)]
        self.font_values=adobe+other
        self.all_font_values=list(self.font_values)
        self.last_valid_font="Helvetica"
        self.style=ttk.Style(self); self.build(); self.theme(); self.bind_keys()
        self.protocol("WM_DELETE_WINDOW",self.close)
        if getattr(self,"_settings_load_error",None):self.var_status.set(self._settings_load_error)
    def load_settings(self):
        self._settings_load_error=None
        if not os.path.exists(SETTINGS_FILE):return {}
        try:
            with open(SETTINGS_FILE,"r",encoding="utf-8") as handle:
                data=json.load(handle)
            if not isinstance(data,dict):raise ValueError("settings are not a JSON object")
            return data
        except Exception as exc:
            self._settings_load_error=(
                "Settings could not be read (%s); defaults are in use "
                "and the file was left untouched."%exc)
            return {}
    def save_settings(self):
        d={"dark":self.var_dark.get(),"out":self.var_out.get(),"suffix":self.var_suffix.get(),"overwrite":self.var_over.get(),"inplace":self.var_inplace.get(),"validate_output":self.var_validate_output.get(),"block_invalid":self.var_block_invalid.get(),"step":self.var_step.get(),"zoom":self.var_zoom.get()}
        folder=os.path.dirname(os.path.abspath(SETTINGS_FILE));tmp=None
        try:
            fd,tmp=tempfile.mkstemp(prefix=".__form_field_settings_",suffix=".json",dir=folder)
            with os.fdopen(fd,"w",encoding="utf-8") as handle:json.dump(d,handle,indent=2)
            os.replace(tmp,SETTINGS_FILE)
            return True
        except Exception as exc:
            try:
                if tmp and os.path.exists(tmp):os.remove(tmp)
            except Exception:pass
            try:self.var_status.set("Settings could not be saved: %s"%exc)
            except Exception:pass
            return False
    def ui_font(self):
        try: return "Segoe UI" if "Segoe UI" in set(tkfont.families(self)) else "TkDefaultFont"
        except Exception: return "TkDefaultFont"
    def build(self):
        self.columnconfigure(0,weight=1); self.rowconfigure(1,weight=1)
        # ------------------------------------------------------------------
        # Reconstructed toolbar: grouped, labeled sections with separators.
        # ------------------------------------------------------------------
        top=ttk.Frame(self,padding=(8,6)); top.grid(row=0,column=0,sticky="ew")
        def group(label):
            g=ttk.Frame(top);g.pack(side=tk.LEFT,padx=(0,4))
            ttk.Label(g,text=label,style="Group.TLabel").pack(side=tk.TOP,anchor="w",pady=(0,2))
            row=ttk.Frame(g);row.pack(side=tk.TOP,fill=tk.X)
            return row
        files_row=group("Files")
        self._tool_button(files_row,"Add PDFs...",self.add_files,"Open one or more PDF forms (Ctrl+O).\nYou can also drag PDF files anywhere into this window.",style="Accent.TButton")
        self._tool_button(files_row,"Remove",self.remove_selected,"Remove the selected PDF from the list.")
        self._tool_button(files_row,"Clear",self.clear,"Close and forget every loaded PDF.")
        self._vsep(top)
        field_row=group("Field")
        self._tool_button(field_row,"New Field",self.add_new_field,"Create a new form field on the current page.")
        self._tool_button(field_row,"Duplicated...",self.duplicate_selected_widget,"Duplicate the selected widget as a new field\nor as a second widget of the same field.")
        self._tool_button(field_row,"Delete",self.delete_selected_widget,"Delete the selected widget (Del).")
        self._vsep(top)
        edit_row=group("Edit")
        self._tool_button(edit_row,"Undo",self.undo_change,"Undo the last change (Ctrl+Z).")
        self._tool_button(edit_row,"Redo",self.redo_change,"Redo an undone change (Ctrl+Y).")
        self._tool_button(edit_row,"Reset All",self.reset_all,"Discard all pending changes in every PDF.")
        self.build_menubar()
        self.main_panes=ttk.Panedwindow(self,orient=tk.HORIZONTAL); self.main_panes.grid(row=1,column=0,sticky="nsew")
        left=ttk.Frame(self.main_panes,padding=6); centre=ttk.Frame(self.main_panes,padding=4); right=ttk.Frame(self.main_panes,padding=6)
        self.left_pane=left;self.centre_pane=centre;self.right_pane=right
        self.pane_min_left=220;self.pane_min_centre=530;self.pane_min_right=320
        self.main_panes.add(left,weight=0);self.main_panes.add(centre,weight=4);self.main_panes.add(right,weight=1)
        self.main_panes.bind("<ButtonRelease-1>",self._enforce_pane_minimums,add="+")
        self.bind("<Configure>",self._schedule_pane_minimums,add="+")
        self._pane_limit_after=None
        self.after_idle(self._set_initial_pane_sizes)
        left.rowconfigure(1,weight=1); left.rowconfigure(3,weight=1); left.columnconfigure(0,weight=1)
        head=ttk.Frame(left);head.grid(row=0,column=0,sticky="ew")
        ttk.Label(head,text="Input PDFs",font=(self.ui_font(),11,"bold")).pack(side=tk.LEFT)
        ttk.Label(head,text="\u2193 drag && drop PDFs here",style="Muted.TLabel").pack(side=tk.RIGHT)
        self.file_list=tk.Listbox(left,width=28,height=12,exportselection=False); self.file_list.grid(row=1,column=0,sticky="nsew"); self.file_list.bind("<<ListboxSelect>>",self.choose_pdf)
        ttk.Label(left,text="Fields on current page",font=(self.ui_font(),11,"bold")).grid(row=2,column=0,sticky="w",pady=(8,2))
        self.field_list=tk.Listbox(left,width=28,height=14,exportselection=False); self.field_list.grid(row=3,column=0,sticky="nsew"); self.field_list.bind("<<ListboxSelect>>",self.choose_field_list)
        centre.rowconfigure(1,weight=1); centre.columnconfigure(0,weight=1)
        # Page navigation bar: First / Prev / page / total / Next / Last.
        nav=ttk.Frame(centre); nav.grid(row=0,column=0,sticky="ew")
        self.var_page_total=tk.StringVar(value="/ 0")
        self.nav_core=ttk.Frame(nav);self.nav_core.pack(side=tk.LEFT,fill=tk.X)
        b=ttk.Button(self.nav_core,text="\u2758\u25c0",width=3,command=self.first_page,takefocus=False);b.pack(side=tk.LEFT,padx=2);ToolTip(b,self,"First page (Ctrl+Home)")
        b=ttk.Button(self.nav_core,text="\u25c0",width=3,command=self.prev_page,takefocus=False);b.pack(side=tk.LEFT,padx=2);ToolTip(b,self,"Previous page (PgUp)")
        ttk.Label(self.nav_core,text="Page:").pack(side=tk.LEFT,padx=(8,2))
        pe=ttk.Entry(self.nav_core,textvariable=self.var_page,width=5,justify=tk.CENTER);pe.pack(side=tk.LEFT);pe.bind("<Return>",lambda e:self.goto_page())
        ttk.Label(self.nav_core,textvariable=self.var_page_total).pack(side=tk.LEFT,padx=(2,0))
        b=ttk.Button(self.nav_core,text="\u25b6",width=3,command=self.next_page,takefocus=False);b.pack(side=tk.LEFT,padx=2);ToolTip(b,self,"Next page (PgDn)")
        b=ttk.Button(self.nav_core,text="\u25b6\u2758",width=3,command=self.last_page,takefocus=False);b.pack(side=tk.LEFT,padx=2);ToolTip(b,self,"Last page (Ctrl+End)")
        b=ttk.Button(self.nav_core,text="Go",command=self.goto_page,takefocus=False);b.pack(side=tk.LEFT,padx=(4,2))
        self.nav_zoom=ttk.Frame(nav);self.nav_zoom.pack(side=tk.LEFT)
        ttk.Label(self.nav_zoom,text="Zoom:").pack(side=tk.LEFT,padx=(10,2))
        self.zoom_spin=ttk.Spinbox(self.nav_zoom,from_=ZOOM_MIN,to=ZOOM_MAX,increment=.1,textvariable=self.var_zoom,width=6,command=self.render)
        self.zoom_spin.pack(side=tk.LEFT);self.zoom_spin.bind("<Return>",lambda e:self.render());ToolTip(self.zoom_spin,self,"Zoom (0.25 - 3.0). Ctrl+wheel over the page also zooms.")
        self.nav_step=ttk.Frame(nav);self.nav_step.pack(side=tk.LEFT)
        ttk.Label(self.nav_step,text="Move step (pt):").pack(side=tk.LEFT,padx=(10,2))
        self.step_spin=ttk.Spinbox(self.nav_step,from_=0.1,to=50,increment=.1,textvariable=self.var_step,width=7)
        self.step_spin.pack(side=tk.LEFT);ToolTip(self.step_spin,self,"Arrow keys and Move buttons shift the selected widget by this many points.\nHold Shift to move 10x.")
        self.nav_more=ttk.Menubutton(nav,text="Tools",width=6,style="Tools.TMenubutton");self.nav_more.pack(side=tk.RIGHT,padx=2)
        self.nav_tools_menu=tk.Menu(self.nav_more,tearoff=False)
        self.nav_settings_menu=tk.Menu(self.nav_tools_menu,tearoff=False,postcommand=self._refresh_settings_menu)
        self.nav_move_menu=tk.Menu(self.nav_tools_menu,tearoff=False)
        self.nav_move_menu.add_command(label="Move up",command=lambda:self.move_selected_widget(0,-1,"Tools menu"))
        self.nav_move_menu.add_command(label="Move down",command=lambda:self.move_selected_widget(0,1,"Tools menu"))
        self.nav_move_menu.add_command(label="Move left",command=lambda:self.move_selected_widget(-1,0,"Tools menu"))
        self.nav_move_menu.add_command(label="Move right",command=lambda:self.move_selected_widget(1,0,"Tools menu"))
        self.nav_move_menu.add_separator()
        self.nav_move_menu.add_command(label="Move Field / Widget...",command=self.move_field_widget_dialog)
        self.nav_move_menu.add_command(label="Move to Page...",command=self.move_selected_widget_to_page_dialog)
        self._rebuild_tools_menu()
        self.nav_more.configure(menu=self.nav_tools_menu)
        nav.bind("<Configure>",self._responsive_nav)
        cwrap=ttk.Frame(centre); cwrap.grid(row=1,column=0,sticky="nsew"); cwrap.rowconfigure(0,weight=1); cwrap.columnconfigure(0,weight=1)
        self.canvas=tk.Canvas(cwrap,highlightthickness=1); self.canvas.grid(row=0,column=0,sticky="nsew"); self.canvas_xscroll=AutoScrollbar(cwrap,orient="horizontal",command=self.canvas.xview,style="App.Horizontal.TScrollbar"); self.canvas_yscroll=AutoScrollbar(cwrap,orient="vertical",command=self.canvas.yview,style="App.Vertical.TScrollbar"); self.canvas_xscroll.grid(row=1,column=0,sticky="ew"); self.canvas_yscroll.grid(row=0,column=1,sticky="ns"); self.canvas.configure(xscrollcommand=self.canvas_xscroll.set,yscrollcommand=self.canvas_yscroll.set)
        self.canvas.bind("<Button-1>",self.canvas_down); self.canvas.bind("<B1-Motion>",self.canvas_drag); self.canvas.bind("<ButtonRelease-1>",self.canvas_up)
        self.floating_toolbar=FloatingToolbar(self.canvas,self._toolbar_action,self._current_theme,app=self)
        self.widget_context_menu=tk.Menu(self.canvas,tearoff=False)
        cm=self.widget_context_menu
        cm.add_command(label="Duplicate...",command=self.duplicate_selected_widget)
        cm.add_command(label="Move Field / Widget...",command=self.move_field_widget_dialog)
        cm.add_command(label="Move to Page...",command=self.move_selected_widget_to_page_dialog)
        cm.add_separator()
        cm.add_command(label="Reset this widget",command=self.reset_widget)
        cm.add_separator()
        cm.add_command(label="Delete Field/Widget",command=self.delete_selected_widget)
        self.canvas.bind("<Button-3>",self.show_widget_context_menu)
        right.rowconfigure(0,weight=1); right.columnconfigure(0,weight=1)
        self.notebook=ttk.Notebook(right); self.notebook.grid(row=0,column=0,sticky="nsew")
        self.build_properties(); self.build_options(); self.build_actions()
        out=ttk.LabelFrame(right,text="Output",padding=6); out.grid(row=1,column=0,sticky="ew",pady=(6,0)); out.columnconfigure(1,weight=1)
        ttk.Label(out,text="Folder:").grid(row=0,column=0,sticky="w"); ttk.Entry(out,textvariable=self.var_out,width=22).grid(row=0,column=1,sticky="ew"); ttk.Button(out,text="...",width=3,command=self.browse_out).grid(row=0,column=2)
        ttk.Label(out,text="Suffix:").grid(row=1,column=0,sticky="w"); ttk.Entry(out,textvariable=self.var_suffix,width=15).grid(row=1,column=1,sticky="w"); ttk.Checkbutton(out,text="Overwrite",variable=self.var_over).grid(row=1,column=2)
        ttk.Checkbutton(out,text="Inplace - replace original PDF",variable=self.var_inplace,command=self._update_output_mode).grid(row=2,column=0,columnspan=3,sticky="w",pady=(4,0))
        ttk.Checkbutton(out,text="Validate and repair generated PDF",variable=self.var_validate_output).grid(row=3,column=0,columnspan=3,sticky="w",pady=(3,0))
        ttk.Checkbutton(out,text="Do not finalize output if validation fails",variable=self.var_block_invalid).grid(row=4,column=0,columnspan=3,sticky="w")
        ttk.Button(out,text="Output selected",command=self.output_selected).grid(row=5,column=0,columnspan=2,sticky="ew",pady=4); ttk.Button(out,text="Output all",style="Accent.TButton",command=self.output_all).grid(row=5,column=2,sticky="ew",pady=4)
        self.output_folder_entry=out.grid_slaves(row=0,column=1)[0]
        self.output_folder_button=out.grid_slaves(row=0,column=2)[0]
        self.output_suffix_entry=out.grid_slaves(row=1,column=1)[0]
        self._update_output_mode()
        self.build_statusbar()
        # Activate drag-and-drop only once the OS window exists; hooking the
        # HWND before mapping resolves the wrong (inner) window handle.
        self.bind("<Map>",self._ensure_drag_drop,add="+")
        self.after(400,self._ensure_drag_drop)
    def _vsep(self,parent):
        s=ttk.Separator(parent,orient="vertical");s.pack(side=tk.LEFT,fill=tk.Y,padx=8,pady=2);return s
    def _tool_button(self,parent,text,command,tip=None,style=None):
        b=ttk.Button(parent,text=text,command=command,takefocus=False)
        if style:
            try:b.configure(style=style)
            except Exception:pass
        b.pack(side=tk.LEFT,padx=3)
        if tip:ToolTip(b,self,tip)
        return b
    def build_menubar(self):
        """Themed top-level menu bar mirroring the toolbar and Tools actions."""
        menubar=tk.Menu(self)
        self._themeable_menus=[]
        def submenu(parent,label,**kw):
            m=tk.Menu(parent,tearoff=False,**kw);parent.add_cascade(label=label,menu=m);self._themeable_menus.append(m);return m
        m_file=submenu(menubar,"File")
        m_file.add_command(label="Add PDFs...\tCtrl+O",command=self.add_files)
        m_file.add_command(label="Remove Selected",command=self.remove_selected)
        m_file.add_command(label="Clear All",command=self.clear)
        m_file.add_separator()
        m_file.add_command(label="Output Selected PDF\tCtrl+S",command=self.output_selected)
        m_file.add_command(label="Output All PDFs\tCtrl+Shift+S",command=self.output_all)
        m_file.add_separator()
        m_file.add_command(label="Open Output Folder",command=self.open_output_folder)
        m_file.add_separator()
        m_file.add_command(label="Exit",command=self.close)
        m_edit=submenu(menubar,"Edit")
        m_edit.add_command(label="Undo\tCtrl+Z",command=self.undo_change)
        m_edit.add_command(label="Redo\tCtrl+Y",command=self.redo_change)
        m_edit.add_separator()
        m_edit.add_command(label="Copy Widget\tCtrl+C",command=self.copy_selected_widgets)
        m_edit.add_command(label="Cut Widget\tCtrl+X",command=self.cut_selected_widgets)
        m_edit.add_command(label="Paste Widget\tCtrl+V",command=self.paste_widgets_from_clipboard)
        m_edit.add_separator()
        m_edit.add_command(label="Reset Selected Widget",command=self.reset_widget)
        m_edit.add_command(label="Reset Selected Field",command=self.reset_field)
        m_edit.add_command(label="Reset All Changes",command=self.reset_all)
        m_page=submenu(menubar,"Page")
        m_page.add_command(label="First Page\tCtrl+Home",command=self.first_page)
        m_page.add_command(label="Previous Page\tPgUp",command=self.prev_page)
        m_page.add_command(label="Next Page\tPgDn",command=self.next_page)
        m_page.add_command(label="Last Page\tCtrl+End",command=self.last_page)
        m_view=submenu(menubar,"View")
        m_view.add_command(label="Zoom In\tCtrl++",command=lambda:self.change_zoom(0.1))
        m_view.add_command(label="Zoom Out\tCtrl+-",command=lambda:self.change_zoom(-0.1))
        m_view.add_command(label="Reset Zoom\tCtrl+0",command=lambda:(self.var_zoom.set(1.0),self.render()))
        m_view.add_separator()
        m_view.add_checkbutton(label="Dark mode",variable=self.var_dark,command=self.theme)
        m_tools=submenu(menubar,"Tools")
        m_move=tk.Menu(m_tools,tearoff=False);self._themeable_menus.append(m_move)
        m_move.add_command(label="Move up",command=lambda:self.move_selected_widget(0,-1,"Tools menu"))
        m_move.add_command(label="Move down",command=lambda:self.move_selected_widget(0,1,"Tools menu"))
        m_move.add_command(label="Move left",command=lambda:self.move_selected_widget(-1,0,"Tools menu"))
        m_move.add_command(label="Move right",command=lambda:self.move_selected_widget(1,0,"Tools menu"))
        m_move.add_separator()
        m_move.add_command(label="Move Field / Widget...",command=self.move_field_widget_dialog)
        m_move.add_command(label="Move to Page...",command=self.move_selected_widget_to_page_dialog)
        m_tools.add_cascade(label="Move",menu=m_move)
        m_tools.add_separator()
        m_tools.add_command(label="JavaScript Helper...",command=self.open_javascript_helper)
        m_tools.add_separator()
        m_tools.add_command(label="Test movement controller",command=self.validate_movement_controller)
        m_tools.add_separator()
        m_tools.add_command(label="Check and Repair Calculations...",command=self.check_repair_calculations_dialog)
        m_tools.add_command(label="Validate Current PDF...",command=self.validate_current_pdf_dialog)
        m_help=submenu(menubar,"Help")
        m_help.add_command(label="About...",command=self.show_about)
        try:self.configure(menu=menubar)
        except Exception:pass
        self.menubar=menubar
    def show_about(self):
        dnd="available" if DRAG_DROP_AVAILABLE else "not installed (pip install tkinterdnd2)"
        self._themed_message("About","%s\n%s\n\nPDF engine: pypdf + PDFium rendering + reportlab metrics\nDrag-and-drop: %s\n\nShortcuts:\n  Arrows move the selected widget (Shift = x10)\n  Ctrl+wheel zooms the page, PgUp/PgDn change pages\n  Del deletes the selected widget"%(APP_NAME,APP_VERSION,dnd),"info")
    def build_statusbar(self):
        bar=ttk.Frame(self,padding=(10,4));bar.grid(row=2,column=0,sticky="ew")
        bar.columnconfigure(0,weight=1)
        ttk.Label(bar,textvariable=self.var_status,style="Muted.TLabel").grid(row=0,column=0,sticky="w")
        ttk.Checkbutton(bar,text="Dark mode",variable=self.var_dark,command=self.theme).grid(row=0,column=1,padx=(12,4))
        ttk.Label(bar,text=APP_VERSION,style="Muted.TLabel").grid(row=0,column=2)
    def _ensure_drag_drop(self,event=None):
        """One-shot deferred activation of the drag-and-drop engine."""
        if getattr(self,"_drop_engine",None):return
        try:self.unbind("<Map>")
        except Exception:pass
        self._setup_drag_drop()
    def _setup_drag_drop(self):
        """Enable dropping PDF files onto the window.

        Engine 1 (Windows, primary): native WM_DROPFILES hook via shell32.
        Dependency-free and independent of any Tcl extension.
        Engine 2 (fallback): tkdnd through tkinterdnd2 using dnd_bind.
        The active engine is reported in the status bar.
        """
        if getattr(self,"_drop_engine",None):return
        self._drop_engine=None;self._last_drop_sig=None;self._last_drop_time=0.0
        if self._setup_native_drop():
            self._drop_engine="native"
            if not DRAG_DROP_AVAILABLE:
                self.var_status.set("Drag-and-drop active (native engine). Drop PDFs anywhere in this window.")
            else:
                self.var_status.set("Drag-and-drop active (native engine). Drop PDFs anywhere in this window.")
            return
        if self._setup_tkdnd_drop():
            self._drop_engine="tkdnd"
            self.var_status.set("Drag-and-drop active (tkdnd engine). Drop PDFs anywhere in this window.")
            return
        self.var_status.set("Drag-and-drop unavailable here; use 'Add PDFs...' or Ctrl+V to paste file paths.")
    def _native_hwnd(self):
        """Stable drop-target handle: Tk's own client window (pattern: windnd).

        This inner window is created once, exists before mapping, and is an
        ancestor of every widget, so drops anywhere in the client area reach
        it. The OS wrapper window's identity can differ before mapping, which
        made earlier GetParent()/GA_ROOT resolution unreliable.
        """
        return int(self.winfo_id())
    def _setup_native_drop(self):
        """Hook WM_DROPFILES on the top-level window (pattern: windnd / pywin32).

        All Win32 functions get explicit argtypes/restypes: without them ctypes
        truncates 64-bit handles and the subclassed WndProc crashes. The hook
        only collects paths and schedules delivery on the Tk thread; touching
        Tk directly inside the message callback can hang the interpreter.
        """
        if os.name!="nt":return False
        try:
            import ctypes
            from ctypes import wintypes
            user=ctypes.windll.user32;shell=ctypes.windll.shell32
            is64=ctypes.sizeof(ctypes.c_void_p)==8
            LONG_PTR=ctypes.c_ssize_t
            WPARAM=ctypes.c_size_t
            LPARAM=ctypes.c_ssize_t
            HWND=wintypes.HWND;UINT=wintypes.UINT;BOOL=wintypes.BOOL;HANDLE=wintypes.HANDLE
            GetWL=user.GetWindowLongPtrW if is64 else user.GetWindowLongW
            SetWL=user.SetWindowLongPtrW if is64 else user.GetWindowLongW
            GetWL.argtypes=[HWND,ctypes.c_int];GetWL.restype=LONG_PTR
            SetWL.argtypes=[HWND,ctypes.c_int,ctypes.c_void_p];SetWL.restype=LONG_PTR
            user.CallWindowProcW.argtypes=[LONG_PTR,HWND,UINT,WPARAM,LPARAM]
            user.CallWindowProcW.restype=LONG_PTR
            user.GetParent.argtypes=[HWND];user.GetParent.restype=HWND
            user.GetAncestor.argtypes=[HWND,UINT];user.GetAncestor.restype=HWND
            shell.DragAcceptFiles.argtypes=[HWND,BOOL]
            shell.DragQueryFileW.argtypes=[HANDLE,UINT,wintypes.LPWSTR,UINT]
            shell.DragQueryFileW.restype=UINT
            shell.DragFinish.argtypes=[HANDLE]
            proto=ctypes.WINFUNCTYPE(LONG_PTR,HWND,UINT,WPARAM,LPARAM)
            WM_DROPFILES=0x0233
            GWL_WNDPROC=-4
            self._drop_queue=[]
            self._msg_log=[]          # bounded diagnostic trail of recent messages
            def query_paths(hdrop):
                count=int(shell.DragQueryFileW(hdrop,0xFFFFFFFF,None,0))
                buf=ctypes.create_unicode_buffer(1024)
                out=[]
                for i in range(count):
                    n=int(shell.DragQueryFileW(hdrop,i,buf,ctypes.sizeof(buf)))
                    if n:out.append(buf.value)
                shell.DragFinish(hdrop)
                return out
            def wnd_proc(hwnd,msg,wp,lp):
                # NEVER touch Tk inside this callback: it runs while Tcl's
                # event loop is dispatching, and re-entering the interpreter
                # from here corrupts/crashes it. Collect and return fast.
                log=self._msg_log
                if len(log)>=128:del log[:64]
                log.append((int(msg),int(wp) if wp else 0))
                try:
                    if msg==WM_DROPFILES and wp:
                        try:self._drop_queue.extend(query_paths(wp))
                        except Exception:pass
                    return int(user.CallWindowProcW(self._native_oldproc,hwnd,msg,wp,lp))
                except Exception:
                    return 0
            hwnd=self._native_hwnd()
            if not hwnd:return False
            shell.DragAcceptFiles(hwnd,True)
            self._native_oldproc=GetWL(hwnd,GWL_WNDPROC)
            self._native_wndproc_ref=proto(wnd_proc)   # keep alive for the app lifetime
            _DND_CALLBACK_REFS.append((self._native_wndproc_ref,self._native_oldproc))
            SetWL(hwnd,GWL_WNDPROC,ctypes.cast(self._native_wndproc_ref,ctypes.c_void_p))

            def _restore_wndproc(_event=None):
                try:
                    if self._native_oldproc:
                        SetWL(hwnd,GWL_WNDPROC,self._native_oldproc)
                except Exception:
                    pass
            try:self.bind('<Destroy>',_restore_wndproc,add='+')
            except Exception:pass
            self._drain_native_drops()                  # start the poller loop
            return True
        except Exception as exc:
            try:self.var_status.set("Native drag-drop init failed: %s"%exc)
            except Exception:pass
            return False
    def _drain_native_drops(self):
        """Deliver queued native drops on the Tk thread; reschedules itself."""
        if not bool(self.winfo_exists()):
            return
        batch=self._drop_queue
        if batch:
            self._drop_queue=[]
            pdfs=[];skipped=0
            for p in batch:
                p=str(p).strip().strip('"')
                q=os.path.expanduser(p)
                if os.path.isdir(q):
                    pdfs.extend(os.path.join(q,n) for n in sorted(os.listdir(q)) if n.lower().endswith(".pdf"))
                elif q.lower().endswith(".pdf"):pdfs.append(q)
                else:skipped+=1
            self._load_dropped_paths(pdfs,skipped)
        try:self.after(80,self._drain_native_drops)
        except Exception:pass
    def _setup_tkdnd_drop(self):
        """tkdnd fallback engine; bindings must use dnd_bind so %D data works."""
        if not DRAG_DROP_AVAILABLE:return False
        try:present=str(self.tk.call("package","present","tkdnd")).strip()
        except Exception:present=""
        if not present:return False
        failures=[]
        def highlight(widget,on):
            t=DARK if self.var_dark.get() else LIGHT
            try:widget.configure(highlightthickness=2,highlightbackground=t["accent"] if on else t["border"])
            except Exception:pass
        def register(widget,name):
            try:
                widget.drop_target_register(DND_FILES)
                widget.dnd_bind("<<Drop>>",self._on_drop_files,add="+")
                widget.dnd_bind("<<DropEnter>>",lambda e,w=widget:highlight(w,True),add="+")
                widget.dnd_bind("<<DropLeave>>",lambda e,w=widget:highlight(w,False),add="+")
                return True
            except Exception as exc:
                failures.append("%s: %s"%(name,exc));return False
        registered=[name for widget,name in ((self.file_list,"input list"),(self.canvas,"page view"),(self,"window")) if register(widget,name)]
        return bool(registered)
    def _load_dropped_paths(self,pdfs,skipped=0):
        """Shared drop intake: dedupe, load, report. Returns added path list."""
        now=time.time();sig=tuple(sorted(pdfs))
        if sig==getattr(self,"_last_drop_sig",None) and now-getattr(self,"_last_drop_time",0)<0.25:
            return []
        self._last_drop_sig=sig;self._last_drop_time=now
        t=DARK if self.var_dark.get() else LIGHT
        for widget in (self.file_list,self.canvas):
            try:widget.configure(highlightbackground=t["border"])
            except Exception:pass
        suffix="" if not skipped else " (%d non-PDF item%s skipped)"%(skipped,"" if skipped==1 else "s")
        if not pdfs:
            self.var_status.set("Drop ignored: no PDF files."+suffix);return []
        added=self.add_pdf_paths(pdfs)
        if added:
            names=[os.path.basename(p) for p in added]
            label=names[0] if len(names)==1 else "%s ... %s"%(names[0],names[-1])
            self.var_status.set("Loaded %d dropped PDF%s: %s%s"%(len(added),"" if len(added)==1 else "s",label,suffix))
        return added
    def _on_drop_files(self,event):
        """tkdnd engine entry point: parse event.data and load."""
        raw=getattr(event,"data","") or ""
        try:items=list(self.tk.splitlist(raw))
        except Exception:items=[raw]
        pdfs=[];skipped=0
        for item in items:
            p=str(item).strip().strip("{}").strip().strip('"')
            if not p:continue
            p=os.path.expanduser(p)
            if os.path.isdir(p):
                pdfs.extend(os.path.join(p,n) for n in sorted(os.listdir(p)) if n.lower().endswith(".pdf"))
            elif p.lower().endswith(".pdf"):pdfs.append(p)
            else:skipped+=1
        self._load_dropped_paths(pdfs,skipped)
    def _paste_file_paths(self,event=None):
        """Ctrl+V loads copied PDF paths (Explorer 'Copy' or 'Copy as path')."""
        w=self.focus_get()
        try:cls=str(w.winfo_class()) if w is not None else ""
        except Exception:cls=""
        if cls in ("Entry","TEntry","Spinbox","TSpinbox","Text","Combobox","TCombobox","Listbox","TListbox"):
            return None
        try:data=self.clipboard_get()
        except Exception:return None
        import re
        paths=[]
        for quoted,bare in re.findall(r'"([^"]+)"|([^\r\n]+)',data):
            p=(quoted or bare).strip().strip('"')
            if not p or not p.lower().endswith(".pdf"):continue
            p=os.path.expanduser(p)
            if os.path.isfile(p):paths.append(p)
        if paths:self.add_pdf_paths(paths);return "break"
        return None
    def _set_initial_pane_sizes(self):
        """Give each movable pane enough room for titles and primary controls."""
        try:
            self.update_idletasks()
            total=max(self.pane_min_left+self.pane_min_centre+self.pane_min_right,self.main_panes.winfo_width())
            first=max(self.pane_min_left,min(270,total-self.pane_min_centre-self.pane_min_right))
            second=max(first+self.pane_min_centre,total-max(self.pane_min_right,350))
            self.main_panes.sashpos(0,first)
            self.main_panes.sashpos(1,second)
            self._enforce_pane_minimums()
        except Exception:pass
    def _schedule_pane_minimums(self,event=None):
        """Debounce window-resize events before constraining the movable bars."""
        if getattr(event,"widget",self) is not self:return
        if self._pane_limit_after:
            try:self.after_cancel(self._pane_limit_after)
            except Exception:pass
        self._pane_limit_after=self.after(30,self._enforce_pane_minimums)
    def _enforce_pane_minimums(self,event=None):
        """Keep all three panes usable and prevent collapse to zero."""
        self._pane_limit_after=None
        try:
            total=int(self.main_panes.winfo_width())
            required=self.pane_min_left+self.pane_min_centre+self.pane_min_right
            if total<required:return
            first=int(self.main_panes.sashpos(0));second=int(self.main_panes.sashpos(1))
            first=max(self.pane_min_left,min(first,total-self.pane_min_centre-self.pane_min_right))
            second=max(first+self.pane_min_centre,min(second,total-self.pane_min_right))
            if second-first<self.pane_min_centre:second=first+self.pane_min_centre
            if total-second<self.pane_min_right:second=total-self.pane_min_right
            if second-first<self.pane_min_centre:
                first=max(self.pane_min_left,second-self.pane_min_centre)
            self.main_panes.sashpos(0,first);self.main_panes.sashpos(1,second)
        except Exception:pass
    def _responsive_nav(self,event=None):
        """Return Step then Zoom to the middle bar; movement stays in Tools."""
        try:width=int(event.width if event is not None else self.centre_pane.winfo_width())
        except Exception:width=900
        # Repack in a fixed order so Zoom always precedes Step after restores.
        for frame,show in ((self.nav_zoom,width>=950),(self.nav_step,width>=750)):
            try:frame.pack_forget()
            except Exception:pass
            if show:frame.pack(side=tk.LEFT)
        if not self.nav_more.winfo_manager():self.nav_more.pack(side=tk.RIGHT,padx=2)
        self._rebuild_tools_menu()
    def _rebuild_tools_menu(self):
        """Show Settings controls only when their inline frames are hidden."""
        self.nav_settings_menu.delete(0,tk.END)
        zoom_hidden=not bool(self.nav_zoom.winfo_manager())
        step_hidden=not bool(self.nav_step.winfo_manager())
        if zoom_hidden:
            self.nav_settings_menu.add_command(label="Zoom in",command=lambda:self.change_zoom(0.1))
            self.nav_settings_menu.add_command(label="Zoom out",command=lambda:self.change_zoom(-0.1))
        if zoom_hidden and step_hidden:self.nav_settings_menu.add_separator()
        if step_hidden:
            self.nav_settings_menu.add_command(label="Edit move step...",command=self.edit_step_dialog)
            self.nav_settings_menu.add_command(label="Step +0.1",command=self._inc_step)
            self.nav_settings_menu.add_command(label="Step -0.1",command=self._dec_step)
        self.nav_tools_menu.delete(0,tk.END)
        if zoom_hidden or step_hidden:self.nav_tools_menu.add_cascade(label="Settings",menu=self.nav_settings_menu)
        self.nav_tools_menu.add_cascade(label="Move",menu=self.nav_move_menu)
        self.nav_tools_menu.add_separator()
        self.nav_tools_menu.add_command(label="Test movement controller",command=self.validate_movement_controller)
        self.nav_tools_menu.add_separator()
        self.nav_tools_menu.add_command(label="JavaScript Helper...",command=self.open_javascript_helper)
        self.nav_tools_menu.add_command(label="Check and Repair Calculations...",command=self.check_repair_calculations_dialog)
        self.nav_tools_menu.add_command(label="Validate Current PDF...",command=self.validate_current_pdf_dialog)
    def _refresh_settings_menu(self):
        self._rebuild_tools_menu()
    def edit_step_dialog(self):
        value=self._themed_float_dialog("Move Step","Enter step in points:",self.var_step.get(),0.1,50.0)
        if value is not None:
            self.var_step.set(round(value,2));self._refresh_settings_menu()
    def _inc_step(self):
        v=float(self.var_step.get());self.var_step.set(min(50.0,round(v+0.1,2)))
    def _dec_step(self):
        v=float(self.var_step.get());self.var_step.set(max(0.1,round(v-0.1,2)))
    def change_zoom(self,delta):
        try:value=float(self.var_zoom.get() or 1.0)+float(delta)
        except Exception:value=1.0
        self.var_zoom.set(max(ZOOM_MIN,min(ZOOM_MAX,round(value,2))));self.render()
    def _scrollable_tab(self,title):
        host=ttk.Frame(self.notebook);self.notebook.add(host,text=title);host.rowconfigure(0,weight=1);host.columnconfigure(0,weight=1)
        cv=tk.Canvas(host,highlightthickness=0,width=310);scroll=AutoScrollbar(host,orient="vertical",command=cv.yview,style="App.Vertical.TScrollbar")
        cv.configure(yscrollcommand=scroll.set);cv.grid(row=0,column=0,sticky="nsew");scroll.grid(row=0,column=1,sticky="ns")
        frame=ttk.Frame(cv,padding=8);win=cv.create_window((0,0),window=frame,anchor="nw")
        frame.bind("<Configure>",lambda e,c=cv:c.configure(scrollregion=c.bbox("all")))
        cv.bind("<Configure>",lambda e,c=cv,w=win:c.itemconfigure(w,width=e.width))
        return host,cv,frame
    def build_properties(self):
        self.prop_vars={};self.prop_widgets={};self.color_swatches={};self.scope_vars={};self.scope_widgets={}
        self.scope_values=("This widget","All widgets in this field","All compatible widgets in this PDF")
        self.field_host,self.field_canvas,ff=self._scrollable_tab("Field")
        field_rows=[("Name","name"),("Type","type"),("Value","value"),("Field flags","flags")]
        for row,(label,key) in enumerate(field_rows):
            ttk.Label(ff,text=label+":").grid(row=row,column=0,sticky="w",pady=3);v=tk.StringVar();self.prop_vars[key]=v
            if key=="type":w=ttk.Combobox(ff,textvariable=v,values=FIELD_TYPE_VALUES,state="readonly",width=23)
            else:w=ttk.Entry(ff,textvariable=v,width=26)
            w.grid(row=row,column=1,sticky="ew",pady=3);self.prop_widgets[key]=w
            v.trace_add("write",lambda *a,k=key:self.schedule_property_update(k))
        self.field_summary=tk.StringVar(value="Select a widget to inspect its logical field.")
        ttk.Label(ff,textvariable=self.field_summary,wraplength=285,style="Muted.TLabel").grid(row=len(field_rows),column=0,columnspan=2,sticky="w",pady=(10,4))
        ttk.Button(ff,text="Reset selected field",command=self.reset_field).grid(row=len(field_rows)+1,column=0,columnspan=2,sticky="ew",pady=3)

        self.widget_host,self.widget_canvas,wf=self._scrollable_tab("Widget")
        self.prop_canvas=self.widget_canvas
        self.widget_summary=tk.StringVar(value="Select a widget.")
        ttk.Label(wf,textvariable=self.widget_summary,wraplength=285,style="Muted.TLabel").grid(row=0,column=0,columnspan=3,sticky="w",pady=(0,5))
        nav=ttk.Frame(wf);nav.grid(row=1,column=0,columnspan=3,sticky="ew",pady=(0,7))
        ttk.Button(nav,text="Previous widget",command=lambda:self.select_sibling_widget(-1)).pack(side=tk.LEFT,fill=tk.X,expand=True,padx=2)
        ttk.Button(nav,text="Next widget",command=lambda:self.select_sibling_widget(1)).pack(side=tk.LEFT,fill=tk.X,expand=True,padx=2)
        ttk.Button(wf,text="Move to Page...",command=self.move_selected_widget_to_page_dialog).grid(row=2,column=0,columnspan=3,sticky="ew",pady=(0,5))
        widget_rows=[("X","x"),("Y","y"),("Width","w"),("Height","h"),("Font","font"),("Font size","fontsize"),("Alignment","align"),("Text color","text_color"),("Fill color","fill_color"),("Border color","border_color"),("Line thickness","border_width"),("Line style","line_style")]
        for i,(label,key) in enumerate(widget_rows,start=3):
            ttk.Label(wf,text=label+":").grid(row=i,column=0,sticky="w",pady=2);v=tk.StringVar();self.prop_vars[key]=v
            if key=="font":w=ttk.Combobox(wf,textvariable=v,values=self.font_values,state="normal",width=17)
            elif key=="line_style":w=ttk.Combobox(wf,textvariable=v,values=LINE_STYLES,state="readonly",width=17)
            elif key=="align":w=ttk.Combobox(wf,textvariable=v,values=ALIGNMENTS,state="readonly",width=17)
            elif key=="fontsize":w=ttk.Spinbox(wf,textvariable=v,from_=0,to=500,increment=.5,width=18)
            elif key=="border_width":w=ttk.Spinbox(wf,textvariable=v,from_=0,to=100,increment=.5,width=18)
            elif key in ("text_color","fill_color","border_color"):
                host=ttk.Frame(wf);host.grid(row=i,column=1,sticky="ew",pady=2);host.columnconfigure(0,weight=1)
                w=ttk.Entry(host,textvariable=v,width=12);w.grid(row=0,column=0,sticky="ew")
                sw=tk.Button(host,text="",width=3,relief=tk.SUNKEN,command=lambda k=key:self.pick_color(k));sw.grid(row=0,column=1,padx=(3,0));self.color_swatches[key]=sw
                w.bind("<FocusOut>",lambda e,k=key:self.normalize_color_entry(k));w.bind("<Return>",lambda e,k=key:self.normalize_color_entry(k))
            else:w=ttk.Entry(wf,textvariable=v,width=20)
            if key not in ("text_color","fill_color","border_color"):w.grid(row=i,column=1,sticky="ew",pady=2)
            self.prop_widgets[key]=w
            scope=tk.StringVar(value="This widget");self.scope_vars[key]=scope
            state="disabled" if key in ("x","y") else "readonly"
            sc=ttk.Combobox(wf,textvariable=scope,values=self.scope_values,state=state,width=17);sc.grid(row=i,column=2,sticky="ew",padx=(4,0));self.scope_widgets[key]=sc
            if key=="font":
                w.bind("<<ComboboxSelected>>",self.on_font_selected);w.bind("<KeyRelease>",self.on_font_search);w.bind("<FocusIn>",self.on_font_focus)
            if key=="fontsize":
                w.bind("<MouseWheel>",self.on_fontsize_wheel);w.bind("<Button-4>",lambda e:self.change_fontsize(.5));w.bind("<Button-5>",lambda e:self.change_fontsize(-.5))
            if key=="border_width":
                w.bind("<MouseWheel>",self.on_line_thickness_wheel);w.bind("<Button-4>",lambda e:self.change_line_thickness(.5));w.bind("<Button-5>",lambda e:self.change_line_thickness(-.5))
            v.trace_add("write",lambda *a,k=key:self.schedule_property_update(k))
        row=3+len(widget_rows)
        ttk.Label(wf,text="Scope: This widget, All selected widgets, All in field, or All compatible. X and Y stay local. Changes apply as one undoable operation.",wraplength=285,style="Muted.TLabel").grid(row=row,column=0,columnspan=3,sticky="w",pady=(9,4))
        buttons=ttk.Frame(wf);buttons.grid(row=row+1,column=0,columnspan=3,sticky="ew")
        ttk.Button(buttons,text="Undo",command=self.undo_change).pack(side=tk.LEFT,fill=tk.X,expand=True,padx=2)
        ttk.Button(buttons,text="Redo",command=self.redo_change).pack(side=tk.LEFT,fill=tk.X,expand=True,padx=2)
        ttk.Button(wf,text="Reset selected widget",command=self.reset_widget).grid(row=row+2,column=0,columnspan=3,sticky="ew",pady=3)
        ttk.Button(wf,text="Reset all changes",command=self.reset_all).grid(row=row+3,column=0,columnspan=3,sticky="ew",pady=3)
    def build_options(self):
        """Adobe-style Options tab: per-widget behavior flags and char limit."""
        self.opt_vars={};self.opt_rows=[];self._options_rec=None;self._loading_options=False
        self.opt_host,self.opt_canvas,of=self._scrollable_tab("Options")
        self.opt_frame=of
        self.opt_frame.columnconfigure(0,weight=1)
    def _clear_options(self):
        for child in list(self.opt_frame.winfo_children()):
            try:child.destroy()
            except Exception:pass
        self.opt_vars={};self.opt_rows=[]
    def load_options(self,r):
        """Rebuild the Options tab for one record; disable for multi-select."""
        self._loading_options=True
        try:
            self._clear_options();self._options_rec=r if not isinstance(r,list) else None
            if r is None:
                ttk.Label(self.opt_frame,text="Select a widget to edit its field options.",style="Muted.TLabel",wraplength=285).grid(row=0,column=0,sticky="w",pady=4)
                return
            if isinstance(r,list):
                ttk.Label(self.opt_frame,text="Options are not available in multi-select mode. Select one widget.",style="Muted.TLabel",wraplength=285).grid(row=0,column=0,sticky="w",pady=4)
                return
            kind=r.type if r.type in FIELD_OPTION_ROWS else "Text"
            ttk.Label(self.opt_frame,text="Field: %s (%s)"%(r.name,kind),wraplength=285,style="Muted.TLabel").grid(row=0,column=0,sticky="w",pady=(0,6))
            row=1
            for key,label,bit,inverse in FIELD_OPTION_ROWS.get(kind,[])+FIELD_OPTION_COMMON:
                checked=(not bool(r.flags&(1<<bit))) if inverse else bool(r.flags&(1<<bit))
                var=tk.BooleanVar(value=checked)
                self.opt_vars[key]=(var,bit,inverse)
                cb=ttk.Checkbutton(self.opt_frame,text=label,variable=var,command=lambda k=key:self._options_flags_changed(k))
                cb.grid(row=row,column=0,sticky="w",pady=1);self.opt_rows.append(cb);row+=1
            if kind in FIELD_OPTION_MAXLEN_TYPES:
                ttk.Label(self.opt_frame,text="Character limit (0 = no limit):").grid(row=row,column=0,sticky="w",pady=(8,2));row+=1
                mv=tk.StringVar(value=str(int(getattr(r,"maxlen",0) or 0)))
                self.opt_vars["maxlen"]=mv
                me=ttk.Spinbox(self.opt_frame,textvariable=mv,from_=0,to=10000,increment=1,width=20)
                me.grid(row=row,column=0,sticky="ew",pady=2);self.opt_rows.append(me);row+=1
                mv.trace_add("write",lambda *a:self.schedule_property_update("maxlen"))
                if kind=="Text":
                    ttk.Label(self.opt_frame,text="Comb needs a character limit above.",style="Muted.TLabel",wraplength=285).grid(row=row,column=0,sticky="w",pady=(2,0));row+=1
            ttk.Label(self.opt_frame,text="Options apply to the whole logical field (every widget sharing this field name).",style="Muted.TLabel",wraplength=285).grid(row=row,column=0,sticky="w",pady=(10,0))
        finally:self._loading_options=False
    def _options_flags_changed(self,key=None):
        if getattr(self,"_loading_options",False) or self.loading_properties:return
        rec=self._options_rec
        if rec is None:return
        ff=int(rec.flags or 0)
        # Preserve unmanaged bits; rewrite only rows shown for this type.
        try:base=int(self.prop_vars["flags"].get() or 0)
        except Exception:base=ff
        ff=base
        for k,v in self.opt_vars.items():
            if k=="maxlen" or not isinstance(v,tuple):continue
            var,bit,inverse=v
            try:on=bool(var.get())
            except Exception:continue
            bit_on=(not on) if inverse else on
            if bit_on:ff|=(1<<bit)
            else:ff&=~(1<<bit)
        self.loading_properties=True
        try:self.prop_vars["flags"].set(str(ff))
        finally:self.loading_properties=False
        self.schedule_property_update("flags")
    def build_actions(self):
        f=ttk.Frame(self.notebook,padding=8);self.notebook.add(f,text="JavaScript / Actions");f.rowconfigure(1,weight=1);f.columnconfigure(0,weight=1)
        self.var_action_event=tk.StringVar(value=ACTION_KEYS[0][0]);self.action_scripts={label:"" for label,key in ACTION_KEYS}
        self.action_combo=ttk.Combobox(f,textvariable=self.var_action_event,values=[x[0] for x in ACTION_KEYS],state="readonly");self.action_combo.grid(row=0,column=0,sticky="ew");self.action_combo.bind("<<ComboboxSelected>>",self.switch_action)
        self.action_text_widget=tk.Text(f,width=35,height=20,wrap="none");self.action_text_widget.grid(row=1,column=0,sticky="nsew",pady=5);self.action_text_widget.bind("<KeyRelease>",lambda e:self.schedule_action_update())
        ttk.Label(f,text="Action scripts update automatically. Empty text removes the selected action. Calculation order is retained.",wraplength=285,style="Muted.TLabel").grid(row=2,column=0,sticky="w")
    def bind_keys(self):
        # Keyboard and visible buttons call the exact same movement function.
        # With a widget selected, arrows move it; with no selection, Up/Down
        # scroll the page, Left/Right turn pages. Ctrl+Left/Right jump to ends.
        self.bind_all("<Up>",lambda e:self._arrow_vertical(-1,e))
        self.bind_all("<Down>",lambda e:self._arrow_vertical(1,e))
        self.bind_all("<Left>",lambda e:self._arrow_horizontal(-1,e))
        self.bind_all("<Right>",lambda e:self._arrow_horizontal(1,e))
        self.bind_all("<Prior>",lambda e:self.prev_page());self.bind_all("<Next>",lambda e:self.next_page())
        self.bind_all("<Control-Home>",lambda e:self.first_page());self.bind_all("<Control-End>",lambda e:self.last_page())
        self.bind_all("<Control-Left>",lambda e:self.first_page());self.bind_all("<Control-Right>",lambda e:self.last_page())
        self.bind_all("<Control-z>",lambda e:self.undo_change());self.bind_all("<Control-y>",lambda e:self.redo_change())
        self.bind_all("<Control-o>",lambda e:self.add_files())
        self.bind_all("<Control-c>",lambda e:self.copy_selected_widgets());self.bind_all("<Control-x>",lambda e:self.cut_selected_widgets())
        self.bind_all("<Control-v>",self._paste_unified,add="+")
        self.bind_all("<Control-s>",lambda e:self.output_selected())
        self.bind_all("<Control-S>",lambda e:self.output_all())
        self.bind_all("<Control-plus>",lambda e:self.change_zoom(0.1));self.bind_all("<Control-equal>",lambda e:self.change_zoom(0.1))
        self.bind_all("<Control-minus>",lambda e:self.change_zoom(-0.1));self.bind_all("<Control-0>",lambda e:(self.var_zoom.set(1.0),self.render()))
        self.bind_all("<Delete>",self._delete_key_event);self.bind_all("<BackSpace>",self._delete_key_event)
        # Cross-platform Ctrl + wheel zoom. The handler consumes the event so
        # the canvas is not scrolled at the same time.
        self.bind_all("<Control-MouseWheel>",self._ctrl_wheel_zoom,add="+")
        self.bind_all("<Control-Button-4>",lambda e:self._ctrl_wheel_zoom(e,1),add="+")
        self.bind_all("<Control-Button-5>",lambda e:self._ctrl_wheel_zoom(e,-1),add="+")
        # Plain wheel scrolls the page vertically; Shift + wheel goes horizontal.
        try:
            self.canvas.bind("<MouseWheel>",self._wheel_scroll_vertical,add="+")
            self.canvas.bind("<Button-4>",lambda e:self.canvas.yview_scroll(-3,"units"),add="+")
            self.canvas.bind("<Button-5>",lambda e:self.canvas.yview_scroll(3,"units"),add="+")
            self.canvas.bind("<Shift-MouseWheel>",lambda e:self.canvas.xview_scroll(-2 if getattr(e,"delta",0)>0 else 2,"units"),add="+")
            self.canvas.bind("<Shift-Button-4>",lambda e:self.canvas.xview_scroll(-2,"units"),add="+")
            self.canvas.bind("<Shift-Button-5>",lambda e:self.canvas.xview_scroll(2,"units"),add="+")
        except Exception:pass
    def _wheel_scroll_vertical(self,event=None):
        try:
            state=int(getattr(event,"state",0) or 0)
            if state&4:return None
            if state&1:return None
            delta=getattr(event,"delta",0)
            units=int(-1*(delta/120)) if delta else 0
            if units==0:units=-3 if (delta or 0)>0 else 3
            self.canvas.yview_scroll(units,"units")
            return "break"
        except Exception:return None
    def _arrow_vertical(self,dy,event=None):
        if self.movement_focus_blocked():return None
        if self.selected_record() is not None:
            return self.move_selected_widget(0,dy,"keyboard",event)
        try:self.canvas.yview_scroll(3*int(dy),"units")
        except Exception:pass
        return "break"
    def _arrow_horizontal(self,dx,event=None):
        if self.movement_focus_blocked():return None
        if self.selected_record() is not None:
            return self.move_selected_widget(dx,0,"keyboard",event)
        if dx<0:self.prev_page()
        else:self.next_page()
        return "break"
    def _ctrl_wheel_zoom(self,event,direction=None):
        if direction is None:
            delta=getattr(event,"delta",0)
            direction=1 if delta>0 else -1 if delta<0 else 0
        if direction:
            self.change_zoom(0.1 if direction>0 else -0.1)
            return "break"
    def movement_focus_blocked(self):
        widget=self.focus_get()
        if widget is None or widget is self.canvas:return False
        try:cls=str(widget.winfo_class())
        except Exception:cls=""
        return cls in ("Entry","TEntry","Spinbox","TSpinbox","Combobox","TCombobox","Listbox","Text","Menu","Scrollbar","TScrollbar","Scale","TScale")
    def flush_geometry_editor(self):
        # Commit an unfinished property edit before translating the resulting rectangle.
        if self.auto_after:
            self.cancel_auto_apply();self.auto_apply_properties()
    def move_selected_widget(self,ux,uy,source="button",event=None):
        """Move the selected widget by one configured step without changing width/height."""
        if source=="keyboard" and self.movement_focus_blocked():return
        self.flush_geometry_editor()
        rec=self.selected_record()
        if rec is None:
            self.var_status.set("Select a widget before using movement controls.")
            return "break" if source=="keyboard" else None
        try:step=max(0.0,float(self.var_step.get() or 1.0))
        except Exception:step=1.0
        if event is not None and (getattr(event,"state",0)&1):step*=10.0
        old=Rect(rec.rect);old_values=rect_tuple(old)
        new=translate_rect_within_page(old,self.page().rect,float(ux)*step,float(uy)*step)
        new_values=rect_tuple(new)
        if new_values==old_values:
            self.var_status.set("Movement stopped at the PDF page boundary.")
            return "break" if source=="keyboard" else None
        # Direct pending write. Do not invoke property scopes or rebuild from X/Y/W/H.
        bucket=self.pending.setdefault(self.current_path,{})
        bucket.setdefault((self.page_index,rec.xref),{})["rect"]=new_values
        rec.rect=new
        self.undo.append((self.current_path,self.page_index,rec.xref,"rect",old_values,new_values));self.redo=[]
        self.loading_properties=True
        try:
            self.prop_vars["x"].set(str(round(new.x0,3)))
            self.prop_vars["y"].set(str(round(new.y0,3)))
            # Width and Height are intentionally not assigned here.
        finally:self.loading_properties=False
        self.update_overlay_rect(rec);self.update_field_item_color(rec)
        self.var_status.set("Moved %s by %g pt; size preserved at %g x %g pt."%(source,step,new.width,new.height))
        return "break" if source=="keyboard" else None
    def _center_dialog(self,dialog):
        """Center a transient dialog over the application window."""
        dialog.update_idletasks()
        x=self.winfo_rootx()+max(0,(self.winfo_width()-dialog.winfo_width())//2)
        y=self.winfo_rooty()+max(0,(self.winfo_height()-dialog.winfo_height())//2)
        dialog.geometry("+%d+%d"%(x,y))
    def _themed_message(self,title,message,kind="info"):
        """Theme-aware replacement for native information, warning, and error boxes."""
        t=DARK if self.var_dark.get() else LIGHT
        dialog=tk.Toplevel(self);dialog.title(title);dialog.transient(self);dialog.resizable(False,False);dialog.configure(bg=t["bg"])
        body=tk.Frame(dialog,bg=t["panel"],highlightbackground=t["border"],highlightthickness=1,padx=18,pady=14);body.pack(fill=tk.BOTH,expand=True,padx=8,pady=8)
        symbol={"error":"!","warning":"!","info":"i"}.get(kind,"i")
        symbol_color=t["changed"] if kind in ("error","warning") else t["accent"]
        tk.Label(body,text=symbol,bg=symbol_color,fg=t["accent_text"],font=(self.ui_font(),12,"bold"),width=2).grid(row=0,column=0,sticky="n",padx=(0,12))
        tk.Label(body,text=str(message),bg=t["panel"],fg=t["text"],justify=tk.LEFT,anchor="w",wraplength=520,font=(self.ui_font(),10)).grid(row=0,column=1,sticky="w")
        ttk.Button(body,text="OK",command=dialog.destroy).grid(row=1,column=0,columnspan=2,sticky="e",pady=(16,0))
        dialog.protocol("WM_DELETE_WINDOW",dialog.destroy);dialog.bind("<Return>",lambda e:dialog.destroy());dialog.bind("<Escape>",lambda e:dialog.destroy())
        self._center_dialog(dialog);dialog.grab_set();dialog.focus_force();self.wait_window(dialog)
    def _themed_confirm(self,title,message):
        """Theme-aware yes/no confirmation dialog."""
        t=DARK if self.var_dark.get() else LIGHT;result={"value":False}
        dialog=tk.Toplevel(self);dialog.title(title);dialog.transient(self);dialog.resizable(False,False);dialog.configure(bg=t["bg"])
        body=tk.Frame(dialog,bg=t["panel"],highlightbackground=t["border"],highlightthickness=1,padx=18,pady=14);body.pack(fill=tk.BOTH,expand=True,padx=8,pady=8)
        tk.Label(body,text=str(message),bg=t["panel"],fg=t["text"],justify=tk.LEFT,anchor="w",wraplength=520,font=(self.ui_font(),10)).pack(fill=tk.X)
        buttons=ttk.Frame(body);buttons.pack(anchor="e",pady=(16,0))
        def finish(value):result["value"]=bool(value);dialog.destroy()
        ttk.Button(buttons,text="No",command=lambda:finish(False)).pack(side=tk.RIGHT,padx=(6,0))
        ttk.Button(buttons,text="Yes",style="Accent.TButton",command=lambda:finish(True)).pack(side=tk.RIGHT)
        dialog.protocol("WM_DELETE_WINDOW",lambda:finish(False));dialog.bind("<Escape>",lambda e:finish(False))
        self._center_dialog(dialog);dialog.grab_set();dialog.focus_force();self.wait_window(dialog);return result["value"]
    def _themed_float_dialog(self,title,prompt,initialvalue,minvalue,maxvalue):
        """Theme-aware bounded floating-point input dialog."""
        t=DARK if self.var_dark.get() else LIGHT;result={"value":None};value=tk.StringVar(value="%g"%float(initialvalue));error=tk.StringVar(value="")
        dialog=tk.Toplevel(self);dialog.title(title);dialog.transient(self);dialog.resizable(False,False);dialog.configure(bg=t["bg"])
        body=tk.Frame(dialog,bg=t["panel"],highlightbackground=t["border"],highlightthickness=1,padx=18,pady=14);body.pack(fill=tk.BOTH,expand=True,padx=8,pady=8)
        tk.Label(body,text=prompt,bg=t["panel"],fg=t["text"],anchor="w",font=(self.ui_font(),10)).pack(fill=tk.X)
        entry=ttk.Entry(body,textvariable=value,width=24);entry.pack(fill=tk.X,pady=(8,0))
        tk.Label(body,textvariable=error,bg=t["panel"],fg=t["changed"],anchor="w",font=(self.ui_font(),9)).pack(fill=tk.X,pady=(4,0))
        buttons=ttk.Frame(body);buttons.pack(anchor="e",pady=(12,0))
        def cancel():dialog.destroy()
        def accept():
            try:number=float(value.get())
            except Exception:error.set("Enter a valid number.");entry.focus_set();entry.selection_range(0,tk.END);return
            if number<minvalue or number>maxvalue:error.set("Enter a value from %g to %g."%(minvalue,maxvalue));entry.focus_set();entry.selection_range(0,tk.END);return
            result["value"]=number;dialog.destroy()
        ttk.Button(buttons,text="Cancel",command=cancel).pack(side=tk.RIGHT,padx=(6,0));ttk.Button(buttons,text="OK",style="Accent.TButton",command=accept).pack(side=tk.RIGHT)
        dialog.protocol("WM_DELETE_WINDOW",cancel);dialog.bind("<Return>",lambda e:accept());dialog.bind("<Escape>",lambda e:cancel())
        self._center_dialog(dialog);dialog.grab_set();entry.focus_set();entry.selection_range(0,tk.END);self.wait_window(dialog);return result["value"]
    def validate_movement_controller(self):
        """Run a reversible in-app movement test on the selected widget."""
        self.flush_geometry_editor();rec=self.selected_record()
        if rec is None:
            self._themed_message("Movement test","Select a widget first.","error");return
        original=Rect(rec.rect);page_rect=Rect(self.page().rect)
        tests=((1,0),(-1,0),(0,1),(0,-1),(1,1),(-1,-1))
        failures=[]
        try:step=max(0.1,float(self.var_step.get() or 1.0))
        except Exception:step=1.0
        for ux,uy in tests:
            moved=translate_rect_within_page(original,page_rect,ux*step,uy*step)
            if abs(moved.width-original.width)>1e-7 or abs(moved.height-original.height)>1e-7:
                failures.append("size changed for (%d,%d)"%(ux,uy))
            if moved.x0<page_rect.x0-1e-7 or moved.y0<page_rect.y0-1e-7 or moved.x1>page_rect.x1+1e-7 or moved.y1>page_rect.y1+1e-7:
                failures.append("boundary failed for (%d,%d)"%(ux,uy))
        if failures:
            self._themed_message("Movement test","FAILED:\n"+"\n".join(failures),"error")
        else:
            self._themed_message("Movement test","PASS\n\nButtons and arrow keys share the same movement function.\nWidth and Height remain unchanged.\nPDF page boundaries are enforced.","info")
    def _destroy_combobox_popdowns(self,widget=None):
        """Destroy cached ttk Combobox pop-downs so the next open uses current colors."""
        parent=self if widget is None else widget
        for child in parent.winfo_children():
            if isinstance(child,ttk.Combobox):
                try:
                    popdown=child.tk.call("ttk::combobox::PopdownWindow",child)
                    child.tk.call("destroy",popdown)
                except tk.TclError:pass
            self._destroy_combobox_popdowns(child)
    def theme(self):
        t=DARK if self.var_dark.get() else LIGHT
        try:self.style.theme_use("clam")
        except Exception:pass
        self.configure(bg=t["bg"])
        # Ttk combobox pop-downs are Tk Listboxes, so theme their option database explicitly.
        for pattern,value in (("*TCombobox*Listbox.background",t["combo"]),("*TCombobox*Listbox.foreground",t["text"]),("*TCombobox*Listbox.selectBackground",t["accent"]),("*TCombobox*Listbox.selectForeground",t["accent_text"]),("*TCombobox*Listbox.highlightBackground",t["border"]),("*TCombobox*Listbox.highlightColor",t["accent"])):
            self.option_add(pattern,value,0)
        self._destroy_combobox_popdowns()
        self.style.configure(".",background=t["panel"],foreground=t["text"]);self.style.configure("TFrame",background=t["panel"]);self.style.configure("TLabel",background=t["panel"],foreground=t["text"]);self.style.configure("Muted.TLabel",background=t["panel"],foreground=t["muted"]);self.style.configure("TLabelframe",background=t["panel"],foreground=t["text"],bordercolor=t["border"]);self.style.configure("TLabelframe.Label",background=t["panel"],foreground=t["accent"])
        self.style.configure("Group.TLabel",background=t["panel"],foreground=t["muted"],font=(self.ui_font(),8,"bold"));self.style.configure("TSeparator",background=t["border"])
        self.style.configure("TButton",background=t["button"],foreground=t["text"]);self.style.map("TButton",background=[("disabled",t["disabled_bg"]),("pressed",t["button_pressed"]),("active",t["button_hover"]),("!disabled",t["button"])],foreground=[("disabled",t["disabled_fg"]),("!disabled",t["text"])])
        self.style.configure("Accent.TButton",background=t["accent"],foreground=t["accent_text"]);self.style.map("Accent.TButton",background=[("pressed",t["button_pressed"]),("active",t["button_hover"]),("!disabled",t["accent"])],foreground=[("!disabled",t["accent_text"])])
        self.style.configure("TCheckbutton",background=t["panel"],foreground=t["text"]);self.style.map("TCheckbutton",background=[("active",t["check_hover"]),("selected",t["panel"]),("!active",t["panel"])],foreground=[("disabled",t["disabled_fg"]),("!disabled",t["text"])])
        self.style.configure("Link.TCheckbutton",background=t["panel"],foreground=t["text"],padding=(4,2));self.style.map("Link.TCheckbutton",background=[("active",t["check_hover"]),("selected",t["check_hover"]),("!active",t["panel"])],foreground=[("!disabled",t["text"])])
        self.style.configure("Tools.TMenubutton",background=t["button"],foreground=t["text"],arrowcolor=t["text"],padding=(7,3),relief="raised")
        self.style.map("Tools.TMenubutton",background=[("disabled",t["disabled_bg"]),("pressed",t["button_pressed"]),("active",t["button_hover"]),("!disabled",t["button"])],foreground=[("disabled",t["disabled_fg"]),("!disabled",t["text"])],arrowcolor=[("disabled",t["disabled_fg"]),("!disabled",t["text"])])
        try:
            menus=[self.nav_tools_menu,self.nav_settings_menu,self.nav_move_menu,self.widget_context_menu]
            menus.extend(getattr(self,"_themeable_menus",[]))
            if getattr(self,"menubar",None) is not None:menus.append(self.menubar)
            for menu in menus:
                menu.configure(background=t["menu_bg"],foreground=t["menu_fg"],activebackground=t["menu_active_bg"],activeforeground=t["menu_active_fg"],disabledforeground=t["menu_disabled_fg"],selectcolor=t["accent"],relief=tk.SOLID,borderwidth=1)
        except Exception:pass
        self.style.configure("TEntry",fieldbackground=t["entry"],foreground=t["text"],insertcolor=t["text"]);self.style.configure("TSpinbox",fieldbackground=t["entry"],foreground=t["text"],arrowcolor=t["text"]);self.style.configure("TCombobox",fieldbackground=t["combo"],foreground=t["text"],background=t["button"],arrowcolor=t["text"])
        self.style.map("TCombobox",fieldbackground=[("readonly",t["combo"])],foreground=[("readonly",t["text"])],selectbackground=[("readonly",t["accent"])],selectforeground=[("readonly",t["accent_text"])]);self.style.map("TSpinbox",fieldbackground=[("readonly",t["entry"])],foreground=[("readonly",t["text"])])
        self.style.configure("TNotebook",background=t["panel"],bordercolor=t["border"]);self.style.configure("TNotebook.Tab",background=t["tab"],foreground=t["text"],padding=(8,4));self.style.map("TNotebook.Tab",background=[("selected",t["tab_sel"]), ("active",t["accent"])],foreground=[("selected",t["text"]),("active",t["accent_text"])])
        for sty in ("App.Vertical.TScrollbar","App.Horizontal.TScrollbar"):
            self.style.configure(sty,background=t["scroll_thumb"],troughcolor=t["scroll_trough"],bordercolor=t["scroll_trough"],arrowcolor=t["scroll_arrow"],darkcolor=t["scroll_thumb"],lightcolor=t["scroll_thumb"])
            self.style.map(sty,background=[("active",t["accent"]),("pressed",t["accent"])])
        self.canvas.configure(bg=t["canvas"]);self.field_canvas.configure(bg=t["panel"]);self.widget_canvas.configure(bg=t["panel"])
        for w in (self.file_list,self.field_list):w.configure(bg=t["entry"],fg=t["text"],selectbackground=t["accent"],selectforeground=t["accent_text"],highlightbackground=t["border"])
        self.action_text_widget.configure(bg=t["entry"],fg=t["text"],insertbackground=t["text"],selectbackground=t["accent"],selectforeground=t["accent_text"])
        for key in ("text_color","fill_color","border_color"):self.update_color_swatch(key)
        self.render();self.save_settings()
    def _widget_type_code(self, type_name):
        return {"Button":1,"Checkbox":2,"Combo box":3,"List box":4,"Radio button":5,"Signature":6,"Text":7}.get(type_name,7)
    def _new_widget_dialog(self, title, default_name, default_type="Text", existing=None):
        """Theme-aware name/type dialog used by New Field.

        The suggested name follows the selected field type (e.g. Check Box0)
        and refreshes when the type changes until the name is edited by hand.
        """
        t=DARK if self.var_dark.get() else LIGHT;result={"value":None}
        dialog=tk.Toplevel(self);dialog.title(title);dialog.transient(self);dialog.resizable(False,False);dialog.configure(bg=t["bg"])
        body=tk.Frame(dialog,bg=t["panel"],highlightbackground=t["border"],highlightthickness=1,padx=18,pady=14);body.pack(fill=tk.BOTH,expand=True,padx=8,pady=8)
        name=tk.StringVar(value=default_name);kind=tk.StringVar(value=default_type);error=tk.StringVar(value="")
        existing=set(existing or []);touched={"name":False,"auto":False}
        tk.Label(body,text="Field name:",bg=t["panel"],fg=t["text"],anchor="w").grid(row=0,column=0,sticky="w",padx=(0,8),pady=3)
        name_entry=ttk.Entry(body,textvariable=name,width=30);name_entry.grid(row=0,column=1,sticky="ew",pady=3)
        tk.Label(body,text="Field type:",bg=t["panel"],fg=t["text"],anchor="w").grid(row=1,column=0,sticky="w",padx=(0,8),pady=3)
        kind_combo=ttk.Combobox(body,textvariable=kind,values=FIELD_TYPE_VALUES,state="readonly",width=27);kind_combo.grid(row=1,column=1,sticky="ew",pady=3)
        def _suggest(base_kind):
            base=NEW_FIELD_BASE_NAMES.get(base_kind,"Field");n=0
            while "%s%d"%(base,n) in existing:n+=1
            return "%s%d"%(base,n)
        def _on_name_edit(*a):
            if touched["auto"]:return
            touched["name"]=True
        def _on_kind_select(event=None):
            if touched["name"]:return
            touched["auto"]=True
            try:name.set(_suggest(kind.get() or "Text"))
            finally:touched["auto"]=False
        name.trace_add("write",_on_name_edit)
        kind_combo.bind("<<ComboboxSelected>>",_on_kind_select)
        tk.Label(body,textvariable=error,bg=t["panel"],fg=t["changed"],anchor="w").grid(row=2,column=0,columnspan=2,sticky="ew",pady=(4,0))
        buttons=ttk.Frame(body);buttons.grid(row=3,column=0,columnspan=2,sticky="e",pady=(12,0))
        def cancel():dialog.destroy()
        def accept():
            value=name.get().strip()
            if not value:error.set("Enter a field name.");name_entry.focus_set();return
            if value in existing:error.set("A field named '%s' already exists."%value);name_entry.focus_set();return
            if (kind.get() or "Text") not in FIELD_TYPE_VALUES:error.set("Choose a field type.");return
            result["value"]=(value,kind.get() or "Text");dialog.destroy()
        ttk.Button(buttons,text="Cancel",command=cancel).pack(side=tk.RIGHT,padx=(6,0));ttk.Button(buttons,text="OK",style="Accent.TButton",command=accept).pack(side=tk.RIGHT)
        dialog.protocol("WM_DELETE_WINDOW",cancel);dialog.bind("<Return>",lambda e:accept());dialog.bind("<Escape>",lambda e:cancel())
        self._center_dialog(dialog);dialog.grab_set();name_entry.focus_set();name_entry.selection_range(0,tk.END);self.wait_window(dialog);return result["value"]
    def _default_new_widget_rect(self, page, width=150.0, height=24.0, offset=0.0):
        p=Rect(page.rect)
        if p.width<=12 or p.height<=12:
            raise NoOutputError(
                "This page is too small (%.0f x %.0f pt) to place a "
                "new field on it."%(p.width,p.height))
        w=min(float(width),p.width-12);h=min(float(height),p.height-12)
        x0=p.x0+(p.width-w)/2.0+offset;y0=p.y0+(p.height-h)/2.0+offset
        x0=max(p.x0,min(x0,p.x1-w));y0=max(p.y0,min(y0,p.y1-h));return Rect(x0,y0,x0+w,y0+h)
    def _array_xrefs(self,doc,xref,key):
        typ,value=key_value(doc,int(xref),key)
        return array_refs_resolved(doc,typ,value)
    def _write_xref_array(self,doc,xref,key,refs):
        unique=[]
        for value in refs:
            value=int(value)
            if value not in unique:unique.append(value)
        doc.xref_set_key(int(xref),key,"["+" ".join("%d 0 R"%x for x in unique)+"]")
    def _ensure_page_annotation(self,doc,page_index,widget_xref,present=True):
        page_xref=int(doc.page_xref(int(page_index)));refs=self._array_xrefs(doc,page_xref,"Annots")
        widget_xref=int(widget_xref)
        if present and widget_xref not in refs:refs.append(widget_xref)
        if not present:refs=[x for x in refs if x!=widget_xref]
        self._write_xref_array(doc,page_xref,"Annots",refs)
        if present:doc.xref_set_key(widget_xref,"P","%d 0 R"%page_xref)
    def _ensure_acroform_root(self,doc,field_xref,present=True):
        import re
        acro=doc_acroform_xref(doc)
        if not acro:
            # Preserve an inline (direct-dict) /AcroForm: promote its /Fields,
            # /CO and /DR into a new indirect object instead of discarding them.
            # Otherwise duplicating in such files orphans the original fields,
            # so a later move appears to move (not copy) the widget.
            fields_refs=[];co_refs=[];dr_value=None
            try:
                ctyp,cval=key_value(doc,doc.pdf_catalog(),"AcroForm")
                if ctyp=="dict":
                    frefs=re.findall(r'/Fields\s*\[(.*?)\]',str(cval),re.S)
                    if frefs:co_refs=[];fields_refs=[int(x) for x in re.findall(r'(\d+)\s+0\s+R',frefs[0])]
                    mco=re.findall(r'/CO\s*\[(.*?)\]',str(cval),re.S)
                    if mco:co_refs=[int(x) for x in re.findall(r'(\d+)\s+0\s+R',mco[0])]
                    mdr=re.search(r'/DR\s*(<<.*?>>)',str(cval),re.S)
                    if mdr:dr_value=mdr.group(1)
                    if not fields_refs:
                        # Fall back to live widget xrefs so no field is lost.
                        try:fields_refs=[int(w.xref) for pg in doc for w in list(pg.widgets() or [])]
                        except Exception:pass
            except Exception:pass
            acro=doc.get_new_xref();doc.update_object(acro,"<< /Fields [] /NeedAppearances true >>")
            if fields_refs:self._write_xref_array(doc,acro,"Fields",fields_refs)
            if co_refs:self._write_xref_array(doc,acro,"CO",co_refs)
            if dr_value:
                try:doc.xref_set_key(acro,"DR",dr_value)
                except Exception:pass
            doc.xref_set_key(doc.pdf_catalog(),"AcroForm","%d 0 R"%acro)
        refs=self._array_xrefs(doc,acro,"Fields");field_xref=int(field_xref)
        if present and field_xref not in refs:refs.append(field_xref)
        if not present:refs=[x for x in refs if x!=field_xref]
        self._write_xref_array(doc,acro,"Fields",refs);doc.xref_set_key(acro,"NeedAppearances","true")
        return acro
    def _finalize_created_widget(self,doc,page_index,widget_xref,logical_owner=None):
        widget_xref=int(widget_xref);owner=int(logical_owner or field_owner(doc,widget_xref,"T") or widget_xref)
        self._ensure_page_annotation(doc,page_index,widget_xref,True)
        self._ensure_acroform_root(doc,owner,True)
        if owner!=widget_xref:self._ensure_acroform_root(doc,widget_xref,False)
        mark_need_appearances(doc,True)
        page=doc.load_page(int(page_index))
        if str(inherited_key(doc,widget_xref,"FT")[1]) in ("/Tx","/Ch"):generate_text_widget_appearance(doc,page,widget_xref)
        return owner
    def _add_widget_object(self, doc, page_index, spec):
        """Create a standalone field/widget and return its registered xref.

        Page and Widget wrappers are deliberately released before the page is
        loaded again, so no stale page wrapper is reused after creation.
        """
        page_index=int(page_index)
        if page_index<0 or page_index>=doc.page_count:
            raise NoOutputError(
                "Page %d does not exist in this %d-page PDF; the "
                "field was not created."%(page_index+1,doc.page_count))
        _validate_field_name(spec.get("field_name"))
        if spec.get("field_type","Text") not in FIELD_TYPE_VALUES:
            raise NoOutputError(
                "Unknown field type %r. Choose one of: %s."
                %(spec.get("field_type"),", ".join(FIELD_TYPE_VALUES)))
        page=doc.load_page(page_index)
        _validate_widget_rect(spec.get("rect"),page.rect,
                              "New field rectangle")
        require_positive(spec.get("fontsize",10) or 10,"Font size")
        require_positive(spec.get("border_width",0) or 0,"Border width",
                         allow_zero=True)
        if spec.get("field_type") in ("Combo box","List box"):
            choices=spec.get("choice_values")
            if choices is not None and (
                    not isinstance(choices,(list,tuple)) or not choices
                    or not any(str(c).strip() for c in choices)):
                raise NoOutputError(
                    "A %s needs at least one choice option; the "
                    "field was not created."%spec.get("field_type"))
        before={int(w.xref) for w in list(page.widgets() or [])}
        widget=_NewWidget()
        widget.field_name=str(spec["field_name"]).strip()
        widget.field_type=self._widget_type_code(spec.get("field_type","Text"))
        widget.rect=Rect(spec["rect"])
        _spec_value=str(spec.get("value","") or "")
        if spec.get("field_type")=="Radio button" and _spec_value.strip() in ("","Off","/Off"):
            # A radio button created with an empty value is normalized to
            # "Off" here, creating the unchecked toggle states below.
            _spec_value="Off"
        widget.field_value=_spec_value
        widget.text_font=selected_font_resource(spec.get("font","Helvetica"))
        widget.text_fontsize=float(spec.get("fontsize",10) or 10)
        widget.text_color=list(spec.get("text_color",[0]) or [0])
        widget.fill_color=list(spec.get("fill_color",[]) or []) or None
        widget.border_color=list(spec.get("border_color",[]) or []) or None
        widget.border_width=float(spec.get("border_width",0) or 0)
        widget.border_style={"Solid":"S","Dashed":"D","Beveled":"B","Inset":"I","Underline":"U"}.get(spec.get("line_style","Solid"),"S")
        if spec.get("field_type") in ("Combo box","List box"):
            widget.choice_values=list(spec.get("choice_values") or ["Option 1","Option 2"])
        try:widget.text_format=int(spec.get("align",0) or 0)
        except Exception:pass
        page.add_widget(widget)
        # Release every wrapper attached to the old page before loading again.
        del widget
        del page
        page=doc.load_page(page_index)
        candidates=[w for w in list(page.widgets() or []) if int(w.xref) not in before]
        if not candidates:raise RuntimeError("The PDF engine did not return the newly added widget.")
        xref=int(candidates[-1].xref)
        del candidates
        del page
        # Native insertion allocates the xref. Explicit registration makes the
        # standalone field visible and structurally complete in Adobe Reader.
        doc.xref_set_key(xref,"T",pdf_string(str(spec["field_name"])))
        if spec.get("field_type")=="Radio button":
            # Normalize the toggle state left behind by the "Off" creation
            # workaround: unchecked unless the source value selects it.
            _want_off=str(spec.get("value","") or "").strip() in ("","Off","/Off")
            doc.xref_set_key(xref,"V","/Off" if _want_off else "/Yes")
            doc.xref_set_key(xref,"AS","/Off" if _want_off else "/Yes")
        is_button=pdf_type_config(spec.get("field_type","Text"))[0]=="Btn"
        if not is_button:
            # Materialize every creation-time appearance property and write
            # text_format as /Q explicitly.
            # Button widgets (checkbox/radio/push) keep their native /V /AS /AP
            # toggle states untouched: a text /DA or /Q rewrite can break the
            # tick on -> off -> on cycle in viewers.
            align_value=max(0,min(2,int(spec.get("align",0) or 0)))
            doc.xref_set_key(xref,"Q",str(align_value))
            da="%s /%s %g Tf"%(da_color_operator(spec.get("text_color",[0]) or [0]),selected_font_resource(spec.get("font","Helvetica")),float(spec.get("fontsize",10) or 10))
            synchronize_da_and_font_resource(doc,xref,da)
        fill_value=list(spec.get("fill_color",[]) or [])
        border_value=list(spec.get("border_color",[]) or [])
        doc.xref_set_key(xref,"MK/BG",pdf_array(fill_value) if fill_value else "null")
        doc.xref_set_key(xref,"MK/BC",pdf_array(border_value) if border_value else "null")
        doc.xref_set_key(xref,"BS/W","%g"%max(0,float(spec.get("border_width",0) or 0)))
        try:_spec_maxlen=int(spec.get("maxlen",0) or 0)
        except Exception:_spec_maxlen=0
        if _spec_maxlen>0 and pdf_type_config(spec.get("field_type","Text"))[0] in ("Tx","Ch"):
            doc.xref_set_key(xref,"MaxLen",str(_spec_maxlen))
        doc.xref_set_key(xref,"BS/S","/"+{"Solid":"S","Dashed":"D","Beveled":"B","Inset":"I","Underline":"U"}.get(spec.get("line_style","Solid"),"S"))
        self._finalize_created_widget(doc,page_index,xref,xref)
        # A newly created independent field may carry copied field-level actions.
        copied_actions=dict(spec.get("field_actions",{}))
        for label,event in (("Calculate","C"),("Validate","V"),("Format","F"),("Keystroke","K")):
            script=copied_actions.get(label)
            if script:doc.xref_set_key(xref,"AA/"+event,"%d 0 R"%js_action_object(doc,script))
        if copied_actions.get("Calculate"):
            acro=doc_acroform_xref(doc)
            if acro:
                refs=self._array_xrefs(doc,acro,"CO")
                if xref not in refs:refs.append(xref);self._write_xref_array(doc,acro,"CO",refs)
        return xref
    def _acroform_root_refs(self, doc):
        import re
        acro=doc_acroform_xref(doc)
        if not acro:
            # Inline direct-dict /AcroForm (typical of files whose creator
            # left the AcroForm dictionary inline).
            try:
                ctyp,cval=key_value(doc,doc.pdf_catalog(),"AcroForm")
                if ctyp=="dict":
                    frefs=re.findall(r'/Fields\s*\[(.*?)\]',str(cval),re.S)
                    if frefs:return acro,[int(x) for x in re.findall(r'(\d+)\s+0\s+R',frefs[0])]
            except Exception:pass
            return acro,[]
        typ,value=key_value(doc,acro,"Fields")
        refs=array_refs_resolved(doc,typ,value)
        return acro,refs
    def _copy_field_key(self, doc, source, target, key):
        typ,value=key_value(doc,source,key)
        if typ in ("null","none") or str(value).strip() in ("","null"):return
        if typ=="string":encoded=pdf_string(pdf_text(value))
        elif typ=="name":encoded=str(value) if str(value).startswith("/") else "/"+str(value)
        else:encoded=str(value)
        doc.xref_set_key(target,key,encoded)
    def _attach_widget_to_existing_field(self, doc, source_widget_xref, new_widget_xref):
        """Join a duplicate annotation to the source logical field using /Parent and /Kids.
        Duplicate names are allowed here; grouping is done explicitly below.
        """
        import re
        source_widget_xref=int(source_widget_xref);new_widget_xref=int(new_widget_xref);owner=field_owner(doc,source_widget_xref,"T")
        parent_type,parent_value=key_value(doc,source_widget_xref,"Parent")
        acro,roots=self._acroform_root_refs(doc)
        if owner==source_widget_xref and parent_type!="xref":
            parent=doc.get_new_xref();doc.update_object(parent,"<< >>")
            for key in ("FT","T","TU","TM","Ff","V","DV","DA","Q","AA","MaxLen","Opt","I","TI"):
                self._copy_field_key(doc,source_widget_xref,parent,key)
            doc.xref_set_key(parent,"Kids","[%d 0 R %d 0 R]"%(source_widget_xref,new_widget_xref))
            for child in (source_widget_xref,new_widget_xref):
                doc.xref_set_key(child,"Parent","%d 0 R"%parent)
                for key in ("T","TU","TM","FT","Ff","V","DV","AA","MaxLen","Opt","I","TI"):doc.xref_set_key(child,key,"null")
            roots=[parent if x==source_widget_xref else x for x in roots if x!=new_widget_xref]
            if parent not in roots:roots.append(parent)
            owner=parent
        else:
            owner=int(owner);kt,kv=key_value(doc,owner,"Kids")
            kids=array_refs_resolved(doc,kt,kv)
            if source_widget_xref not in kids:kids.append(source_widget_xref)
            if new_widget_xref not in kids:kids.append(new_widget_xref)
            doc.xref_set_key(owner,"Kids","["+" ".join("%d 0 R"%x for x in kids)+"]")
            doc.xref_set_key(new_widget_xref,"Parent","%d 0 R"%owner)
            for key in ("T","TU","TM","FT","Ff","V","DV","AA","MaxLen","Opt","I","TI"):doc.xref_set_key(new_widget_xref,key,"null")
            roots=[x for x in roots if x!=new_widget_xref]
        # Ensure the AcroForm root exists first (promoting inline dicts without
        # losing fields), then write the corrected top-level /Fields list.
        # A child widget must never remain top-level, otherwise a later
        # cross-page move of one Kid appears to move the whole field.
        # Children inherit /T and /FT from the one logical field owner.
        doc.xref_set_key(new_widget_xref,"T","null")
        acro=self._ensure_acroform_root(doc,owner,True)
        self._ensure_acroform_root(doc,new_widget_xref,False)
        acro2,cur=self._acroform_root_refs(doc)
        if acro2:
            for x in roots:
                if x not in cur:cur.append(x)
            cur=[x for x in cur if x==owner or x in roots]
            if owner not in cur:cur.append(owner)
            if new_widget_xref in cur and new_widget_xref!=owner:cur=[x for x in cur if x!=new_widget_xref]
            self._write_xref_array(doc,acro2,"Fields",cur)
        page_index=0
        for pg in range(doc.page_count):
            if new_widget_xref in self._array_xrefs(doc,doc.page_xref(pg),"Annots"):page_index=pg;break
        self._finalize_created_widget(doc,page_index,new_widget_xref,owner)
        # Attachment changes the effective /V, /DA and /Q inheritance chain.
        # Rebuild all siblings only after the child is under the final owner.
        regenerate_text_appearances(doc,owner_xrefs=[owner])
        return owner
    def _copy_field_actions_to_new_owner(self,doc,source_owner,target_owner):
        """Clone field-level actions; never share a mutable action dictionary."""
        copied=[]
        for label,event in (("Calculate","C"),("Validate","V"),("Format","F"),("Keystroke","K")):
            script=extract_js(doc,source_owner,event)
            if not script:continue
            ax=js_action_object(doc,script)
            doc.xref_set_key(int(target_owner),"AA/"+event,"%d 0 R"%ax)
            copied.append(label)
        if "Calculate" in copied:
            acro=doc_acroform_xref(doc)
            if acro:
                refs=self._array_xrefs(doc,acro,"CO")
                source_owner=int(source_owner);target_owner=int(target_owner)
                if target_owner not in refs:
                    try:pos=refs.index(source_owner)+1
                    except ValueError:pos=len(refs)
                    refs.insert(pos,target_owner)
                    self._write_xref_array(doc,acro,"CO",refs)
        return copied
    def _validate_duplicate_structure(self,doc,page_index,source_xref,new_xref,same_field):
        """Fail fast instead of leaving a malformed AcroForm tree in memory."""
        source_xref=int(source_xref);new_xref=int(new_xref)
        page_annots=self._array_xrefs(doc,doc.page_xref(int(page_index)),"Annots")
        if new_xref not in page_annots:raise ValueError("Duplicated widget is missing from page /Annots.")
        if new_xref<=0 or new_xref>=doc.xref_length():raise ValueError("Duplicated widget xref is invalid.")
        acro,roots=self._acroform_root_refs(doc)
        if not acro:raise ValueError("The PDF has no valid /AcroForm dictionary after duplication.")
        owner=field_owner(doc,new_xref,"T")
        if same_field:
            source_owner=field_owner(doc,source_xref,"T")
            if owner!=source_owner:raise ValueError("Duplicate does not resolve to the source logical field owner.")
            pt,pv=key_value(doc,new_xref,"Parent")
            if pt!="xref" or int(str(pv).split()[0])!=owner:raise ValueError("Duplicate /Parent does not point to the logical owner.")
            kids=self._array_xrefs(doc,owner,"Kids")
            if source_xref not in kids or new_xref not in kids:raise ValueError("Logical owner /Kids is incomplete.")
            if new_xref in roots:raise ValueError("Child widget was incorrectly registered as a top-level field.")
        else:
            if owner not in roots:raise ValueError("New independent field is absent from /AcroForm /Fields.")
        return owner
    def _record_created_widget(self, spec, live_xref):
        item=dict(spec);item["live_xref"]=int(live_xref);self.created_widgets.setdefault(self.current_path,[]).append(item)
        self.linked_cache.pop(self.current_path,None)
    def load_page_records(self):
        """Synchronize the current page's UI records with the in-memory PDF.

        This scan intentionally uses a fresh Page wrapper and releases it before
        returning. render() may still redraw afterward, but current_records is
        already correct before that redraw begins.
        """
        if not self.current_path:return []
        self.linked_cache.pop(self.current_path,None)
        doc=self.docs[self.current_path]
        page=doc.load_page(self.page_index)
        records=[]
        for widget in list(page.widgets() or []):
            try:records.append(self.modified_record(FieldRecord(self.page_index,widget,doc)))
            except Exception:continue
        self.current_records=records
        del page
        return records
    def _detach_widget_to_independent_field(self,doc,widget_xref,new_name):
        """Detach one Kid and turn it into an independent terminal field/widget.

        The original sibling widgets remain under their former logical parent.
        The detached widget keeps only visual annotation data plus copied field
        keys and becomes a top-level /AcroForm /Fields entry.
        """
        widget_xref=int(widget_xref);owner=field_owner(doc,widget_xref,"T")
        if owner==widget_xref:
            doc.xref_set_key(widget_xref,"T",pdf_string(new_name))
            self._ensure_acroform_root(doc,widget_xref,True)
            return widget_xref
        # Remove this child from the previous parent's /Kids array.
        siblings=self._array_xrefs(doc,owner,"Kids")
        siblings=[x for x in siblings if x!=widget_xref]
        self._write_xref_array(doc,owner,"Kids",siblings)
        # Materialize inherited logical-field keys on the terminal widget.
        for key in ("FT","TU","TM","Ff","V","DV","DA","Q","AA","MaxLen","Opt","I","TI"):
            typ,value,source=inherited_key(doc,widget_xref,key)
            if not source or typ in ("null","none") or str(value).strip() in ("","null"):continue
            if typ=="string":encoded=pdf_string(pdf_text(value))
            elif typ=="name":encoded=str(value) if str(value).startswith("/") else "/"+str(value)
            else:encoded=str(value)
            doc.xref_set_key(widget_xref,key,encoded)
        doc.xref_set_key(widget_xref,"Parent","null")
        doc.xref_set_key(widget_xref,"T",pdf_string(new_name))
        self._ensure_acroform_root(doc,widget_xref,True)
        self._ensure_acroform_root(doc,owner,True)
        mark_need_appearances(doc,True)
        return widget_xref
    def _promote_created_duplicate_to_new_field(self,live_xref,new_name):
        """Update creation replay metadata after a linked duplicate is renamed."""
        for spec in self.created_widgets.get(self.current_path,[]):
            if int(spec.get("live_xref",-1))!=int(live_xref):continue
            spec["operation"]="duplicate_new_field"
            spec["field_name"]=str(new_name)
            spec.pop("source_xref",None)
            spec.pop("source_page_index",None)
            break
    def _handle_widget_name_edit(self,rec,new_name):
        """Rename a field, detaching only the selected Kid when necessary.

        Blank names and names already used by a different logical
        field are rejected (never silently dropped or merged).
        """
        new_name=_validate_field_name(new_name,"New field name")
        doc=self.docs[self.current_path]
        owner=field_owner(doc,rec.xref,"T")
        if new_name!=rec.name:
            for page in doc:
                for widget in list(page.widgets() or []):
                    existing_name=widget.field_name or ""
                    # Qualified names ("City.City") also reserve
                    # their leaf segment against a plain rename.
                    if (existing_name==new_name
                            or existing_name.rsplit(".",1)[-1]==new_name) and \
                            field_owner(doc,widget.xref,"T")!=owner:
                        raise NoOutputError(
                            "A different field named '%s' already "
                            "exists. Rename rejected; the field "
                            "keeps its current name '%s'."
                            %(new_name,rec.name))
        refs=self.linked_refs(rec)
        if owner!=int(rec.xref) and len(refs)>1:
            self._detach_widget_to_independent_field(doc,rec.xref,new_name)
            self._promote_created_duplicate_to_new_field(rec.xref,new_name)
            self.linked_cache.pop(self.current_path,None)
            bucket=self.pending.setdefault(self.current_path,{})
            bucket.setdefault((rec.page_index,rec.xref),{})["name"]=new_name
            rec.name=new_name
            self.load_page_records()
            return {(rec.page_index,rec.xref)}
        # A standalone field rename remains a normal logical-field operation.
        doc.xref_set_key(owner,"T",pdf_string(new_name))
        self.linked_cache.pop(self.current_path,None)
        bucket=self.pending.setdefault(self.current_path,{})
        bucket.setdefault((rec.page_index,rec.xref),{})["name"]=new_name
        rec.name=new_name
        self.load_page_records()
        return {(rec.page_index,rec.xref)}
    def add_new_field(self):
        if not self.current_path:return self._themed_message("New Field","Open a PDF first.","error")
        existing={w.field_name for page in self.docs[self.current_path] for w in list(page.widgets() or []) if w.field_name}
        def _suggest(base_kind):
            base=NEW_FIELD_BASE_NAMES.get(base_kind,"Field");n=0
            while "%s%d"%(base,n) in existing:n+=1
            return "%s%d"%(base,n)
        result=self._new_widget_dialog("Create New Field",_suggest("Text"),"Text",existing)
        if not result:return
        name,kind=result
        try:name=_validate_field_name(name)
        except Exception as exc:return self._themed_message("New Field",str(exc),"error")
        if name in existing:return self._themed_message("New Field","A field named '%s' already exists. Use Duplicated... to add a widget to an existing field."%name,"error")
        doc=self.docs[self.current_path];page=self.page()
        if kind in ("Checkbox","Radio button"):rect=self._default_new_widget_rect(page,width=13.0,height=13.0)
        else:rect=self._default_new_widget_rect(page)
        spec={"operation":"new","page_index":self.page_index,"field_name":name,"field_type":kind,"rect":rect_tuple(rect),"value":"","font":"Helvetica","fontsize":10.0,"text_color":[0],"fill_color":list(NEW_FIELD_STYLE_DEFAULTS["fill_color"]),"border_color":list(NEW_FIELD_STYLE_DEFAULTS["border_color"]),"border_width":NEW_FIELD_STYLE_DEFAULTS["border_width"],"line_style":NEW_FIELD_STYLE_DEFAULTS["line_style"],"align":0}
        try:
            xref=self._add_widget_object(doc,self.page_index,spec);self._record_created_widget(spec,xref);self.selected_xref=xref;self.load_page_records();self.render()
            note=""
            if kind=="Button":note=" It has no action yet; add one in JavaScript / Actions."
            elif kind=="Signature":note=" It is an empty signature placeholder until signed."
            elif kind in ("Combo box","List box"):note=" Placeholder options Option 1/Option 2 were created; edit them before shipping the form."
            self.var_status.set("Created field '%s' on page %d.%s"%(name,self.page_index+1,note))
        except Exception as exc:self._themed_message("New Field",str(exc),"error")
    def _next_duplicate_field_name(self,base):
        """Number a copied field by incrementing, never by stacking "(1)".

        "Text Field0" -> "Text Field1" -> "Text Field2"; "Field(1)" ->
        "Field(2)"; a bare "Field" -> "Field1". Loops until the name is free.
        """
        import re
        existing={w.field_name for page in self.docs[self.current_path] for w in list(page.widgets() or []) if w.field_name}
        def _inc(name):
            m=re.match(r'^(.*)\((\d+)\)$',name)
            if m:return '%s(%d)'%(m.group(1),int(m.group(2))+1)
            m=re.match(r'^(.*?)(\d+)$',name)
            if m:return '%s%d'%(m.group(1),int(m.group(2))+1)
            return name+'1'
        candidate=_inc(base)
        while candidate in existing:candidate=_inc(candidate)
        return candidate
    def _duplicate_mode_dialog(self):
        t=DARK if self.var_dark.get() else LIGHT;result={"value":None}
        dialog=tk.Toplevel(self);dialog.title("Duplicated...");dialog.transient(self);dialog.resizable(False,False);dialog.configure(bg=t["bg"])
        body=tk.Frame(dialog,bg=t["panel"],highlightbackground=t["border"],highlightthickness=1,padx=18,pady=14);body.pack(fill=tk.BOTH,expand=True,padx=8,pady=8)
        tk.Label(body,text="Choose how to duplicate the selection:",bg=t["panel"],fg=t["text"],anchor="w").pack(fill=tk.X,pady=(0,10))
        def finish(value):result["value"]=value;dialog.destroy()
        ttk.Button(body,text="Duplicate as New Field",command=lambda:finish("new_field")).pack(fill=tk.X,pady=3)
        ttk.Button(body,text="Duplicate Widget in Same Field",command=lambda:finish("same_field")).pack(fill=tk.X,pady=3)
        ttk.Button(body,text="Cancel",command=lambda:finish(None)).pack(fill=tk.X,pady=(10,3))
        dialog.protocol("WM_DELETE_WINDOW",lambda:finish(None));dialog.bind("<Escape>",lambda e:finish(None))
        self._center_dialog(dialog);dialog.grab_set();dialog.focus_force();self.wait_window(dialog);return result["value"]
    def duplicate_selected_widget(self):
        rec=self.selected_record()
        if rec is None:return self._themed_message("Duplicated...","Select a widget first.","error")
        mode=self._duplicate_mode_dialog()
        if not mode:return
        doc=self.docs[self.current_path];page=self.page()
        try:
            _validate_field_name(rec.name,"Source field name")
            _validate_widget_rect(rect_tuple(rec.rect),page.rect,
                                  "Source widget rectangle")
        except Exception as exc:
            return self._themed_message("Duplicated...",str(exc),"error")
        rect=translate_rect_within_page(rec.rect,page.rect,15.0,15.0)
        name=self._next_duplicate_field_name(rec.name) if mode=="new_field" else rec.name
        spec={"operation":"duplicate_new_field" if mode=="new_field" else "duplicate_same_field","page_index":self.page_index,"field_name":name,"field_type":rec.type,"rect":rect_tuple(rect),"value":rec.value,"font":rec.font,"fontsize":rec.fontsize,"text_color":list(rec.text_color),"fill_color":list(rec.fill_color),"border_color":list(rec.border_color),"border_width":rec.border_width,"line_style":rec.line_style,"align":rec.align,"maxlen":int(getattr(rec,"maxlen",0) or 0),"choice_values":_choice_values(doc,rec.xref),"field_actions":{k:v for k,v in rec.actions.items() if k in ("Calculate","Validate","Format","Keystroke") and v},"source_page_index":rec.page_index,"source_xref":int(rec.xref)}
        before=self._document_state_snapshot(self.current_path)
        try:
            source_owner=field_owner(doc,rec.xref,"T")
            xref=self._add_widget_object(doc,self.page_index,spec)
            if mode=="same_field":
                owner=self._attach_widget_to_existing_field(doc,rec.xref,xref)
            else:
                owner=field_owner(doc,xref,"T")
                self._copy_field_actions_to_new_owner(doc,source_owner,owner)
            self._validate_duplicate_structure(doc,self.page_index,rec.xref,xref,mode=="same_field")
            del page
            self._record_created_widget(spec,xref);self.selected_xref=xref;self.load_page_records();self.render()
            after=self._document_state_snapshot(self.current_path)
            self.undo.append((self.current_path,"document_snapshot",before,after));self.redo=[]
            self.var_status.set("Duplicated as %s."%("new field '%s'"%name if mode=="new_field" else "another widget in field '%s'"%rec.name))
        except Exception as exc:
            self._restore_document_state(self.current_path,before)
            self._themed_message("Duplicated...","The duplicate was rolled back because its AcroForm structure was invalid.\n\n%s"%exc,"error")
    def _clipboard_source_recs(self):
        recs=[r for r in self.current_records if r.xref in self.selected_xrefs]
        if not recs:
            rec=self.selected_record()
            if rec:recs=[rec]
        return recs
    def _spec_template_from_rec(self,rec):
        doc=self.docs.get(self.current_path)
        siblings=1
        try:siblings=len(self.linked_refs(rec))
        except Exception:siblings=1
        owner=None
        try:owner=field_owner(doc,rec.xref,"T")
        except Exception:owner=int(rec.xref)
        return {"field_name":rec.name,"field_type":rec.type,"rect":rect_tuple(rec.rect),
                "value":rec.value,"font":rec.font,"fontsize":rec.fontsize,
                "text_color":list(rec.text_color or []),"fill_color":list(rec.fill_color or []),
                "border_color":list(rec.border_color or []),"border_width":rec.border_width,
                "line_style":rec.line_style,"align":rec.align,"maxlen":int(getattr(rec,"maxlen",0) or 0),
                "choice_values":_choice_values(doc,rec.xref) if doc is not None else [],
                "field_actions":{k:v for k,v in (rec.actions or {}).items() if k in ("Calculate","Validate","Format","Keystroke") and v},
                "source_xref":int(rec.xref),"source_owner":int(owner or rec.xref),
                "sibling_count":int(siblings or 1)}
    def copy_selected_widgets(self,event=None):
        if self.movement_focus_blocked():return None
        if not self.current_path:return None
        recs=self._clipboard_source_recs()
        if not recs:
            self.var_status.set("Select a widget before copying (Ctrl+C).")
            return "break"
        self.flush_geometry_editor()
        self.widget_clipboard=[self._spec_template_from_rec(r) for r in recs]
        self._paste_count=0
        self.var_status.set("Copied %d widget%s (Ctrl+V pastes here; single-widget fields become new fields). "%(len(recs),"" if len(recs)==1 else "s"))
        return "break"
    def cut_selected_widgets(self,event=None):
        if self.movement_focus_blocked():return None
        if not self.current_path:return None
        recs=self._clipboard_source_recs()
        if not recs:
            self.var_status.set("Select a widget before cutting (Ctrl+X).")
            return "break"
        self.flush_geometry_editor()
        self.widget_clipboard=[self._spec_template_from_rec(r) for r in recs]
        self._paste_count=0
        path=self.current_path;before=self._document_state_snapshot(path)
        try:
            doc=self.docs[path];refs=[(r.page_index,int(r.xref)) for r in recs]
            created=self.created_widgets.get(path,[])
            for pg,x in refs:
                if any(int(item.get("live_xref",-1))==int(x) for item in created):
                    self.created_widgets[path]=[item for item in self.created_widgets.get(path,[]) if int(item.get("live_xref",-1))!=int(x)]
                else:self.deleted_widgets.setdefault(path,[]).append({"page_index":pg,"xref":int(x)})
                self._delete_widget_structure(doc,pg,x)
                self.pending.get(path,{}).pop((pg,x),None)
                self.widget_page_moves[path]=[m for m in self.widget_page_moves.get(path,[]) if int(m.get("live_xref",-1))!=int(x)]
            self.selected_xref=None;self.selected_xrefs=set();self.load_page_records();self.render()
            after=self._document_state_snapshot(path)
            self.undo.append((path,"document_snapshot",before,after));self.redo=[]
            self.var_status.set("Cut %d widget%s; paste with Ctrl+V."%(len(refs),"" if len(refs)==1 else "s"))
        except Exception as exc:
            self._restore_document_state(path,before);self._themed_message("Cut",str(exc),"error")
        return "break"
    def paste_widgets_from_clipboard(self,event=None):
        if self.movement_focus_blocked():return None
        if not self.current_path:
            self.var_status.set("Open a PDF before pasting.")
            return "break"
        if not getattr(self,"widget_clipboard",None):
            self.var_status.set("Clipboard is empty: copy or cut a widget before pasting (Ctrl+V).")
            return "break"
        self.flush_geometry_editor()
        doc=self.docs[self.current_path];page=self.page()
        try:page_rect=Rect(page.rect)
        except Exception:return "break"
        try:
            for item in list(self.widget_clipboard):
                _validate_field_name(item.get("field_name"),"Copied field name")
                _validate_widget_rect(item.get("rect"),page_rect,
                                      "Copied widget rectangle")
        except Exception as exc:
            self.var_status.set("Paste rejected: %s"%exc)
            return self._themed_message("Paste",str(exc),"error")
        before=self._document_state_snapshot(self.current_path)
        try:
            try:step_offset=15.0+10.0*int(self._paste_count or 0)
            except Exception:step_offset=15.0
            new_xrefs=[]
            for item in list(self.widget_clipboard):
                base=Rect(item["rect"])
                w,h=base.width,base.height
                rect=translate_rect_within_page(Rect(0,0,w,h),page_rect,base.x0+step_offset-page_rect.x0,base.y0+step_offset-page_rect.y0)
                # Rule: single-widget field -> new field; multi-widget field -> same field.
                live_count=int(item.get("sibling_count",1) or 1)
                try:src_xref=int(item.get("source_xref",-1))
                except Exception:src_xref=-1
                attach_src=None
                try:
                    field_owner(doc,src_xref,"T");attach_src=src_xref
                except Exception:
                    # Source gone (e.g. after cut): re-anchor by field name so a
                    # multi-widget field still pastes as a duplicated widget.
                    attach_src=None
                    try:
                        for pg in range(doc.page_count):
                            for w in list(doc.load_page(pg).widgets() or []):
                                if (w.field_name or "")==item["field_name"]:
                                    attach_src=int(w.xref);break
                            if attach_src is not None:break
                    except Exception:attach_src=None
                same_field=bool(live_count>1 and attach_src is not None)
                if same_field:name=item["field_name"];op="duplicate_same_field"
                else:name=self._next_duplicate_field_name(item["field_name"]);op="duplicate_new_field"
                spec={"operation":op,"page_index":self.page_index,"field_name":name,"field_type":item["field_type"],"rect":rect_tuple(rect),"value":item.get("value",""),"font":item.get("font","Helvetica"),"fontsize":item.get("fontsize",10.0),"text_color":list(item.get("text_color",[]) or []),"fill_color":list(item.get("fill_color",[]) or []),"border_color":list(item.get("border_color",[]) or []),"border_width":item.get("border_width",0),"line_style":item.get("line_style","Solid"),"align":item.get("align",0),"maxlen":int(item.get("maxlen",0) or 0),"choice_values":list(item.get("choice_values",[]) or []),"field_actions":dict(item.get("field_actions",{}) or {}),"source_page_index":self.page_index,"source_xref":int(attach_src if same_field else src_xref)}
                source_owner=None
                try:source_owner=field_owner(doc,spec["source_xref"],"T")
                except Exception:source_owner=None
                xref=self._add_widget_object(doc,self.page_index,spec)
                if same_field:
                    try:owner=self._attach_widget_to_existing_field(doc,spec["source_xref"],xref)
                    except Exception:
                        owner=field_owner(doc,xref,"T")
                        if source_owner is not None:self._copy_field_actions_to_new_owner(doc,source_owner,owner)
                        same_field=False
                else:
                    owner=field_owner(doc,xref,"T")
                    if source_owner is not None:
                        try:self._copy_field_actions_to_new_owner(doc,source_owner,owner)
                        except Exception:pass
                self._validate_duplicate_structure(doc,self.page_index,spec["source_xref"] if same_field else xref,xref,same_field)
                self._record_created_widget(spec,xref);new_xrefs.append(xref)
            del page
            self._paste_count=int(self._paste_count or 0)+1
            if new_xrefs:self.selected_xref=new_xrefs[-1];self.selected_xrefs=set(new_xrefs)
            self.load_page_records();self.render()
            after=self._document_state_snapshot(self.current_path)
            self.undo.append((self.current_path,"document_snapshot",before,after));self.redo=[]
            self.var_status.set("Pasted %d widget%s on page %d."%(len(new_xrefs),"" if len(new_xrefs)==1 else "s",self.page_index+1))
        except Exception as exc:
            self._restore_document_state(self.current_path,before)
            self._themed_message("Paste",str(exc),"error")
        return "break"
    def _paste_unified(self,event=None):
        """Ctrl+V pastes copied widgets first; otherwise falls back to PDF paths."""
        if self.movement_focus_blocked():return None
        if getattr(self,"widget_clipboard",None) and self.current_path:
            return self.paste_widgets_from_clipboard(event)
        return self._paste_file_paths(event)
    def move_field_widget_dialog(self):
        rec=self.selected_record()
        if rec is None:return self._themed_message("Move Field / Widget","Select a widget first.","error")
        t=DARK if self.var_dark.get() else LIGHT;result={"ok":False};dx=tk.StringVar(value="0");dy=tk.StringVar(value="0");scope=tk.StringVar(value="Selected widget only")
        dialog=tk.Toplevel(self);dialog.title("Move Field / Widget");dialog.transient(self);dialog.resizable(False,False);dialog.configure(bg=t["bg"])
        body=tk.Frame(dialog,bg=t["panel"],highlightbackground=t["border"],highlightthickness=1,padx=18,pady=14);body.pack(fill=tk.BOTH,expand=True,padx=8,pady=8)
        for row,(label,var) in enumerate((("Delta X (pt):",dx),("Delta Y (pt):",dy))):
            tk.Label(body,text=label,bg=t["panel"],fg=t["text"]).grid(row=row,column=0,sticky="w",padx=(0,8),pady=3);ttk.Entry(body,textvariable=var,width=18).grid(row=row,column=1,pady=3)
        tk.Label(body,text="Scope:",bg=t["panel"],fg=t["text"]).grid(row=2,column=0,sticky="w",padx=(0,8),pady=3)
        ttk.Combobox(body,textvariable=scope,values=("Selected widget only","All widgets in this field"),state="readonly",width=25).grid(row=2,column=1,pady=3)
        error=tk.StringVar();tk.Label(body,textvariable=error,bg=t["panel"],fg=t["changed"]).grid(row=3,column=0,columnspan=2,sticky="w")
        buttons=ttk.Frame(body);buttons.grid(row=4,column=0,columnspan=2,sticky="e",pady=(10,0))
        def apply_move():
            try:mx=float(dx.get());my=float(dy.get())
            except Exception:error.set("Enter valid numeric displacements.");return
            refs=[(rec.page_index,rec.xref)] if scope.get()=="Selected widget only" else self.linked_refs(rec)
            bucket=self.pending.setdefault(self.current_path,{});before={ref:dict(bucket.get(ref,{})) for ref in refs};model=self.build_form_model()
            for ref in refs:
                base=Rect(bucket.get(ref,{}).get("rect",model["widgets"].get(ref,{}).get("rect",rect_tuple(rec.rect))))
                page_rect=self.docs[self.current_path].load_page(ref[0]).rect
                moved=translate_rect_within_page(base,page_rect,mx,my);bucket.setdefault(ref,{})["rect"]=rect_tuple(moved)
            after={ref:dict(bucket.get(ref,{})) for ref in refs};self.undo.append((self.current_path,"linked_snapshot",before,after));self.redo=[];result["ok"]=True;dialog.destroy();self._refresh_visible_widgets(refs)
        ttk.Button(buttons,text="Cancel",command=dialog.destroy).pack(side=tk.RIGHT,padx=(6,0));ttk.Button(buttons,text="Move",style="Accent.TButton",command=apply_move).pack(side=tk.RIGHT)
        dialog.protocol("WM_DELETE_WINDOW",dialog.destroy);dialog.bind("<Escape>",lambda e:dialog.destroy());self._center_dialog(dialog);dialog.grab_set();self.wait_window(dialog)
    def move_widget_to_page(self,doc,source_page_idx,target_page_idx,widget_xref):
        """Move one existing widget annotation between page /Annots arrays."""
        source_page_idx=int(source_page_idx);target_page_idx=int(target_page_idx);widget_xref=int(widget_xref)
        if source_page_idx==target_page_idx:return Rect(doc.load_page(target_page_idx).rect)
        if target_page_idx<0 or target_page_idx>=doc.page_count:raise ValueError("Target page is outside the document.")
        rt,rv=key_value(doc,widget_xref,"Rect");import re
        nums=[float(x) for x in re.findall(r'[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?',str(rv))]
        old=Rect(nums[:4]) if len(nums)>=4 else Rect(20,20,170,44)
        target=Rect(doc.load_page(target_page_idx).rect)
        width=min(old.width,target.width);height=min(old.height,target.height)
        x0=max(target.x0,min(old.x0,target.x1-width));y0=max(target.y0,min(old.y0,target.y1-height))
        bounded=Rect(x0,y0,x0+width,y0+height)
        self._ensure_page_annotation(doc,source_page_idx,widget_xref,False)
        self._ensure_page_annotation(doc,target_page_idx,widget_xref,True)
        set_widget_rect_low_level(doc,doc.load_page(target_page_idx),widget_xref,bounded)
        doc.xref_set_key(widget_xref,"AP","null");mark_need_appearances(doc,True)
        if str(inherited_key(doc,widget_xref,"FT")[1]) in ("/Tx","/Ch"):generate_text_widget_appearance(doc,doc.load_page(target_page_idx),widget_xref)
        return bounded
    def move_selected_widget_to_page_dialog(self):
        rec=self.selected_record()
        if rec is None:return self._themed_message("Move to Page","Select a widget first.","error")
        if self.page_count<2:return self._themed_message("Move to Page","This PDF has only one page.","info")
        value=self._themed_float_dialog("Move to Page","Enter target page number (1 to %d):"%self.page_count,self.page_index+1,1,self.page_count)
        if value is None:return
        target=int(round(value))-1
        if target==self.page_index:return
        source=self.page_index;xref=int(rec.xref);doc=self.docs[self.current_path]
        try:
            bounded=self.move_widget_to_page(doc,source,target,xref)
            # Relocate pending changes to the widget's new page key.
            bucket=self.pending.setdefault(self.current_path,{})
            state=bucket.pop((source,xref),None)
            if state is not None:bucket[(target,xref)]=state
            self.widget_page_moves.setdefault(self.current_path,[]).append({"source_page_index":source,"target_page_index":target,"live_xref":xref})
            for spec in self.created_widgets.get(self.current_path,[]):
                if int(spec.get("live_xref",-1))==xref:spec["page_index"]=target;spec["rect"]=rect_tuple(bounded)
            self.linked_cache.pop(self.current_path,None);self.page_index=target;self.selected_xref=xref;self.render()
            self.var_status.set("Moved widget to page %d."%(target+1))
        except Exception as exc:self._themed_message("Move to Page",str(exc),"error")
    def _delete_key_event(self,event=None):
        widget=self.focus_get()
        try:cls=str(widget.winfo_class()) if widget is not None else ""
        except Exception:cls=""
        if cls in ("Entry","TEntry","Spinbox","TSpinbox","Combobox","TCombobox","Listbox","Text"):
            return None
        self.delete_selected_widget();return "break"
    def show_widget_context_menu(self,event):
        x,y=self.canvas_point(event);rec=self.hit_record(x,y)
        if not rec:return
        self.select_record(rec)
        try:self.widget_context_menu.tk_popup(event.x_root,event.y_root)
        finally:self.widget_context_menu.grab_release()
    def _document_state_snapshot(self,path):
        doc=self.docs[path]
        return {"pdf":doc.tobytes(garbage=0,deflate=False),
                "pending":copy.deepcopy(self.pending.get(path,{})),
                "created":copy.deepcopy(self.created_widgets.get(path,[])),
                "deleted":copy.deepcopy(self.deleted_widgets.get(path,[])),
                "moves":copy.deepcopy(self.widget_page_moves.get(path,[])),
                "calculation_repair":path in self.calculation_repair_paths,
                "page":self.page_index,"selected":self.selected_xref}
    def _restore_document_state(self,path,state):
        old=self.docs.get(path)
        try:
            if old:old.close()
        except Exception:pass
        self._forget_path_state(path)
        self.docs[path]=open_pdf(stream=state["pdf"],filetype="pdf")
        self.pending[path]=copy.deepcopy(state["pending"])
        self.created_widgets[path]=copy.deepcopy(state["created"])
        self.deleted_widgets[path]=copy.deepcopy(state["deleted"])
        self.widget_page_moves[path]=copy.deepcopy(state["moves"])
        if state.get("calculation_repair"):self.calculation_repair_paths.add(path)
        else:self.calculation_repair_paths.discard(path)
        self.linked_cache.pop(path,None)
        if path==self.current_path:
            self.page_count=self.docs[path].page_count
            self.page_index=max(0,min(self.page_count-1,int(state.get("page",0))))
            self.selected_xref=state.get("selected")
            self.load_page_records();self.render()
    def _delete_widget_structure(self,doc,page_index,widget_xref):
        widget_xref=int(widget_xref);page_index=int(page_index)
        owner=field_owner(doc,widget_xref,"T")
        parent_type,parent_value=key_value(doc,widget_xref,"Parent")
        parent_xref=None
        if parent_type=="xref":
            try:parent_xref=int(str(parent_value).split()[0])
            except Exception:parent_xref=None
        self._ensure_page_annotation(doc,page_index,widget_xref,False)
        if owner!=widget_xref:
            kids=[x for x in self._array_xrefs(doc,owner,"Kids") if x!=widget_xref]
            self._write_xref_array(doc,owner,"Kids",kids)
            if not kids:self._ensure_acroform_root(doc,owner,False)
        else:self._ensure_acroform_root(doc,owner,False)
        doc.xref_set_key(widget_xref,"Parent","null")
        doc.xref_set_key(widget_xref,"P","null")
        doc.xref_set_key(widget_xref,"AP","null")
        # A deleted calculated owner must not stay in /AcroForm /CO:
        # stale /CO used to fail validation late, after temp/report
        # files were written.  Remove it now, at deletion time.
        owner_gone=(owner==widget_xref) or not self._array_xrefs(doc,owner,"Kids")
        # A parent field root whose only Kid was deleted must not
        # stay orphaned in /Fields (delete-all output then carries
        # a null-named field root that other readers choke on).
        parent_gone=False
        if parent_xref and parent_xref not in (owner,widget_xref):
            parent_kids=[x for x in self._array_xrefs(doc,parent_xref,"Kids")
                         if x!=widget_xref]
            self._write_xref_array(doc,parent_xref,"Kids",parent_kids)
            if not parent_kids:
                parent_gone=True
                self._ensure_acroform_root(doc,parent_xref,False)
        if owner_gone or parent_gone:
            acro=doc_acroform_xref(doc)
            if acro:
                refs=[x for x in self._array_xrefs(doc,acro,"CO")
                      if x not in (owner,widget_xref,parent_xref)]
                self._write_xref_array(doc,acro,"CO",refs)
        self.linked_cache.clear()
    def delete_selected_widget(self):
        rec=self.selected_record()
        if rec is None:return self._themed_message("Delete Field/Widget","Select a widget first.","error")
        if not self._themed_confirm("Delete Field/Widget","Delete widget '%s' from page %d?"%(rec.name,rec.page_index+1)):return
        path=self.current_path;before=self._document_state_snapshot(path)
        try:
            # A newly created widget can be omitted from output replay entirely.
            created=self.created_widgets.get(path,[])
            was_created=any(int(item.get("live_xref",-1))==int(rec.xref) for item in created)
            if was_created:self.created_widgets[path]=[item for item in created if int(item.get("live_xref",-1))!=int(rec.xref)]
            else:self.deleted_widgets.setdefault(path,[]).append({"page_index":rec.page_index,"xref":int(rec.xref)})
            self._delete_widget_structure(self.docs[path],rec.page_index,rec.xref)
            self.pending.get(path,{}).pop((rec.page_index,rec.xref),None)
            self.widget_page_moves[path]=[m for m in self.widget_page_moves.get(path,[]) if int(m.get("live_xref",-1))!=int(rec.xref)]
            self.selected_xref=None;self.load_page_records();self.render()
            after=self._document_state_snapshot(path)
            self.undo.append((path,"document_snapshot",before,after));self.redo=[]
            self.var_status.set("Deleted widget '%s'."%rec.name)
        except Exception as exc:
            self._restore_document_state(path,before);self._themed_message("Delete Field/Widget",str(exc),"error")
    def _calculation_report_text(self,report):
        names={item["owner"]:item["name"] for item in report.get("calculated",[])}
        lines=["Calculation-order audit",""]
        lines.append("Calculated logical fields: %d"%len(report.get("calculated",[])))
        lines.append("/CO entries before: %d"%len(report.get("co_before",[])))
        lines.append("/CO entries after repair plan: %d"%len(report.get("co_after",[])))
        def show(label,refs):
            if not refs:return
            lines.append("");lines.append(label+":")
            for ref in refs:
                if isinstance(ref,str):lines.append("  - "+ref)
                else:lines.append("  - %s (xref %s)"%(names.get(ref,"unknown field"),ref))
        show("Missing from calculation order",report.get("missing",[]))
        show("Duplicate calculation-order references",report.get("duplicates",[]))
        show("Stale /CO references without Calculate script",report.get("stale",[]))
        show("Invalid /CO references",report.get("invalid",[]))
        promoted=report.get("promoted",[])
        if promoted:
            lines.append("");lines.append("Child Calculate actions promoted to logical owner:")
            for item in promoted:lines.append("  - %s: child xref %d -> owner xref %d"%(item.get("name",""),item["child"],item["owner"]))
        if report.get("recalculated"):
            show("Fields recalculated now",report["recalculated"])
        if report.get("unsupported"):
            lines.append("");lines.append("Unsupported scripts preserved for Acrobat:")
            for name in report["unsupported"]:lines.append("  - "+str(name))
        healthy=not any(report.get(k) for k in ("missing","duplicates","stale","invalid"))
        if healthy:lines.extend(["","Result: All fields with Calculate scripts are registered exactly once in /AcroForm /CO."])
        else:lines.extend(["","Result: Repair is recommended before output."])
        return "\n".join(lines)
    def _js_template_names(self):
        return ["Copy a field value","Copy with a text prefix","Multiply by a factor",
                "Sum of fields","Average of fields","Subtract (A minus B)","Percentage (A / B x 100)"]
    def _field_name_list(self):
        try:
            owners=all_field_owners(self.docs[self.current_path])
            return sorted(n for n in owners if n and not n.startswith("(unnamed"))
        except Exception:
            return []
    def open_javascript_helper(self):
        """Guided builder for common Calculate scripts. Plain text editing in the
        JavaScript/Actions tab stays fully available; this only composes text."""
        if not self.current_path:
            return self._themed_message("JavaScript Helper","Open a PDF first.","error")
        rec=self.selected_record()
        if rec is None:
            return self._themed_message(
                "JavaScript Helper",
                "Select a widget first. Without a target field the "
                "script would be inserted nowhere and lost.","error")
        t=DARK if self.var_dark.get() else LIGHT
        dlg=tk.Toplevel(self); dlg.title("JavaScript Helper"); dlg.transient(self)
        dlg.configure(bg=t["bg"]); dlg.geometry("560x560")
        body=tk.Frame(dlg,bg=t["panel"],highlightbackground=t["border"],highlightthickness=1,
                      padx=14,pady=12); body.pack(fill=tk.BOTH,expand=True,padx=8,pady=8)
        body.columnconfigure(1,weight=1); body.rowconfigure(2,weight=1)
        target_name=rec.name if rec else ""
        ttk.Label(body,text="Target field:").grid(row=0,column=0,sticky="w",pady=3)
        ttk.Label(body,text=target_name or "(select a widget first)",style="Muted.TLabel").grid(row=0,column=1,sticky="w",pady=3)
        ttk.Label(body,text="Template:").grid(row=1,column=0,sticky="w",pady=3)
        template=tk.StringVar(value=self._js_template_names()[2])
        tc=ttk.Combobox(body,textvariable=template,state="readonly",values=self._js_template_names(),width=34)
        tc.grid(row=1,column=1,sticky="ew",pady=3)
        ttk.Label(body,text="Source fields\n(Ctrl+click):").grid(row=2,column=0,sticky="nw",pady=3)
        src=tk.Listbox(body,selectmode=tk.EXTENDED,height=9,exportselection=False,
                       bg=t["entry"],fg=t["text"],selectbackground=t["accent"],
                       selectforeground=t["accent_text"],highlightbackground=t["border"])
        src.grid(row=2,column=1,sticky="nsew",pady=3)
        for n in self._field_name_list(): src.insert(tk.END,n)
        opts=tk.Frame(body,bg=t["panel"]); opts.grid(row=3,column=0,columnspan=2,sticky="ew",pady=(6,0))
        factor=tk.StringVar(value="2")
        prefix=tk.StringVar(value="")
        fk=ttk.Label(opts,text="Factor:"); fe=ttk.Entry(opts,textvariable=factor,width=10)
        pk=ttk.Label(opts,text="Prefix text:"); pe=ttk.Entry(opts,textvariable=prefix,width=16)
        fk.pack(side=tk.LEFT,padx=(0,4)); fe.pack(side=tk.LEFT,padx=(0,14))
        pk.pack(side=tk.LEFT,padx=(0,4)); pe.pack(side=tk.LEFT)
        preview=tk.Text(body,height=7,width=64,wrap=tk.WORD,bg=t["entry"],fg=t["text"],
                        insertbackground=t["text"],highlightbackground=t["border"])
        preview.grid(row=4,column=0,columnspan=2,sticky="ew",pady=(10,4))

        def q(name): return 'this.getField("%s").value'%str(name).replace('"','\\"')
        def num(expr): return "AFMakeNumber(%s)"%expr
        def build(*_):
            sel=[src.get(i) for i in src.curselection()]
            tpl=template.get(); out=""
            try:
                if tpl=="Copy a field value":
                    if len(sel)>=1: out='event.value = %s;'%q(sel[0])
                elif tpl=="Copy with a text prefix":
                    if len(sel)>=1:
                        pfx=prefix.get().replace('"','\\"')
                        out=('var v = %s;\nevent.value = "%s" + v;'
                             %(q(sel[0]),pfx))
                elif tpl=="Multiply by a factor":
                    if len(sel)>=1:
                        f=float(factor.get() or 1)
                        out='/** BVCALC %s*%g EVCALC **/'%(sel[0],f)+\
                            'event.value = %s * %g'%(num(q(sel[0])),f)
                elif tpl=="Sum of fields":
                    if sel: out="event.value = "+" + ".join(num(q(n)) for n in sel)
                elif tpl=="Average of fields":
                    if sel:
                        s=" + ".join(num(q(n)) for n in sel)
                        out="event.value = (%s) / %d"%(s,len(sel))
                elif tpl=="Subtract (A minus B)":
                    if len(sel)>=2:
                        out="event.value = %s - %s"%(num(q(sel[0])),num(q(sel[1])))
                elif tpl=="Percentage (A / B x 100)":
                    if len(sel)>=2:
                        out=("event.value = (%s) / (%s) * 100"
                             %(num(q(sel[0])),num(q(sel[1]))))
            except Exception as exc:
                out="// helper error: %s"%exc
            preview.delete("1.0",tk.END)
            if not sel:
                preview.insert("1.0","// select one or more source fields above.")
            elif out.startswith("//"):
                preview.insert("1.0",out)
            elif not out.endswith(";"):
                preview.insert("1.0",out+";")
            else:
                preview.insert("1.0",out)

        def insert():
            if self.selected_record() is None:
                return self._themed_message("JavaScript Helper","Select a widget first; nothing was inserted.","error")
            text=preview.get("1.0",tk.END).strip()
            if not text or text.startswith("//"):
                return self._themed_message("JavaScript Helper","Nothing to insert.","warning")
            self.action_text_widget.delete("1.0",tk.END)
            self.action_text_widget.insert("1.0",text)
            self.schedule_action_update()
            self._themed_message("JavaScript Helper","Inserted into the JavaScript editor for '%s'.\nIt will be applied with your other pending changes."%(self.var_action_event.get()),"info")

        for w in (tc,factor,prefix):
            w.bind("<KeyRelease>",build,add="+")
        tc.bind("<<ComboboxSelected>>",lambda e:(self._sync_factor_state(factor,fe,prefix,pe,template),build(e)),add="+")
        src.bind("<<ListboxSelect>>",build,add="+")
        btns=ttk.Frame(body); btns.grid(row=5,column=0,columnspan=2,sticky="e",pady=(6,0))
        ttk.Button(btns,text="Close",command=dlg.destroy).pack(side=tk.RIGHT,padx=(6,0))
        ttk.Button(btns,text="Insert into editor",style="Accent.TButton",command=insert).pack(side=tk.RIGHT)
        def _sync_factor_state(fvar,fe_,pvar,pe_,tvar):
            tpl=tvar.get(); fvar.set("100" if tpl.startswith("Percentage") else fvar.get())
            fe_.configure(state="normal" if tpl=="Multiply by a factor" else "disabled")
            pe_.configure(state="normal" if tpl=="Copy with a text prefix" else "disabled")
        self._sync_factor_state(factor,fe,prefix,pe,template)
        self._center_dialog(dlg); dlg.grab_set(); dlg.focus_set()
        build()
    def check_repair_calculations_dialog(self):
        if not self.current_path:return self._themed_message("Check and Repair Calculations","Open a PDF first.","error")
        self.flush_pending_editor_changes()
        path=self.current_path;doc=self.docs[path]
        report=check_and_repair_calculation_order(doc,repair=False,recalculate=False)
        text=self._calculation_report_text(report)
        needs=any(report.get(k) for k in ("missing","duplicates","stale","invalid"))
        if not needs:
            return self._themed_message("Calculation Check",text,"info")
        if not self._themed_confirm("Calculation Check",text+"\n\nRepair the calculation order and recalculate supported fields now?"):
            return
        before=self._document_state_snapshot(path)
        try:
            repaired=check_and_repair_calculation_order(doc,repair=True,recalculate=True)
            self.calculation_repair_paths.add(path)
            self.linked_cache.pop(path,None);self.load_page_records();self.render()
            after=self._document_state_snapshot(path)
            self.undo.append((path,"document_snapshot",before,after));self.redo=[]
            self._themed_message("Calculation Repair",self._calculation_report_text(repaired),"info")
        except Exception as exc:
            self._restore_document_state(path,before)
            self._themed_message("Calculation Repair",str(exc),"error")
    def add_files(self):
        paths=filedialog.askopenfilenames(title="Select PDF forms",filetypes=[("PDF files","*.pdf"),("All files","*")])
        self.add_pdf_paths(paths)
    def add_pdf_paths(self,paths):
        """Open PDFs from a dialog or a drag-and-drop drop.

        Duplicates, missing/corrupt/password/zero-page files are
        counted distinctly and named; a zero-page PDF is not added
        (it could only produce a skipped-empty output).
        """
        existing=set(self.files);added=[];failed=[];duplicates=0;zero_page=[]
        if not paths:
            self.var_status.set("No PDFs were selected; nothing was added.")
            return added
        for path in paths or []:
            p=os.path.abspath(path)
            if p in existing:
                duplicates+=1;continue
            try:
                if not os.path.isfile(p):raise ValueError("file does not exist")
                d=open_pdf(p)
                if d.needs_pass:raise ValueError("password protected")
                if d.page_count<1:
                    zero_page.append(p)
                    try:d.close()
                    except Exception:pass
                    continue
                repair_missing_short_field_calculations(d)
                self.docs[p]=d;self.files.append(p);existing.add(p)
                self.file_list.insert(tk.END,os.path.basename(p));added.append(p)
                try:
                    st=os.stat(p)
                    if not hasattr(self,"_input_fingerprints"):self._input_fingerprints={}
                    self._input_fingerprints[p]=(st.st_mtime_ns,st.st_size)
                except Exception:pass
            except Exception as exc:
                failed.append((p,str(exc)))
        problems=[]
        if duplicates:problems.append("%d duplicate(s) skipped"%duplicates)
        if zero_page:problems.append(
            "%d zero-page PDF(s) not added: %s"
            %(len(zero_page),", ".join(os.path.basename(p) for p in zero_page)))
        if failed:problems.append(
            "%d failed: %s"%(len(failed),"; ".join(
                "%s (%s)"%(os.path.basename(p),e) for p,e in failed)))
        if added:
            self.var_status.set(
                "Added %d PDF%s%s."%(len(added),"" if len(added)==1 else "s",
                "" if not problems else "; "+", ".join(problems)))
            idx=len(self.files)-1
            self.file_list.selection_clear(0,tk.END);self.file_list.selection_set(idx);self.file_list.see(idx)
            self.choose_pdf()
            if failed or zero_page:
                # Failures are named in a dialog, not only in the
                # status line that the next action overwrites.
                self._themed_message(
                    "Some PDFs were not added",
                    "Added %d PDF(s).\n\nNot added:\n- %s"
                    %(len(added),"\n- ".join(problems)),"warning")
        else:
            self.var_status.set(
                "No PDFs added. "+("; ".join(problems) if problems else ""))
            if problems:
                self._themed_message(
                    "No PDFs added",
                    "Nothing was added:\n- "+"\n- ".join(problems),"warning")
        return added
    def first_page(self):
        if self.current_path and self.page_index!=0:self.page_index=0;self.selected_xref=None;self.render()
    def last_page(self):
        if self.current_path and self.page_index!=self.page_count-1:self.page_index=self.page_count-1;self.selected_xref=None;self.render()
    def _forget_path_state(self,path):
        """Drop every editor-side trace (edits, undo, live mutations) of one PDF."""
        self.pending.pop(path,None);self.created_widgets.pop(path,None);self.deleted_widgets.pop(path,None)
        self.widget_page_moves.pop(path,None)
        try:self.page_memory.pop(path,None)
        except Exception:pass
        try:self.calculation_repair_paths.discard(path)
        except Exception:pass
        self.linked_cache.pop(path,None);self._live_value_original.pop(path,None)
        if hasattr(self,"_input_fingerprints"):self._input_fingerprints.pop(path,None)
        for key in [k for k in list(self._preview_snapshots) if k[0]==path]:self._preview_snapshots.pop(key,None)
        self.undo=[item for item in self.undo if not item or item[0]!=path]
        self.redo=[item for item in self.redo if not item or item[0]!=path]
    def remove_selected(self):
        sels=list(self.file_list.curselection())
        if not sels:
            self.var_status.set("Select a PDF in the list before removing it.")
            return
        for i in reversed(sels):
            p=self.files.pop(i); self.file_list.delete(i)
            try:self.docs.pop(p).close()
            except Exception:pass
            self._forget_path_state(p)
        self.current_path=None; self.canvas.delete("all"); self.field_list.delete(0,tk.END); self.var_page_total.set("/ 0")
        if self.files:self.file_list.selection_set(0);self.choose_pdf()
    def clear(self):
        if not self.files:
            self.var_status.set("Nothing to clear: no PDFs are loaded.")
            return
        for d in self.docs.values():
            try:d.close()
            except Exception:pass
        for p in list(self.files):self._forget_path_state(p)
        self.files=[];self.docs={};self.current_path=None;self.selected_xref=None
        self.file_list.delete(0,tk.END);self.field_list.delete(0,tk.END);self.canvas.delete("all");self.var_page_total.set("/ 0")
    def choose_pdf(self,event=None):
        s=self.file_list.curselection()
        if not s:return
        if self.current_path is not None:
            try:self.page_memory[self.current_path]=int(self.page_index)
            except Exception:pass
        self.current_path=self.files[s[0]];self.page_count=self.docs[self.current_path].page_count
        try:restored=int(self.page_memory.get(self.current_path,0))
        except Exception:restored=0
        self.page_index=max(0,min(self.page_count-1,restored));self.var_page.set(str(self.page_index+1));self.var_page_total.set("/ %d"%self.page_count);self.selected_xref=None;self.selected_xrefs=set();self.render()
    def page(self): return self.docs[self.current_path].load_page(self.page_index) if self.current_path else None
    def build_form_model(self,path=None):
        """Build a temporary JSON-compatible AcroForm model.
        The model separates logical field data from page-widget data. It is not
        saved to disk; it is used to keep mappings correct while editing.
        """
        path=path or self.current_path
        if not path:return {"groups":{},"widgets":{},"raw_fields":[]}
        cached=self.linked_cache.get(path)
        if cached:return cached
        doc=self.docs.get(path);groups={};widgets={};raw_fields=[]
        if doc:
            acro=doc_acroform_xref(doc)
            if acro:
                raw_fields.append({"acroform_xref":acro,"fields":key_value(doc,acro,"Fields"),"co":key_value(doc,acro,"CO")})
            for pg in range(doc.page_count):
                page=doc.load_page(pg)
                for widget in list(page.widgets() or []):
                    x=int(widget.xref);name=widget.field_name or "(unnamed)"
                    name_owner=field_owner(doc,x,"T")
                    value_owner=field_owner(doc,x,"V") if key_value(doc,x,"V")[0]!="null" or inherited_key(doc,x,"V")[2] else name_owner
                    align_owner=field_owner(doc,x,"Q") if inherited_key(doc,x,"Q")[2] else name_owner
                    parent=key_value(doc,x,"Parent")
                    gid="field:%d"%name_owner
                    wrec={"page_index":pg,"widget_xref":x,"field_name":name,"group_id":gid,
                          "name_owner_xref":name_owner,"value_owner_xref":value_owner,"align_owner_xref":align_owner,
                          "parent":parent,"rect":rect_tuple(widget.rect),
                          "direct_T":key_value(doc,x,"T"),"direct_V":key_value(doc,x,"V"),
                          "direct_DA":key_value(doc,x,"DA"),"direct_MK_BG":key_value(doc,x,"MK/BG"),
                          "direct_MK_BC":key_value(doc,x,"MK/BC"),"direct_AP":key_value(doc,x,"AP")}
                    widgets[(pg,x)]=wrec
                    g=groups.setdefault(gid,{"group_id":gid,"name_owner_xref":name_owner,"field_name":name,
                                             "value_owner_xref":value_owner,"align_owner_xref":align_owner,
                                             "widgets":[],"widget_count":0})
                    g["widgets"].append((pg,x));g["widget_count"]=len(g["widgets"])
        model={"groups":groups,"widgets":widgets,"raw_fields":raw_fields}
        self.linked_cache[path]=model;return model
    def logical_group(self,rec):
        model=self.build_form_model();doc=self.docs[self.current_path]
        owner=field_owner(doc,rec.xref,"T")
        return model["groups"].get("field:%d"%owner,{"widgets":[(rec.page_index,rec.xref)]})
    def linked_refs(self,rec):return list(self.logical_group(rec)["widgets"])
    def set_linked_pending(self,rec,values,dirty_keys=None,push_undo=True):
        """Distribute pending changes and return every touched widget reference."""
        dirty=set(dirty_keys or values.keys());bucket=self.pending.setdefault(self.current_path,{})
        logical_keys=set(("type","value","flags","maxlen","actions"));widget_keys=set(("font","fontsize","align","text_color","fill_color","border_color","border_width","line_style"))
        touched=set()
        for key in dirty:
            if key=="name":
                targets=[(rec.page_index,rec.xref)]
            elif key in logical_keys:
                targets=self.linked_refs(rec)
            elif key in widget_keys or key in ("x","y","w","h"):
                targets=self.target_refs_for_property(rec,key)
            else:continue
            touched.update(targets)
        before={ref:dict(bucket.get(ref,{})) for ref in touched}
        for key in dirty:
            if key=="name":
                targets=[(rec.page_index,rec.xref)]
            elif key in logical_keys:
                for ref in self.linked_refs(rec):bucket.setdefault(ref,{})[key]=values[key]
            elif key in widget_keys:
                for ref in self.target_refs_for_property(rec,key):bucket.setdefault(ref,{})[key]=values[key]
            elif key in ("x","y","w","h"):
                nr=Rect(values["rect"])
                for ref in self.target_refs_for_property(rec,key):
                    model=self.build_form_model();old=model["widgets"].get(ref,{}).get("rect")
                    base=Rect(bucket.get(ref,{}).get("rect",old or values["rect"]))
                    if key=="x":base=Rect(base.x0+(nr.x0-base.x0),base.y0,base.x1+(nr.x0-base.x0),base.y1)
                    elif key=="y":base=Rect(base.x0,base.y0+(nr.y0-base.y0),base.x1,base.y1+(nr.y0-base.y0))
                    elif key=="w":base.x1=base.x0+nr.width
                    elif key=="h":base.y1=base.y0+nr.height
                    bucket.setdefault(ref,{})["rect"]=rect_tuple(base)
        after={ref:dict(bucket.get(ref,{})) for ref in touched}
        if push_undo and before!=after:self.undo.append((self.current_path,"linked_snapshot",before,after));self.redo=[]
        return touched
    def compatible_widget_refs(self,rec,property_key):
        """Return widgets with the same effective PDF field type as the selected widget."""
        doc=self.docs[self.current_path];refs=[]
        source_type=str(inherited_key(doc,rec.xref,"FT")[1])
        for pg in range(doc.page_count):
            for widget in list(doc.load_page(pg).widgets() or []):
                field_type=str(inherited_key(doc,widget.xref,"FT")[1])
                if field_type!=source_type:continue
                refs.append((pg,int(widget.xref)))
        return refs
    def update_scope_choices(self,rec):
        """Update scope choices: 'This widget' becomes 'All selected widgets' when multi-selecting."""
        widget_count=len(self.linked_refs(rec))
        multi=len(self.selected_xrefs)>1
        first="All selected widgets" if multi else "This widget"
        values=(first,)+self.scope_values[1:]  # replace first entry only
        if widget_count<=1:values=(first,"All compatible widgets in this PDF")
        for key,combo in self.scope_widgets.items():
            if key in ("x","y"):
                combo.configure(values=("This widget",),state="disabled")
                self.scope_vars[key].set("This widget")
                continue
            combo.configure(values=values,state="readonly")
            old=self.scope_vars[key].get()
            if old==("This widget" if not multi else "All selected widgets"):
                self.scope_vars[key].set(first)
            elif old not in values:
                self.scope_vars[key].set(first)
    def target_refs_for_property(self,rec,key):
        scope=self.scope_vars.get(key).get() if key in self.scope_vars else "This widget"
        if key in ("x","y") or scope=="This widget":return [(rec.page_index,rec.xref)]
        if scope=="All selected widgets":return [(r.page_index,r.xref) for r in self.current_records if r.xref in self.selected_xrefs]
        if scope=="All widgets in this field" and len(self.linked_refs(rec))>1:return self.linked_refs(rec)
        return self.compatible_widget_refs(rec,key)
    def select_sibling_widget(self,direction):
        rec=self.selected_record()
        if not rec:return
        refs=self.linked_refs(rec);current=(rec.page_index,rec.xref)
        try:i=refs.index(current)
        except ValueError:i=0
        pg,x=refs[(i+direction)%len(refs)];self.page_index=pg;self.selected_xref=x;self.render()
        for r in self.current_records:
            if r.xref==x:self.select_record(r);break
    def _restore_live_state(self,path,refs=None):
        """Revert in-document preview mutations (DA/Q/MK/AP and live /V values).

        Pending edits alone do not describe everything the editor wrote directly
        into the open document, so Reset restores those mutations as well.
        Returns the set of widget refs whose live state changed.
        """
        doc=self.docs.get(path)
        if doc is None:return set()
        touched=set()
        for key in [k for k in list(self._preview_snapshots) if k[0]==path]:
            self._restore_preview_snapshot(path,key[1],key[2])
            touched.add((key[1],key[2]))
        owners=set()
        for pg,x in (refs if refs is not None else list(touched)):
            try:owners.add(field_owner(doc,x,"T"))
            except Exception:continue
        originals=self._live_value_original.pop(path,{})
        for owner,(typ,val) in originals.items():
            if refs is not None and owner not in owners:
                self._live_value_original.setdefault(path,{})[owner]=(typ,val);continue
            try:
                if typ in ("null","none"):doc.xref_set_key(int(owner),"V","null")
                elif typ=="string":doc.xref_set_key(int(owner),"V",pdf_string(pdf_text(val)))
                else:doc.xref_set_key(int(owner),"V",str(val))
                regenerate_text_appearances(doc,owner_xrefs=[int(owner)])
                touched.add(owner)
            except Exception:pass
        self.linked_cache.pop(path,None)
        return touched
    def reset_widget(self):
        rec=self.selected_record()
        if not rec:return
        self._restore_live_state(self.current_path,refs=[(rec.page_index,rec.xref)])
        self.pending.get(self.current_path,{}).pop((rec.page_index,rec.xref),None)
        self.undo=[item for item in self.undo if not(len(item)==6 and item[0]==self.current_path and item[1]==rec.page_index and item[2]==rec.xref)]
        self.render()
    def modified_record(self,rec):
        change=self.pending.get(self.current_path,{}).get((rec.page_index,rec.xref),{})
        for k,v in change.items():
            if k=="rect":rec.rect=Rect(v)
            elif k=="actions":rec.actions.update(v)
            elif hasattr(rec,k):setattr(rec,k,v)
        return rec

    def _pending_change_for(self,rec):
        return dict(self.pending.get(self.current_path,{}).get((rec.page_index,rec.xref),{}))

    def _tk_font_for_preview(self,face,size_pt):
        face=str(face or "Helvetica")
        lower=face.lower();styles=[]
        if "bold" in lower:styles.append("bold")
        if "italic" in lower or "oblique" in lower:styles.append("italic")
        family=face
        for token in (" Bold Italic"," Bold Oblique"," Bold"," Italic"," Oblique","-BoldItalic","-BoldOblique","-Bold","-Italic","-Oblique"):
            family=family.replace(token,"")
        px=max(6,int(round(float(size_pt or 10)*float(self.scale or 1.0))))
        return (family or self.ui_font(),px," ".join(styles) or "normal")

    def _draw_widget_preview(self,rec):
        """Draw or replace one PDF-like live widget preview on the canvas."""
        tag="xref_%d"%rec.xref
        self.canvas.delete(tag)
        t=DARK if self.var_dark.get() else LIGHT
        change=self._pending_change_for(rec)
        preview_keys=set(("value","font","fontsize","align","text_color","fill_color","border_color","border_width","line_style","rect"))
        active=True  # Widget appearances are drawn only by the Canvas; page pixmap excludes annotations.
        r=rec.rect;z=self.scale
        x0,y0,x1,y1=r.x0*z,r.y0*z,r.x1*z,r.y1*z
        status=t["changed"] if change else t["field"]
        if active:
            fill=pdf_color_to_hex(rec.fill_color) or ""
            border=pdf_color_to_hex(rec.border_color) or status
            text_color=pdf_color_to_hex(rec.text_color) or "#000000"
            bw=max(1,int(round(max(0.0,float(rec.border_width or 0))*z)))
            dash=(4,3) if rec.line_style=="Dashed" else None
            self.canvas.create_rectangle(x0,y0,x1,y1,fill=fill,outline=border,width=bw,dash=dash,tags=("field",tag,"preview_box"))
            align=max(0,min(2,int(rec.align or 0)));pad=max(2,2*z)
            if align==1:tx=(x0+x1)/2.0;anchor="center";justify=tk.CENTER
            elif align==2:tx=x1-pad;anchor="e";justify=tk.RIGHT
            else:tx=x0+pad;anchor="w";justify=tk.LEFT
            ty=(y0+y1)/2.0
            self.canvas.create_text(tx,ty,text=str(rec.value or ""),anchor=anchor,justify=justify,fill=text_color,font=self._tk_font_for_preview(rec.font,rec.fontsize),width=max(1,int(x1-x0-2*pad)),tags=("field",tag,"preview_text"))
        self.canvas.create_rectangle(x0,y0,x1,y1,fill="",outline=status,width=2,tags=("field",tag,"status_box"))
        self.canvas.create_text(x0+3,y0-2,text=rec.name,anchor="sw",fill=status,font=(self.ui_font(),8),tags=("field",tag,"field_label"))

    def _fresh_record_for_ref(self,ref):
        pg,x=ref
        if pg!=self.page_index:return None
        doc=self.docs[self.current_path];page=doc.load_page(pg)
        for widget in list(page.widgets() or []):
            if int(widget.xref)==int(x):return self.modified_record(FieldRecord(pg,widget,doc))
        return None

    def _refresh_visible_widgets(self,refs=None):
        refs=set(refs or [(r.page_index,r.xref) for r in self.current_records])
        for i,old in enumerate(list(self.current_records)):
            ref=(old.page_index,old.xref)
            if ref not in refs:continue
            fresh=self._fresh_record_for_ref(ref)
            if fresh is None:continue
            self.current_records[i]=fresh
            self._draw_widget_preview(fresh)
        self.draw_selection();self.canvas.update_idletasks()

    def _materialize_live_field_value(self,rec,value):
        """Write a live field value and regenerate every sibling appearance.

        The pending dictionary remains the authoritative edit history, while
        this in-memory mutation makes reopening another page or rescanning the
        current page show the same value for every Kid immediately.
        """
        doc=self.docs[self.current_path]
        owner=field_owner(doc,rec.xref,"T")
        if not field_accepts_text_value(doc,rec.xref):
            # Button/signature values are viewer-managed names; preview must not touch /V.
            return owner,set(),[]
        remember_original_value(doc,self.current_path,owner,self._live_value_original)
        set_live_value(doc,owner,str(value))
        made=regenerate_text_appearances(doc,owner_xrefs=[owner])
        self.linked_cache.pop(self.current_path,None)
        refs=set()
        for pg in range(doc.page_count):
            page=doc.load_page(pg)
            for widget in list(page.widgets() or []):
                if field_owner(doc,widget.xref,"T")==owner:refs.add((pg,int(widget.xref)))
            del page
        return owner,refs,made
    def _live_recalculate_pending(self):
        """Evaluate supported /CO calculations against PDF values plus pending edits."""
        import re
        if not self.current_path:return set()
        doc=self.docs[self.current_path];model=self.build_form_model();bucket=self.pending.setdefault(self.current_path,{})
        owners=all_field_owners(doc);owner_to_name={v:k for k,v in owners.items()};owner_refs={}
        for group in model.get("groups",{}).values():owner_refs[int(group["name_owner_xref"])]=list(group.get("widgets",[]))
        values={}
        for name,owner in owners.items():
            pending_value=None
            for ref in owner_refs.get(owner,[]):
                if "value" in bucket.get(ref,{}):pending_value=bucket[ref]["value"];break
            if pending_value is None:
                typ,val,_=inherited_key(doc,owner,"V");pending_value=pdf_text(val) if typ not in ("null","none") else ""
            values[name]=str(pending_value)
        acro=doc_acroform_xref(doc);order=[]
        if acro:
            typ,co=key_value(doc,acro,"CO")
            if typ=="array":order=[int(x) for x in re.findall(r'(\d+)\s+0\s+R',str(co))]
        for owner in owners.values():
            if owner not in order:order.append(owner)
        touched=set();before={}
        def getv(name):return values.get(name,"")
        for owner in order:
            name=owner_to_name.get(owner)
            if not name:continue
            script=""
            refs=owner_refs.get(owner,[])
            for ref in refs:
                actions=bucket.get(ref,{}).get("actions",{})
                if "Calculate" in actions:script=actions["Calculate"];break
            if not script:script=extract_js(doc,owner,"C")
            if not script:continue
            supported,result=evaluate_calculation_script(script,getv)
            if not supported:continue
            result=str(result)
            if values.get(name,"")==result:continue
            values[name]=result
            remember_original_value(doc,self.current_path,owner,self._live_value_original)
            set_live_value(doc,owner,result)
            regenerate_text_appearances(doc,owner_xrefs=[owner])
            for ref in refs:
                if ref not in before:before[ref]=dict(bucket.get(ref,{}))
                bucket.setdefault(ref,{})["value"]=result;touched.add(ref)
        if touched:
            after={ref:dict(bucket.get(ref,{})) for ref in touched}
            self.undo.append((self.current_path,"linked_snapshot",before,after));self.redo=[]
        return touched
    def render(self):
        if not self.current_path:return
        try:self.page_memory[self.current_path]=int(self.page_index)
        except Exception:pass
        page=self.page(); zoom=max(ZOOM_MIN,min(ZOOM_MAX,float(self.var_zoom.get() or 1)))
        pix=page.get_pixmap(matrix=Matrix(zoom,zoom),alpha=False,annots=False)
        data=pix.tobytes("png"); self.image=tk.PhotoImage(master=self,data=data)
        self.canvas.delete("all"); self.canvas.create_image(0,0,image=self.image,anchor="nw",tags=("page",))
        self.canvas.configure(scrollregion=(0,0,pix.width,pix.height)); self.scale=zoom; self.offset=(0,0)
        self.current_records=[]; self.field_list.delete(0,tk.END)
        try: widgets=list(page.widgets() or [])
        except Exception: widgets=[]
        for i,w in enumerate(widgets):
            try:
                rec=self.modified_record(FieldRecord(self.page_index,w,self.docs[self.current_path]))
            except Exception:
                continue
            self.current_records.append(rec)
            self._draw_widget_preview(rec)
            self.field_list.insert(tk.END,"%d | %s | %s"%(i+1,rec.name,rec.type_name))
        if self.selected_xref is not None:
            for i,rec in enumerate(self.current_records):
                if rec.xref==self.selected_xref:
                    self.field_list.selection_set(i);self.field_list.see(i);break
        self.draw_selection(); self.var_page.set(str(self.page_index+1)); self.var_page_total.set("/ %d"%self.page_count)
        self.var_status.set("%s | page %d/%d | %d fields | %d pending changes"%(os.path.basename(self.current_path),self.page_index+1,self.page_count,len(self.current_records),sum(len(v) for v in self.pending.values())))
    def _selection_handle_size(self,rec):
        sw=max(1.0,float(rec.rect.width)*float(self.scale or 1.0))
        sh=max(1.0,float(rec.rect.height)*float(self.scale or 1.0))
        return max(2,min(6,int(sw/3.0),int(sh/3.0)))
    def draw_selection(self):
        self.canvas.delete("selection");self.canvas.delete("handle");self.handle_centers={}
        t=DARK if self.var_dark.get() else LIGHT
        for rec in self.current_records:
            if rec.xref in self.selected_xrefs:
                r=rec.rect;z=self.scale;x0,y0,x1,y1=r.x0*z,r.y0*z,r.x1*z,r.y1*z
                self.canvas.create_rectangle(x0,y0,x1,y1,outline=t["selected"],width=2,tags="selection")
        rec=self.selected_record()
        if rec and len(self.selected_xrefs)<=1:
            r=rec.rect;z=self.scale;x0,y0,x1,y1=r.x0*z,r.y0*z,r.x1*z,r.y1*z
            pts={"nw":(x0,y0),"n":((x0+x1)/2,y0),"ne":(x1,y0),"e":(x1,(y0+y1)/2),"se":(x1,y1),"s":((x0+x1)/2,y1),"sw":(x0,y1),"w":(x0,(y0+y1)/2)}
            hs=self._selection_handle_size(rec)
            for name,(x,y) in pts.items():
                self.handle_centers[name]=(x,y,hs)
                self.canvas.create_rectangle(x-hs,y-hs,x+hs,y+hs,fill=t["selected"],outline=t["panel"],tags=("handle","handle_"+name))
    def hit_handle(self,event):
        cx=float(self.canvas.canvasx(event.x));cy=float(self.canvas.canvasy(event.y))
        priority={"nw":0,"ne":0,"se":0,"sw":0,"n":1,"e":1,"s":1,"w":1}
        candidates=[]
        for name,(x,y,hs) in self.handle_centers.items():
            tolerance=max(2.0,float(hs)+1.0)
            if abs(cx-x)<=tolerance and abs(cy-y)<=tolerance:
                candidates.append((priority.get(name,2),(cx-x)**2+(cy-y)**2,name))
        return min(candidates)[2] if candidates else None
    def selected_record(self):
        for r in self.current_records:
            if r.xref==self.selected_xref:return r
        return None
    def choose_field_list(self,event=None):
        s=self.field_list.curselection()
        if not s:
            return
        idx=s[0]
        if idx>=len(self.current_records):
            return
        rec=self.current_records[idx]
        # Ctrl+click toggles; Shift+click does range; plain click replaces
        # The <<ListboxSelect>> event fires AFTER the Listbox selection changes,
        # so we detect the mode from the current Listbox selection state.
        modifiers=event.state if event else 0
        ctrl=bool(modifiers & 0x4)  # Control mask
        shift=bool(modifiers & 0x1)  # Shift mask
        if ctrl:
            if rec.xref in self.selected_xrefs:
                self.selected_xrefs.discard(rec.xref)
                if rec.xref==self.selected_xref:
                    self.selected_xref=next(iter(self.selected_xrefs),None)
            else:
                if len(self.selected_xrefs)<MAX_MULTI_SELECT:
                    self.selected_xrefs.add(rec.xref)
                    self.selected_xref=rec.xref
            self._sync_selection_ui()
        elif shift and self._last_clicked_xref is not None:
            anchors=[r.xref for r in self.current_records if r.xref==self._last_clicked_xref]
            if anchors:
                anchor_idx=next(i for i,r in enumerate(self.current_records) if r.xref==anchors[0])
                lo,hi=min(anchor_idx,idx),max(anchor_idx,idx)
                for i in range(lo,hi+1):
                    if len(self.selected_xrefs)<MAX_MULTI_SELECT:
                        self.selected_xrefs.add(self.current_records[i].xref)
                self.selected_xref=rec.xref
                self._sync_selection_ui()
        else:
            self._sync_selection({rec.xref},rec.xref)
    def _sync_selection(self,new_set,anchor_xref=None):
        """Canonical selection setter. Syncs selected_xrefs, selected_xref,
        field_list highlighting, and properties panel."""
        if len(new_set)>MAX_MULTI_SELECT:
            new_set=set(sorted(new_set)[:MAX_MULTI_SELECT])
        self.selected_xrefs=new_set
        self.selected_xref=next(iter(new_set),None)
        self._last_clicked_xref=anchor_xref or self.selected_xref
        self.field_list.selection_clear(0,tk.END)
        for i,rec in enumerate(self.current_records):
            if rec.xref in self.selected_xrefs:
                self.field_list.selection_set(i)
        if self.selected_xref:
            for i,rec in enumerate(self.current_records):
                if rec.xref==self.selected_xref:
                    self.field_list.see(i);break
        recs=[r for r in self.current_records if r.xref in self.selected_xrefs]
        self.load_properties(recs[0] if len(recs)==1 else recs if recs else None)
        self.draw_selection()
    def _sync_selection_ui(self):
        """Refresh field_list highlighting and properties after multi-select change."""
        self.field_list.selection_clear(0,tk.END)
        for i,rec in enumerate(self.current_records):
            if rec.xref in self.selected_xrefs:
                self.field_list.selection_set(i)
        if self.selected_xref:
            for i,rec in enumerate(self.current_records):
                if rec.xref==self.selected_xref:
                    self.field_list.see(i);break
        recs=[r for r in self.current_records if r.xref in self.selected_xrefs]
        self.load_properties(recs[0] if len(recs)==1 else recs if recs else None)
        self.draw_selection()
        try:self.floating_toolbar.show_if_needed(len(self.selected_xrefs))
        except Exception:pass
    def select_record(self,rec):
        self._sync_selection({rec.xref},rec.xref)
    def canvas_point(self,event): return self.canvas.canvasx(event.x)/self.scale,self.canvas.canvasy(event.y)/self.scale
    def hit_record(self,x,y):
        matches=[r for r in self.current_records if r.rect.contains(Point(x,y))]
        return min(matches,key=lambda r:r.rect.get_area()) if matches else None
    def canvas_down(self,event):
        self.cancel_auto_apply()
        h=self.hit_handle(event);x,y=self.canvas_point(event)
        ctrl=bool(event.state & 0x4);shift=bool(event.state & 0x1)
        if h and self.selected_record():
            self.resize_handle=h;self.drag=(x,y,rect_tuple(self.selected_record().rect),"resize")
        else:
            rec=self.hit_record(x,y)
            if rec:
                if ctrl:
                    if rec.xref in self.selected_xrefs:
                        self.selected_xrefs.discard(rec.xref)
                        if rec.xref==self.selected_xref:
                            self.selected_xref=next(iter(self.selected_xrefs),None)
                        self._last_clicked_xref=rec.xref
                    else:
                        if len(self.selected_xrefs)<MAX_MULTI_SELECT:
                            self.selected_xrefs.add(rec.xref)
                        self.selected_xref=rec.xref;self._last_clicked_xref=rec.xref
                    self._sync_selection_ui()
                    self.drag=None
                elif shift and self._last_clicked_xref is not None:
                    anchors=[r.xref for r in self.current_records if r.xref==self._last_clicked_xref]
                    if anchors:
                        anchor_idx=next(i for i,r in enumerate(self.current_records) if r.xref==anchors[0])
                        cur_idx=next(i for i,r in enumerate(self.current_records) if r.xref==rec.xref)
                        lo,hi=min(anchor_idx,cur_idx),max(anchor_idx,cur_idx)
                        for i in range(lo,hi+1):
                            if len(self.selected_xrefs)<MAX_MULTI_SELECT:
                                self.selected_xrefs.add(self.current_records[i].xref)
                        self.selected_xref=rec.xref
                        self._sync_selection_ui()
                    self.drag=None
                else:
                    if rec.xref in self.selected_xrefs and len(self.selected_xrefs)>1:
                        self.selected_xref=rec.xref
                        self.drag=(x,y,None,"move")
                        self._multi_drag_originals={r.xref:Rect(r.rect) for r in self.current_records if r.xref in self.selected_xrefs}
                    else:
                        self._sync_selection({rec.xref},rec.xref)
                        self.drag=(x,y,rect_tuple(rec.rect),"move")
            else:
                if ctrl or shift:
                    pass
                else:
                    self._sync_selection(set(),None)
                self._marquee_start=(x,y);self._marquee_active=True;self._marquee_rect=None
                self.drag=None
        self.canvas.focus_set();return "break"
    def update_field_item_color(self,rec):
        """Refresh only the status outline and name label, not PDF-like preview colors."""
        t=DARK if self.var_dark.get() else LIGHT
        has_pending=(rec.page_index,rec.xref) in self.pending.get(self.current_path,{})
        color=t["changed"] if has_pending else t["field"]
        for item in self.canvas.find_withtag("xref_%d"%rec.xref):
            try:
                tags=self.canvas.gettags(item)
                if "status_box" in tags:self.canvas.itemconfigure(item,outline=color)
                elif "field_label" in tags:self.canvas.itemconfigure(item,fill=color)
            except Exception:pass
    def update_overlay_rect(self,rec):
        """Redraw one widget's live preview and selection without rerendering the page."""
        self.canvas.delete("selection");self.canvas.delete("handle")
        self._draw_widget_preview(rec)
        self.draw_selection();self.canvas.update_idletasks()
    def canvas_drag(self,event):
        x,y=self.canvas_point(event)
        if self._marquee_active and self._marquee_start:
            sx,sy=self._marquee_start
            self._marquee_rect=(min(sx,x),min(sy,y),max(sx,x),max(sy,y))
            self.canvas.delete("marquee")
            rx0,ry0,rx1,ry1=self._marquee_rect
            z=self.scale
            self.canvas.create_rectangle(rx0*z,ry0*z,rx1*z,ry1*z,
                outline="#60a5fa",width=1.5,dash=(4,3),tags="marquee")
            return "break"
        if not self.drag:return
        rec=self.selected_record()
        if not rec:return
        sx,sy,old,mode=self.drag;dx=x-sx;dy=y-sy
        if mode=="move":
            if abs(dx*self.scale)<self.drag_threshold and abs(dy*self.scale)<self.drag_threshold:return "break"
            pr=Rect(self.page().rect)
            if len(self.selected_xrefs)>1:
                moved={}
                originals=getattr(self,'_multi_drag_originals',None) or {}
                for r in self.current_records:
                    if r.xref in self.selected_xrefs:
                        base=originals.get(r.xref,Rect(r.rect))
                        new_r=translate_rect_within_page(base,pr,dx,dy)
                        r.rect=new_r;moved[r.xref]=new_r
                self.canvas.delete("selection");self.canvas.delete("handle")
                for r in self.current_records:
                    if r.xref in self.selected_xrefs:
                        self._draw_widget_preview(r)
                self.draw_selection()
                self._multi_move_pending=moved
            else:
                nr=Rect(old);nr=translate_rect_within_page(nr,pr,dx,dy)
                rec.rect=nr;self.update_overlay_rect(rec)
        else:
            h=self.resize_handle
            minimum=5.0;pr=Rect(self.page().rect)
            nr=Rect(old)
            if "w" in h:nr.x0=max(pr.x0,min(nr.x1-minimum,nr.x0+dx))
            if "e" in h:nr.x1=min(pr.x1,max(nr.x0+minimum,nr.x1+dx))
            if "n" in h:nr.y0=max(pr.y0,min(nr.y1-minimum,nr.y0+dy))
            if "s" in h:nr.y1=min(pr.y1,max(nr.y0+minimum,nr.y1+dy))
            rec.rect=nr;self.update_overlay_rect(rec)
        return "break"
    def canvas_up(self,event):
        if self._marquee_active:
            self._marquee_active=False
            self.canvas.delete("marquee")
            if self._marquee_rect:
                rx0,ry0,rx1,ry1=self._marquee_rect
                marquee=Rect(rx0,ry0,rx1,ry1)
                for rec in self.current_records:
                    if rec.rect.intersects(marquee) and len(self.selected_xrefs)<MAX_MULTI_SELECT:
                        self.selected_xrefs.add(rec.xref)
                if self.selected_xrefs:
                    self.selected_xref=next(iter(self.selected_xrefs),None)
                self._sync_selection_ui()
            self._marquee_start=None;self._marquee_rect=None
            self.drag=None;return "break"
        if not self.drag:return
        rec=self.selected_record();old=self.drag[2];mode=self.drag[3]
        if rec and hasattr(self,'_multi_move_pending') and self._multi_move_pending:
            bucket=self.pending.setdefault(self.current_path,{})
            before={};after={}
            for xref,new_rect in self._multi_move_pending.items():
                for r in self.current_records:
                    if r.xref==xref:
                        ref=(r.page_index,xref)
                        before[ref]=dict(bucket.get(ref,{}))
                        bucket.setdefault(ref,{})["rect"]=rect_tuple(new_rect)
                        after[ref]=dict(bucket.get(ref,{}))
                        break
            if before!=after:
                self.undo.append((self.current_path,"linked_snapshot",before,after));self.redo=[]
            self._multi_move_pending=None
            self._multi_drag_originals=None
            self._sync_selection_ui()
            self.var_status.set("Moved %d widgets."%len(after))
        elif rec:
            new=rect_tuple(rec.rect)
            if new!=old:
                dirty=set()
                if mode=="resize":
                    oldr=Rect(old)
                    if abs(rec.rect.width-oldr.width)>.001:dirty.add("w")
                    if abs(rec.rect.height-oldr.height)>.001:dirty.add("h")
                bucket=self.pending.setdefault(self.current_path,{})
                if dirty:
                    targets=set()
                    for key in dirty:targets.update(self.target_refs_for_property(rec,key))
                    targets.add((rec.page_index,rec.xref))
                    before={ref:dict(bucket.get(ref,{})) for ref in targets}
                    self.set_pending(rec,"rect",new,push=False)
                    self.set_linked_pending(rec,{"rect":new},dirty,push_undo=False)
                    after={ref:dict(bucket.get(ref,{})) for ref in targets}
                    if before!=after:self.undo.append((self.current_path,"linked_snapshot",before,after))
                else:
                    self.set_pending(rec,"rect",new,push=False)
                    self.undo.append((self.current_path,self.page_index,rec.xref,"rect",old,new))
                self.redo=[]
            self.loading_properties=True
            try:
                self.prop_vars["x"].set(str(round(rec.rect.x0,3)))
                self.prop_vars["y"].set(str(round(rec.rect.y0,3)))
                self.prop_vars["w"].set(str(round(rec.rect.width,3)))
                self.prop_vars["h"].set(str(round(rec.rect.height,3)))
            finally:self.loading_properties=False
            self.update_overlay_rect(rec);self.update_field_item_color(rec)
            self.var_status.set("%s %s to X %g, Y %g; size %g x %g pt."%("Moved" if mode=="move" else "Resized",rec.name,rec.rect.x0,rec.rect.y0,rec.rect.width,rec.rect.height))
        self.drag=None;self.resize_handle=None;return "break"
    def render_overlay_only(self):self.draw_selection()
    def _current_theme(self):return DARK if self.var_dark.get() else LIGHT
    def _toolbar_action(self,action):
        """Handle alignment/distribution actions from the floating toolbar.

        New rectangles are computed on copies and validated against
        the page first: an align/distribute that would push a widget
        off-page is rejected whole, with no pending change, instead
        of silently writing invisible fields.
        """
        recs=[r for r in self.current_records if r.xref in self.selected_xrefs]
        if len(recs)<2:
            self.var_status.set("Select at least two widgets to align or distribute.")
            return
        if action in ("dist_h","dist_v") and len(recs)<3:
            self.var_status.set("Select at least three widgets to distribute.")
            return
        rects=[Rect(r.rect) for r in recs]
        new_rects=[Rect(r) for r in rects]
        if action=="align_left":
            target=min(r.x0 for r in rects)
            new_rects=[Rect(target,r.y0,target+r.width,r.y1) for r in rects]
        elif action=="align_center_h":
            centers=[(r.x0+r.x1)/2 for r in rects]
            target=sum(centers)/len(centers)
            new_rects=[Rect(target-r.width/2,r.y0,target+r.width/2,r.y1) for r in rects]
        elif action=="align_right":
            target=max(r.x1 for r in rects)
            new_rects=[Rect(target-r.width,r.y0,target,r.y1) for r in rects]
        elif action=="align_top":
            target=min(r.y0 for r in rects)
            new_rects=[Rect(r.x0,target,r.x1,target+r.height) for r in rects]
        elif action=="align_center_v":
            centers=[(r.y0+r.y1)/2 for r in rects]
            target=sum(centers)/len(centers)
            new_rects=[Rect(r.x0,target-r.height/2,r.x1,target+r.height/2) for r in rects]
        elif action=="align_bottom":
            target=max(r.y1 for r in rects)
            new_rects=[Rect(r.x0,target-r.height,r.x1,target) for r in rects]
        elif action=="dist_h":
            order=sorted(range(len(rects)),key=lambda i:rects[i].x0)
            left=rects[order[0]].x0;right=rects[order[-1]].x1
            total_width=sum(r.width for r in rects)
            gap=(right-left-total_width)/(len(rects)-1)
            x=left
            for i in order:
                r=rects[i];new_rects[i]=Rect(x,r.y0,x+r.width,r.y1);x+=r.width+gap
        elif action=="dist_v":
            order=sorted(range(len(rects)),key=lambda i:rects[i].y0)
            top=rects[order[0]].y0;bottom=rects[order[-1]].y1
            total_height=sum(r.height for r in rects)
            gap=(bottom-top-total_height)/(len(rects)-1)
            y=top
            for i in order:
                r=rects[i];new_rects[i]=Rect(r.x0,y,r.x1,y+r.height);y+=r.height+gap
        else:
            self.var_status.set("Unknown alignment action %r; nothing was changed."%action)
            return
        try:
            page_rect=Rect(self.page().rect)
            for rec,rect in zip(recs,new_rects):
                _validate_widget_rect(rect_tuple(rect),page_rect,
                                      "Aligned rectangle for '%s'"%rec.name)
                if rect.x0<page_rect.x0-1e-6 or rect.y0<page_rect.y0-1e-6 or \
                        rect.x1>page_rect.x1+1e-6 or rect.y1>page_rect.y1+1e-6:
                    raise NoOutputError(
                        "Aligning '%s' would push it partly off the "
                        "page. Nothing was changed."%rec.name)
        except Exception as exc:
            self.var_status.set("Alignment rejected: %s"%exc)
            return
        for rec,rect in zip(recs,new_rects):rec.rect=rect
        bucket=self.pending.setdefault(self.current_path,{})
        before={};after={}
        for rec in recs:
            ref=(rec.page_index,rec.xref)
            before[ref]=dict(bucket.get(ref,{}))
            bucket.setdefault(ref,{})["rect"]=rect_tuple(rec.rect)
            after[ref]=dict(bucket.get(ref,{}))
        if before!=after:
            self.undo.append((self.current_path,"linked_snapshot",before,after));self.redo=[]
        for rec in recs:
            self.update_overlay_rect(rec)
        self.var_status.set("Applied %s to %d widgets."%(action,len(recs)))
    def set_pending(self,rec,key,value,push=True):
        pd=self.pending.setdefault(self.current_path,{}).setdefault((self.page_index,rec.xref),{});old=pd.get(key,getattr(rec,key,None));pd[key]=value
        if push:self.undo.append((self.current_path,self.page_index,rec.xref,key,old,value));self.redo=[]
    def _batch_set_pending(self,key,value):
        """Apply a property change to all selected widgets as a single undo entry."""
        recs=getattr(self,'_multi_select_recs',[]) or []
        if len(recs)<=1:return False
        bucket=self.pending.setdefault(self.current_path,{})
        before={}
        for rec in recs:
            ref=(rec.page_index,rec.xref)
            before[ref]=dict(bucket.get(ref,{}))
            bucket.setdefault(ref,{})[key]=value
        after={ref:dict(bucket.get(ref,{})) for ref in before}
        if before!=after:
            self.undo.append((self.current_path,"linked_snapshot",before,after));self.redo=[]
        return True
    def load_properties(self,r):
        self.loading_properties=True
        if r is None:
            for k in ("name","type","value","x","y","w","h","font","fontsize","align","text_color","fill_color","border_color","border_width","line_style","flags"):
                self.prop_vars[k].set("")
            self.load_options(None);self.loading_properties=False;return
        if isinstance(r,list):
            self._multi_select_recs=r
            recs=r
            common={}
            for rec in recs:
                for k,getter in [("font",lambda r:r.font),("fontsize",lambda r:r.fontsize),("align",lambda r:r.align),("text_color",lambda r:pdf_color_to_hex(r.text_color)),("fill_color",lambda r:pdf_color_to_hex(r.fill_color)),("border_color",lambda r:pdf_color_to_hex(r.border_color)),("border_width",lambda r:r.border_width),("line_style",lambda r:r.line_style)]:
                    val=getter(rec)
                    if k not in common:common[k]=val
                    elif common[k]!=val:common[k]="(mixed)"
            vals={"name":"(%d selected)"%len(recs),"type":"","value":"","x":"","y":"","w":"","h":"","font":str(common.get("font","")),"fontsize":str(common.get("fontsize","")),"align":ALIGNMENTS[max(0,min(2,common.get("align",0)))] if common.get("align","(mixed)")!="(mixed)" else "(mixed)","text_color":str(common.get("text_color","")),"fill_color":str(common.get("fill_color","")),"border_color":str(common.get("border_color","")),"border_width":str(common.get("border_width","")),"line_style":str(common.get("line_style","")),"flags":""}
            for k,v in vals.items():self.prop_vars[k].set(str(v))
            try:self.prop_widgets["value"].configure(state="disabled")
            except Exception:pass
            self.field_summary.set("%d widget(s) selected"%len(recs))
            self.widget_summary.set("%d selected widgets - properties apply to 'All selected widgets' by default"%len(recs))
            if recs: self.update_scope_choices(recs[0])
            for k in ("text_color","fill_color","border_color"):self.update_color_swatch(k)
            self.action_text_widget.delete("1.0",tk.END);self.action_text_widget.insert("1.0","(not available in multi-select mode)")
            try:self.action_text_widget.configure(state="disabled")
            except Exception:pass
            self.load_options(recs);self.loading_properties=False;return
        self._multi_select_recs=[r]
        vals={"name":r.name,"type":r.type,"value":r.value,"x":r.rect.x0,"y":r.rect.y0,"w":r.rect.width,"h":r.rect.height,"font":r.font,"fontsize":r.fontsize,"align":ALIGNMENTS[max(0,min(2,r.align))],"text_color":pdf_color_to_hex(r.text_color),"fill_color":pdf_color_to_hex(r.fill_color),"border_color":pdf_color_to_hex(r.border_color),"border_width":r.border_width,"line_style":r.line_style,"flags":r.flags}
        for k,v in vals.items():self.prop_vars[k].set(str(v))
        try:self.prop_widgets["value"].configure(state="disabled" if r.type_code in (1,2,5,6) else "normal")
        except Exception:pass
        try:self.action_text_widget.configure(state="normal")
        except Exception:pass
        group=self.logical_group(r);refs=list(group.get("widgets",[]));current=(r.page_index,r.xref)
        self.update_scope_choices(r)
        try:index=refs.index(current)+1
        except ValueError:index=1
        self.field_summary.set("Logical field owner: xref %s | %d widget(s)"%(group.get("name_owner_xref","?"),len(refs)))
        self.widget_summary.set("Widget %d of %d | Page %d | xref %d | Field: %s"%(index,max(1,len(refs)),r.page_index+1,r.xref,r.name))
        for k in ("text_color","fill_color","border_color"):self.update_color_swatch(k)
        if r.font not in FONT_NONSELECTABLE:self.last_valid_font=r.font
        self.action_scripts=dict(r.actions);self.var_action_event.set(ACTION_KEYS[0][0]);self.action_text_widget.delete("1.0",tk.END);self.action_text_widget.insert("1.0",self.action_scripts.get(self.var_action_event.get(),""));self.load_options(r);self.loading_properties=False
    def switch_action(self,event=None):
        if self.loading_properties:return
        self.action_text_widget.delete("1.0",tk.END);self.action_text_widget.insert("1.0",self.action_scripts.get(self.var_action_event.get(),""))
    def on_font_focus(self,event=None):
        try:self.prop_widgets["font"].configure(values=self.all_font_values)
        except Exception:pass
    def on_font_search(self,event=None):
        if self.loading_properties:return
        combo=self.prop_widgets.get("font")
        if not combo:return
        text=self.prop_vars["font"].get();values=font_search_values(self.all_font_values,text)
        combo.configure(values=values)
        if values:
            try:combo.event_generate("<Down>")
            except Exception:pass
    def change_fontsize(self,delta):
        if self.loading_properties:return "break"
        try:value=float(self.prop_vars["fontsize"].get())
        except Exception:return "break"
        value=max(0,min(500,value+float(delta)));self.prop_vars["fontsize"].set(("%g"%value));return "break"
    def on_fontsize_wheel(self,event):
        return self.change_fontsize(0.5 if getattr(event,"delta",0)>0 else -0.5)
    def change_line_thickness(self,delta):
        if self.loading_properties:return "break"
        try:value=float(self.prop_vars["border_width"].get())
        except Exception:return "break"
        value=max(0,min(100,value+float(delta)));self.prop_vars["border_width"].set(("%g"%value));return "break"
    def on_line_thickness_wheel(self,event):
        return self.change_line_thickness(0.5 if getattr(event,"delta",0)>0 else -0.5)
    def on_font_selected(self,event=None):
        value=self.prop_vars["font"].get()
        if value in FONT_NONSELECTABLE:
            self.loading_properties=True;self.prop_vars["font"].set(self.last_valid_font);self.loading_properties=False
            try:self.bell()
            except Exception:pass
            return "break"
        self.last_valid_font=value
        if value not in ADOBE_FONT_FAMILIES:
            self._themed_message("Other Font", "'%s' is an Other Font. Adobe Acrobat/Reader may not display this font correctly unless the font is embedded in the PDF. The editor will use a safe PDF fallback when direct embedding is unavailable." % value,"warning")

    def update_color_swatch(self,key):
        swatch=self.color_swatches.get(key)
        if not swatch:return
        value=self.prop_vars[key].get().strip()
        try:
            color=normalize_hex_color(value) if value else ""
            bg=color or ((DARK if self.var_dark.get() else LIGHT)["entry"])
            swatch.configure(bg=bg,activebackground=bg)
        except Exception:
            swatch.configure(bg="#FF00FF",activebackground="#FF00FF")
    def normalize_color_entry(self,key):
        if self.loading_properties:return
        try:value=normalize_hex_color(self.prop_vars[key].get(),allow_empty=True)
        except ValueError as exc:
            self._themed_message("Invalid color",str(exc),"error");return "break"
        self.loading_properties=True;self.prop_vars[key].set(value);self.loading_properties=False
        self.update_color_swatch(key);self.schedule_property_update(key);return "break"
    def pick_color(self,key):
        current=self.prop_vars[key].get().strip()
        try:initial=normalize_hex_color(current) if current else "#FFFFFF"
        except Exception:initial="#FFFFFF"
        rgb,chosen=colorchooser.askcolor(color=initial,title="Choose %s"%key.replace("_"," ").title(),parent=self)
        if not chosen:return
        self.loading_properties=True;self.prop_vars[key].set(chosen.upper());self.loading_properties=False
        self.update_color_swatch(key);self.schedule_property_update(key)
    def schedule_action_update(self):
        if self.loading_properties:return
        self.action_scripts[self.var_action_event.get()]=self.action_text_widget.get("1.0",tk.END).rstrip();self.schedule_property_update("actions")
    def schedule_property_update(self,key=None):
        if self.loading_properties or not self.selected_record():return
        if key:self.dirty_properties.add(key)
        if self.auto_after:
            try:self.after_cancel(self.auto_after)
            except Exception:pass
        self.auto_after=self.after(350,self.auto_apply_properties)
    def cancel_auto_apply(self):
        if self.auto_after:
            try:self.after_cancel(self.auto_after)
            except Exception:pass
            self.auto_after=None
    def _preview_appearance_changes(self,rec,values,dirty_keys):
        appearance_keys=set(("font","fontsize","align","text_color","fill_color","border_color","border_width","line_style"))
        ach={key:values[key] for key in dirty_keys if key in appearance_keys}
        if not ach:return
        doc=self.docs[self.current_path];page=self.page();key=(self.current_path,rec.page_index,rec.xref)
        if key not in self._preview_snapshots:
            self._preview_snapshots[key]=snapshot_direct_keys(doc,rec.xref,keys=("DA","Q","MK/BG","MK/BC","BS/W","BS/S","AP"))
        apply_appearance(doc,rec.xref,ach)
        if str(inherited_key(doc,rec.xref,"FT")[1]) in ("/Tx","/Ch"):generate_text_widget_appearance(doc,page,rec.xref)
    def _restore_preview_snapshot(self,path,page_index,xref):
        key=(path,page_index,xref);snap=self._preview_snapshots.pop(key,None);doc=self.docs.get(path)
        if snap and doc:
            restore_direct_keys(doc,xref,snap)
    def auto_apply_properties(self):
        self.auto_after=None
        recs=getattr(self,'_multi_select_recs',[]) or []
        r=recs[0] if len(recs)==1 else None
        if not recs:
            r=self.selected_record()
            if not r:
                if self.dirty_properties:
                    self.var_status.set(
                        "Select a widget before editing properties; "
                        "nothing was applied.")
                return
            recs=[r]
        dirty=set(self.dirty_properties)
        if not dirty:return
        is_batch=len(recs)>1
        geometry_dirty=dirty.intersection(("x","y","w","h"))
        appearance_keys=set(("font","fontsize","align","text_color","fill_color","border_color","border_width","line_style"))
        try:
            if is_batch:
                # Multi-select: Width/Height and appearance apply to
                # every selected widget.  Name/Value/Actions/X/Y are
                # single-widget operations - say so instead of
                # silently discarding them.
                ignored=[k for k in ("value","name","actions","x","y")
                         if k in dirty]
                for _ign in ("value","name","actions","x","y"):
                    dirty.discard(_ign)
                if ignored:
                    self.var_status.set(
                        "Multi-select: %s not applied (single-widget "
                        "only); other changes applied as one undo step."
                        %", ".join(sorted(ignored)))
                if not dirty:
                    self.dirty_properties.clear()
                    return
                values={}
                if "w" in dirty or "h" in dirty:
                    values["w"]=require_positive(
                        self.prop_vars["w"].get(),"Width") if "w" in dirty else None
                    values["h"]=require_positive(
                        self.prop_vars["h"].get(),"Height") if "h" in dirty else None
                for k in appearance_keys:
                    if k not in dirty:continue
                    if k=="align":
                        align_text=self.prop_vars[k].get()
                        if align_text not in ALIGNMENTS:
                            raise NoOutputError(
                                "Alignment %r is not one of: %s."
                                %(align_text,", ".join(ALIGNMENTS)))
                        values[k]=ALIGNMENTS.index(align_text)
                    elif k=="fontsize":
                        values[k]=require_positive(
                            self.prop_vars[k].get(),"Font size")
                    elif k=="border_width":
                        values[k]=require_positive(
                            self.prop_vars[k].get(),"Line thickness",
                            allow_zero=True)
                    elif k in ("text_color","fill_color","border_color"):
                        values[k]=self.parse_color(self.prop_vars[k].get())
                    elif k=="font":
                        if self.prop_vars[k].get() in FONT_NONSELECTABLE:
                            raise NoOutputError(
                                "Choose a real font, not a heading or "
                                "separator row.")
                        values[k]=self.prop_vars[k].get()
                    elif k=="line_style":
                        if self.prop_vars[k].get() not in LINE_STYLES:
                            raise NoOutputError(
                                "Line style %r is not one of: %s."
                                %(self.prop_vars[k].get(),
                                  ", ".join(LINE_STYLES)))
                        values[k]=self.prop_vars[k].get()
                bucket=self.pending.setdefault(self.current_path,{})
                model=self.build_form_model()
                # Validate every resulting rectangle before mutating any.
                planned={}
                if "w" in dirty or "h" in dirty:
                    page_rect=Rect(self.page().rect)
                    for rec in recs:
                        ref=(rec.page_index,rec.xref)
                        old_rect=model["widgets"].get(ref,{}).get("rect")
                        base=Rect(bucket.get(ref,{}).get(
                            "rect",old_rect or rect_tuple(rec.rect)))
                        nw=values.get("w") or base.width
                        nh=values.get("h") or base.height
                        planned[ref]=_validate_widget_rect(
                            (base.x0,base.y0,base.x0+nw,base.y0+nh),
                            page_rect,
                            "New rectangle for '%s'"%rec.name)
                before={ref:dict(bucket.get(ref,{})) for rec in recs for ref in [(rec.page_index,rec.xref)]}
                for rec in recs:
                    ref=(rec.page_index,rec.xref)
                    if ref in planned:
                        bucket.setdefault(ref,{})["rect"]=rect_tuple(planned[ref])
                        rec.rect=planned[ref]
                    for k,v in values.items():
                        if k in ("w","h"):continue
                        bucket.setdefault(ref,{})[k]=v
                        if hasattr(rec,k):setattr(rec,k,v)
                after={ref:dict(bucket.get(ref,{})) for rec in recs for ref in [(rec.page_index,rec.xref)]}
                if before!=after:
                    self.undo.append((self.current_path,"linked_snapshot",before,after));self.redo=[]
                self.dirty_properties.clear()
                touched=set((rec.page_index,rec.xref) for rec in recs)
                self._refresh_visible_widgets(touched)
                return
            # Single widget: validate everything before clearing dirty
            # or mutating pending state, so a bad edit batch is kept
            # for correction instead of silently discarded.
            if not str(self.prop_vars["x"].get()).strip():
                raise NoOutputError("X is blank.")
            if not str(self.prop_vars["y"].get()).strip():
                raise NoOutputError("Y is blank.")
            x=require_positive(self.prop_vars["x"].get(),"X",allow_zero=True)
            y=require_positive(self.prop_vars["y"].get(),"Y",allow_zero=True)
            w=require_positive(self.prop_vars["w"].get(),"Width")
            h=require_positive(self.prop_vars["h"].get(),"Height")
            page_rect=Rect(self.page().rect)
            _validate_widget_rect((x,y,x+w,y+h),page_rect,"Field rectangle")
            selected_font=self.prop_vars["font"].get()
            if selected_font in FONT_NONSELECTABLE:
                raise NoOutputError(
                    "Choose a real font, not a heading or separator row.")
            if "name" in dirty:
                _validate_field_name(self.prop_vars["name"].get(),
                                     "New field name")
            if self.prop_vars["type"].get() not in FIELD_TYPE_VALUES:
                raise NoOutputError(
                    "Field type %r is not one of: %s."
                    %(self.prop_vars["type"].get(),
                      ", ".join(FIELD_TYPE_VALUES)))
            if self.prop_vars["align"].get() not in ALIGNMENTS:
                raise NoOutputError(
                    "Alignment %r is not one of: %s."
                    %(self.prop_vars["align"].get(),", ".join(ALIGNMENTS)))
            if self.prop_vars["line_style"].get() not in LINE_STYLES:
                raise NoOutputError(
                    "Line style %r is not one of: %s."
                    %(self.prop_vars["line_style"].get(),
                      ", ".join(LINE_STYLES)))
            flags_text=str(self.prop_vars["flags"].get() or "0").strip()
            try:flags_value=int(flags_text)
            except Exception:
                raise NoOutputError(
                    "Field flags must be a whole number (got %r)."
                    %flags_text)
            if flags_value<0:
                raise NoOutputError("Field flags cannot be negative.")
            values={"name":self.prop_vars["name"].get(),"type":self.prop_vars["type"].get(),"value":self.prop_vars["value"].get(),"rect":[x,y,x+w,y+h],"font":selected_font,"fontsize":require_positive(self.prop_vars["fontsize"].get() or 0,"Font size",allow_zero=True),"align":ALIGNMENTS.index(self.prop_vars["align"].get()),"text_color":self.parse_color(self.prop_vars["text_color"].get()),"fill_color":self.parse_color(self.prop_vars["fill_color"].get()),"border_color":self.parse_color(self.prop_vars["border_color"].get()),"border_width":require_positive(self.prop_vars["border_width"].get() or 0,"Line thickness",allow_zero=True),"line_style":self.prop_vars["line_style"].get(),"flags":flags_value,"maxlen":self._parse_maxlen_option(),"actions":dict(self.action_scripts)}
            if values["type"] in ("Button","Checkbox","Radio button","Signature") and "value" in dirty:
                dirty.discard("value");values.pop("value",None)
                self.var_status.set(
                    "Value edits do not apply to %s fields; the value "
                    "was not changed."%values["type"])
            self.dirty_properties.clear()
            name_touched=set()
            if "name" in dirty:
                name_touched=self._handle_widget_name_edit(r,values["name"])
                dirty.discard("name")
            touched=self.set_linked_pending(r,values,dirty) or set()
            touched.update(name_touched)
            if geometry_dirty:r.rect=Rect(values["rect"])
            for k,v in values.items():
                if k=="actions" and "actions" in dirty:r.actions.update(v)
                elif k in dirty and hasattr(r,k):setattr(r,k,v)
            if "value" in dirty:
                owner,value_refs,made=self._materialize_live_field_value(r,values["value"])
                touched.update(value_refs)
            if "value" in dirty or "actions" in dirty:
                touched.update(self._live_recalculate_pending())
            touched.add((r.page_index,r.xref))
            self._refresh_visible_widgets(touched)
        except Exception as exc:
            # Dirty flags stay set: the edit is rejected, not lost.
            self.var_status.set("Property edit rejected: %s"%exc)
    def parse_color(self,text):
        return hex_to_pdf_color(text,allow_empty=True)
    def _parse_maxlen_option(self):
        """Character limit from the Options tab; 0 or blank means no limit."""
        mv=self.opt_vars.get("maxlen") if getattr(self,"opt_vars",None) else None
        if mv is None:return 0
        try:raw=mv.get() if hasattr(mv,"get") else mv
        except Exception:return 0
        text=str(raw or "").strip()
        if not text:return 0
        number=int(float(text))
        if number<0:raise ValueError("Character limit cannot be negative.")
        return number
    def reset_field(self):
        r=self.selected_record()
        if not r:return
        refs=self.linked_refs(r)
        self._restore_live_state(self.current_path,refs=refs)
        bucket=self.pending.get(self.current_path,{})
        for key in refs:bucket.pop(key,None)
        self.undo=[item for item in self.undo if not(len(item)==6 and item[0]==self.current_path and (item[1],item[2]) in set(refs))]
        self.selected_xref=None;self.render()
    def reset_all(self):
        if not self.pending and not self._preview_snapshots and not any(self._live_value_original.values()):return
        if self._themed_confirm("Reset All","Discard all pending changes for every PDF?"):
            for path in set(list(self.pending)+list(self._live_value_original)):
                self._restore_live_state(path)
            self.pending={};self.undo=[];self.redo=[];self.selected_xref=None;self.render()
    def undo_change(self):
        if not self.undo:return
        item=self.undo.pop();self.redo.append(item)
        if len(item)==4 and item[1]=="document_snapshot":
            p,kind,before,after=item;self._restore_document_state(p,before);return
        if len(item)==4 and item[1]=="linked_snapshot":
            p,kind,before,after=item;b=self.pending.setdefault(p,{})
            for ref,state in before.items():
                b.__setitem__(ref,dict(state)) if state else b.pop(ref,None)
                self._restore_preview_snapshot(p,ref[0],ref[1])
            if p==self.current_path:self.render()
            return
        p,pg,x,k,old,new=item;self.pending.setdefault(p,{}).setdefault((pg,x),{})[k]=old
        if k in ("font","fontsize","align","text_color","fill_color","border_color","border_width","line_style"):self._restore_preview_snapshot(p,pg,x)
        if p==self.current_path and pg==self.page_index:self.render()
    def redo_change(self):
        if not self.redo:return
        item=self.redo.pop();self.undo.append(item)
        if len(item)==4 and item[1]=="document_snapshot":
            p,kind,before,after=item;self._restore_document_state(p,after);return
        if len(item)==4 and item[1]=="linked_snapshot":
            p,kind,before,after=item;b=self.pending.setdefault(p,{})
            for k,state in after.items():
                if state:b[k]=dict(state)
                else:b.pop(k,None)
            if p==self.current_path:self.render()
            return
        p,pg,x,k,old,new=item;self.pending.setdefault(p,{}).setdefault((pg,x),{})[k]=new
        if p==self.current_path and pg==self.page_index:self.render()
    def goto_page(self):
        if not self.current_path:return
        try:n=int(str(self.var_page.get()).strip())
        except Exception:
            self.var_status.set("Enter a page number between 1 and %d."%self.page_count);return
        self.page_index=max(0,min(self.page_count-1,n-1));self.selected_xref=None;self.render()
    def prev_page(self):
        if self.current_path and self.page_index>0:self.page_index-=1;self.selected_xref=None;self.render()
    def next_page(self):
        if self.current_path and self.page_index+1<self.page_count:self.page_index+=1;self.selected_xref=None;self.render()
    def _update_output_mode(self):
        """Disable filename controls when output replaces the source PDF."""
        inplace=bool(self.var_inplace.get())
        state="disabled" if inplace else "normal"
        for widget in (getattr(self,"output_folder_entry",None),getattr(self,"output_folder_button",None),getattr(self,"output_suffix_entry",None)):
            if widget is not None:
                try:widget.configure(state=state)
                except Exception:pass
    def _reload_after_inplace_output(self,path):
        """Reopen an atomically replaced input and clear edits already committed."""
        old=self.docs.get(path)
        try:
            if old:old.close()
        except Exception:pass
        self.docs[path]=open_pdf(path)
        self._forget_path_state(path)
        try:
            st=os.stat(path)
            if not hasattr(self,"_input_fingerprints"):self._input_fingerprints={}
            self._input_fingerprints[path]=(st.st_mtime_ns,st.st_size)
        except Exception:pass
        self.pending[path]={};self.created_widgets[path]=[];self.deleted_widgets[path]=[];self.widget_page_moves[path]=[]
        if path==self.current_path:
            self.page_count=self.docs[path].page_count;self.page_index=max(0,min(self.page_index,self.page_count-1));self.selected_xref=None
            self.load_page_records();self.render()
    def browse_out(self):
        d=filedialog.askdirectory(title="Select output folder")
        if d:self.var_out.set(d)
    def apply_change_to_widget(self,doc,page,widget,field_change,widget_change,write_logical=True):
        field_change=dict(field_change or {});widget_change=dict(widget_change or {});x=int(widget.xref);owner=field_owner(doc,x,"T");vo=inherited_key(doc,x,"V")[2] or owner
        if "name" in field_change:_validate_field_name(field_change["name"],"New field name")
        if "type" in field_change and field_change["type"] not in FIELD_TYPE_VALUES:
            raise NoOutputError("Unknown field type %r."%field_change["type"])
        if "rect" in widget_change:
            _validate_widget_rect(widget_change["rect"],
                                  Rect(page.rect) if page is not None else None,
                                  "Widget rectangle")
        if "rect" in widget_change:
            set_widget_rect_low_level(doc,page,x,widget_change["rect"])
            doc.xref_set_key(x,"AP","null");mark_need_appearances(doc,True)
        if write_logical:
            if "name" in field_change:doc.xref_set_key(owner,"T",pdf_string(field_change["name"]))
            if "flags" in field_change:doc.xref_set_key(owner,"Ff",str(int(field_change["flags"])))
            if "maxlen" in field_change:
                try:ml=int(field_change["maxlen"] or 0)
                except Exception:ml=0
                doc.xref_set_key(owner,"MaxLen",str(ml) if ml>0 else "null")
            if "type" in field_change:set_field_type(doc,owner,field_change["type"],field_change.get("flags",getattr(widget,"field_flags",0)))
            for label,event in ACTION_KEYS:
                if label in ("Calculate","Validate","Format","Keystroke") and label in field_change.get("field_actions",{}):
                    js=field_change["field_actions"][label];doc.xref_set_key(owner,"AA/"+event,("%d 0 R"%js_action_object(doc,js)) if js else "null")
        ach={k:v for k,v in widget_change.items() if k in ("font","fontsize","align","text_color","fill_color","border_color","border_width","line_style")}
        if ach:
            try:
                _ft=str(inherited_key(doc,x,"FT")[1] or "")
                _ff=int(inherited_key(doc,x,"Ff")[1] or 0)
            except Exception:_ft="";_ff=0
            if _ft=="/Btn" and not (_ff&(1<<16)):
                # Checkbox and radio widgets render from /AP toggle states, not
                # from /DA text. Rewriting /DA or /Q here can break the
                # tick on -> off -> on cycle, so only box properties apply.
                for _drop in ("font","fontsize","align","text_color"):
                    ach.pop(_drop,None)
        if ach:
            # Materialize every resolved appearance property before rebuilding /AP.
            # This prevents an unrelated font edit from dropping the widget box appearance.
            resolved={
                "fill_color":_effective_array(doc,x,"MK/BG"),
                "border_color":_effective_array(doc,x,"MK/BC"),
                "border_width":_effective_number(doc,x,"BS/W",getattr(widget,"border_width",0) or 0),
                "line_style":{"S":"Solid","D":"Dashed","B":"Beveled","I":"Inset","U":"Underline"}.get(_effective_line_style(doc,x),"Solid")}
            for k,v in resolved.items():
                if k not in ach:ach[k]=v
            apply_appearance(doc,x,ach)
        for label,event in ACTION_KEYS:
            if label in ("Mouse enter","Mouse exit","Mouse down","Mouse up","Focus","Blur") and label in widget_change.get("widget_actions",{}):
                js=widget_change["widget_actions"][label];doc.xref_set_key(x,"AA/"+event,("%d 0 R"%js_action_object(doc,js)) if js else "null")
        if "value" in field_change:
            if write_logical:
                if field_accepts_text_value(doc,x):set_live_value(doc,vo,field_change["value"])
                # Button/signature /V stays untouched: writing strings corrupts Acrobat state.
    def flush_pending_editor_changes(self):
        """Commit the active 350 ms GUI edit before output starts."""
        if self.auto_after:
            self.cancel_auto_apply()
            self.auto_apply_properties()
        try:
            self.update_idletasks()
        except Exception:pass
    def _write_validation_report(self,path,report,manifest=None):
        payload={"application":APP_NAME,"version":APP_VERSION,"generated_at":time.strftime("%Y-%m-%d %H:%M:%S"),"report":report}
        if manifest is not None:payload["expected_manifest"]=manifest
        folder=os.path.dirname(os.path.abspath(path));tmp=None
        try:
            fd,tmp=tempfile.mkstemp(prefix=".__validation_report_",suffix=".json",dir=folder)
            with os.fdopen(fd,"w",encoding="utf-8") as handle:json.dump(payload,handle,indent=2,ensure_ascii=False)
            os.replace(tmp,path)
        except BaseException:
            try:
                if tmp and os.path.exists(tmp):os.remove(tmp)
            except Exception:pass
            raise
    def _validate_and_repair_candidate(self,candidate,manifest,max_repairs=2):
        history=[]
        for attempt in range(max_repairs+1):
            doc=open_pdf(candidate)
            report=validate_pdf_against_manifest(doc,manifest,visual_check=True)
            report["attempt"]=attempt+1;history.append(report)
            if report.get("passed"):
                doc.close();return {"passed":True,"attempts":history,"repairs":sum((x.get("repairs",[]) for x in history),[])}
            if attempt>=max_repairs:
                doc.close();break
            repairs=repair_pdf_for_manifest(doc,manifest,report)
            fd,repaired_path=tempfile.mkstemp(
                prefix=".__validation_repair_",suffix=".pdf",
                dir=os.path.dirname(os.path.abspath(candidate)))
            os.close(fd)
            try:
                doc.save(repaired_path,garbage=4,deflate=True,clean=False);doc.close()
                verify_pdf_output(repaired_path,min_pages=1)
                os.replace(repaired_path,candidate)
            except BaseException:
                try:
                    if os.path.exists(repaired_path):os.remove(repaired_path)
                except Exception:pass
                raise
            report["repairs"]=repairs
        return {"passed":False,"attempts":history,"repairs":sum((x.get("repairs",[]) for x in history),[])}
    def validate_current_pdf_dialog(self):
        if not self.current_path:return self._themed_message("Validate Current PDF","Open a PDF first.","error")
        self.flush_pending_editor_changes()
        if getattr(self,"dirty_properties",None):
            return self._themed_message(
                "Validate Current PDF",
                "A property edit was rejected and is still unapplied; "
                "fix it before validating.","error")
        tmp=None
        try:
            doc=self.docs[self.current_path]
            manifest=build_pdf_validation_manifest(doc,affected_owners=set(all_field_owners(doc).values()),affected_widgets={(pg,int(w.xref)) for pg in range(doc.page_count) for w in list(doc.load_page(pg).widgets() or [])})
            fd,tmp=tempfile.mkstemp(prefix="pdf_form_editor_validation_",suffix=".pdf")
            os.close(fd)
            doc.save(tmp,garbage=4,deflate=True,clean=False)
            verify_pdf_output(tmp,expected_pages=doc.page_count)
            result=self._validate_and_repair_candidate(tmp,manifest,max_repairs=0)
            last=result["attempts"][-1]
            fields=last["stats"].get("actual_fields",0)
            text="Validation %s\n\nFields: %d\nWidgets: %d\nErrors: %d\nWarnings: %d"%("PASSED" if result["passed"] else "FAILED",fields,last["stats"].get("actual_widgets",0),len(last.get("errors",[])),len(last.get("warnings",[])))
            if fields==0:
                text+="\n\nThis PDF has no form fields. A zero-field output is a legitimate remove-all-fields result only if that is what you intend; filled values are not flattened."
            if manifest.get("duplicate_field_names"):
                text+="\n\nDuplicate field name(s): %s"%", ".join(manifest["duplicate_field_names"])
            if last.get("errors"):text+="\n\n"+"\n".join("- "+x for x in last["errors"][:20])
            self._themed_message("Validate Current PDF",text,"info" if result["passed"] else "warning")
            return result
        except Exception as exc:
            self._themed_message(
                "Validate Current PDF",
                "Validation could not run: %s"%exc,"error")
            return None
        finally:
            try:
                if tmp and os.path.exists(tmp):os.remove(tmp)
            except Exception:pass
    def _output_field_counts(self,doc):
        owners=set();widgets=0;names={}
        for pg in range(doc.page_count):
            for widget in list(doc.load_page(pg).widgets() or []):
                widgets+=1;owner=field_owner(doc,widget.xref,"T")
                owners.add(owner);names.setdefault(widget.field_name or "(unnamed)",set()).add(owner)
        duplicates=sorted(name for name,owner_set in names.items() if len(owner_set)>1)
        return len(owners),widgets,duplicates
    def _preflight_output(self,paths):
        """Validate an output run before makedirs/confirm/temp writes.

        Instruction defects (empty/duplicate selection, blank or
        file output folder, bad suffix, output=input or duplicate
        outputs, input changed on disk, duplicate field names,
        invalid pending geometry/names) reject the whole run
        listing the cause.  Per-item corrupt/zero-page inputs are
        counted skipped/failed; if every item is such, the run is a
        total failure.  Delete-all-fields, zero-field, no-change
        pass-through and inplace runs need one explicit confirm
        stating exactly what will happen.
        """
        require_nonempty(paths,"output: the selected PDFs")
        paths=[os.path.abspath(str(p)) for p in paths]
        seen={};duplicates=[]
        for path in paths:
            key=os.path.normcase(os.path.realpath(path))
            if key in seen:duplicates.append(path)
            seen[key]=path
        if duplicates:
            raise NoOutputError(
                "Duplicate input PDF(s) selected - nothing was "
                "written:\n- "+"\n- ".join(duplicates))
        inplace=bool(self.var_inplace.get())
        outdir=self.var_out.get().strip() if hasattr(self,"var_out") else ""
        suffix=None
        if not inplace:
            if not outdir:
                raise NoOutputError("Choose an output folder.")
            if os.path.exists(outdir) and not os.path.isdir(outdir):
                raise NoOutputError(
                    "The output folder is not a folder: %s"%outdir)
            suffix=_validate_suffix(self.var_suffix.get())
        planned={}
        for path in paths:
            planned[path]=(path if inplace else
                           safe_out(path,outdir,suffix,self.var_over.get()))
        if not inplace:
            all_inputs=list(getattr(self,"files",[]) or [])+paths
            reject_output_collisions(
                [planned[p] for p in paths],all_inputs)
            reject_output_collisions(
                [planned[p]+".__validation_report__.json" for p in paths],
                all_inputs)
        changed=[]
        fingerprints=getattr(self,"_input_fingerprints",{}) or {}
        for path in paths:
            known=fingerprints.get(path)
            if known and os.path.isfile(path):
                st=os.stat(path)
                if (st.st_mtime_ns,st.st_size)!=tuple(known):
                    changed.append(path)
        if changed:
            raise NoOutputError(
                "Input PDF(s) changed on disk since they were "
                "loaded - nothing was written:\n- "
                +"\n- ".join(changed)
                +"\nPending edits refer to the loaded copy, so "
                  "reloading is required before output.")
        viable=[];skipped_empty=[];failed=[]
        info={}
        for path in paths:
            if not os.path.isfile(path):
                failed.append((path,"file does not exist"));continue
            try:
                fresh=open_pdf(path)
                try:
                    if fresh.needs_pass:
                        raise ValueError("password protected")
                    page_count=fresh.page_count
                    original_fields,original_widgets,_dup=self._output_field_counts(fresh)
                finally:
                    fresh.close()
            except Exception as exc:
                failed.append((path,str(exc)));continue
            if page_count<1:
                skipped_empty.append((path,"zero-page PDF"));continue
            live=self.docs.get(path) if hasattr(self,"docs") else None
            if live is not None:
                live_fields,live_widgets,duplicate_names=self._output_field_counts(live)
            else:
                live_fields,live_widgets,duplicate_names=original_fields,original_widgets,[]
            if duplicate_names:
                raise NoOutputError(
                    "Duplicate logical field name(s) in %s: %s. "
                    "Separate fields sharing one name would merge "
                    "values; rename one field before output. "
                    "Nothing was written."
                    %(os.path.basename(path),", ".join(duplicate_names)))
            pending=dict(self.pending.get(path,{})) if hasattr(self,"pending") else {}
            created=list(self.created_widgets.get(path,[])) if hasattr(self,"created_widgets") else []
            deleted=list(self.deleted_widgets.get(path,[])) if hasattr(self,"deleted_widgets") else []
            moves=list(self.widget_page_moves.get(path,[])) if hasattr(self,"widget_page_moves") else []
            # Pending/created instruction defects are knowable now.
            for (pg,xref),change in pending.items():
                if "name" in change:
                    _validate_field_name(change["name"],"New field name")
                if "rect" in change:
                    _validate_widget_rect(change["rect"],None,
                                          "Pending widget rectangle")
                if "type" in change and change["type"] not in FIELD_TYPE_VALUES:
                    raise NoOutputError(
                        "Unknown field type %r in pending changes for %s."
                        %(change["type"],os.path.basename(path)))
            created_names=[]
            for spec in created:
                _validate_field_name(spec.get("field_name"))
                _validate_widget_rect(spec.get("rect"),None,
                                      "Created field rectangle")
                if spec.get("field_type","Text") not in FIELD_TYPE_VALUES:
                    raise NoOutputError(
                        "Unknown field type %r in created fields for %s."
                        %(spec.get("field_type"),os.path.basename(path)))
                if not str(spec.get("operation","")).endswith("same_field"):
                    created_names.append(str(spec.get("field_name")).strip())
            dup_created=sorted({n for n in created_names
                                if created_names.count(n)>1})
            if dup_created:
                raise NoOutputError(
                    "Duplicate created field name(s) for %s: %s. "
                    "Nothing was written."
                    %(os.path.basename(path),", ".join(dup_created)))
            has_changes=bool(pending or created or deleted or moves
                             or path in getattr(self,"calculation_repair_paths",set()))
            info[path]={"page_count":page_count,
                        "original_fields":original_fields,
                        "live_fields":live_fields,
                        "live_widgets":live_widgets,
                        "has_changes":has_changes,
                        "delete_all":bool(original_fields>0 and live_fields==0),
                        "zero_field":bool(live_fields==0),
                        "no_change":not has_changes}
            viable.append(path)
        if not viable:
            details=[]
            for path,reason in skipped_empty:
                details.append("%s: skipped (empty result) - %s"
                               %(os.path.basename(path),reason))
            for path,reason in failed:
                details.append("%s: failed - %s"
                               %(os.path.basename(path),reason))
            raise NoOutputError(
                "Nothing would be written; every selected PDF is "
                "empty or unreadable:\n- "+"\n- ".join(details))
        confirm_lines=[]
        if inplace:
            confirm_lines.append(
                "Inplace output will replace %d original PDF%s. "
                "This cannot be undone after the files are written."
                %(len(viable),"" if len(viable)==1 else "s"))
        for path in viable:
            item=info[path];name=os.path.basename(path)
            if item["delete_all"]:
                confirm_lines.append(
                    "%s: ALL %d field(s) will be removed. The "
                    "output will have 0 fields; filled values will "
                    "vanish (they are NOT flattened into the page)."
                    %(name,item["original_fields"]))
                if inplace:
                    confirm_lines.append(
                        "%s: inplace will overwrite the only filled "
                        "copy with that zero-field PDF."%name)
            elif item["zero_field"]:
                confirm_lines.append(
                    "%s: this PDF has 0 form fields; the output "
                    "will also have 0 fields (pass-through copy)."%name)
            elif item["no_change"]:
                confirm_lines.append(
                    "%s: no changes are pending; the output is a "
                    "pass-through copy with %d field(s) unchanged."
                    %(name,item["live_fields"]))
        for path,reason in skipped_empty:
            confirm_lines.append(
                "%s will be skipped (empty result): %s."
                %(os.path.basename(path),reason))
        for path,reason in failed:
            confirm_lines.append(
                "%s will be counted failed: %s."
                %(os.path.basename(path),reason))
        return {"paths":paths,"viable":viable,"planned":planned,
                "inplace":inplace,"outdir":outdir,"info":info,
                "skipped_empty":skipped_empty,"failed":failed,
                "confirm_lines":confirm_lines}
    def output_paths(self,paths):
        self.flush_pending_editor_changes()
        if getattr(self,"dirty_properties",None):
            self.var_status.set("Output rejected: a property edit was rejected and is still unapplied.")
            return self._themed_message(
                "Nothing was written",
                "A property edit was rejected and is still "
                "unapplied. Fix it before output; nothing was "
                "written.","error")
        try:
            plan=self._preflight_output(paths)
        except Exception as exc:
            self.var_status.set("Output rejected: %s"%exc)
            return self._themed_message(
                "Nothing was written",
                "%s\n\nNothing was written; previous outputs and "
                "originals are untouched."%exc,"error")
        inplace=plan["inplace"];outdir=plan["outdir"]
        if plan["confirm_lines"]:
            message="\n\n".join(plan["confirm_lines"])+"\n\nContinue?"
            if not self._themed_confirm("Confirm output",message):
                self.var_status.set(
                    "Output cancelled; nothing was written. "
                    "Not run: %d."%len(plan["viable"]))
                return {"success":0,"failed":len(plan["failed"]),
                        "skipped_empty":len(plan["skipped_empty"]),
                        "written_invalid":0,
                        "not_run":len(plan["viable"]),"cancelled":True}
        if not inplace and not os.path.isdir(outdir):
            try:os.makedirs(outdir)
            except Exception as exc:
                self.var_status.set("Output folder creation failed: %s"%exc)
                return self._themed_message(
                    "Nothing was written",
                    "Cannot create output folder:\n%s\n\nNothing "
                    "was written."%exc,"error")
        ok=0;fail=len(plan["failed"]);skipped=len(plan["skipped_empty"])
        written_invalid=0;not_run=0;invalid_names=[]
        for path in plan["viable"]:
            out=plan["planned"][path]
            fd,tmp=tempfile.mkstemp(
                prefix=".__form_field_output_",suffix=".pdf",
                dir=os.path.dirname(os.path.abspath(out)))
            os.close(fd)
            try:
                doc=open_pdf(path);changes=dict(self.pending.get(path,{}))
                # Replay widgets created in the editor into the fresh output document.
                live_to_output={}
                for spec in self.created_widgets.get(path,[]):
                    new_xref=self._add_widget_object(doc,spec["page_index"],spec)
                    if str(spec.get("operation","")).endswith("same_field"):
                        source_xref=live_to_output.get(int(spec["source_xref"]),int(spec["source_xref"]))
                        self._attach_widget_to_existing_field(doc,source_xref,new_xref)
                        self._validate_duplicate_structure(doc,spec["page_index"],source_xref,new_xref,True)
                    else:
                        self._validate_duplicate_structure(doc,spec["page_index"],new_xref,new_xref,False)
                    live_to_output[int(spec["live_xref"])]=int(new_xref)
                # Replay cross-page transfers after newly created xrefs are known.
                for move in self.widget_page_moves.get(path,[]):
                    moved_xref=live_to_output.get(int(move["live_xref"]),int(move["live_xref"]))
                    self.move_widget_to_page(doc,move["source_page_index"],move["target_page_index"],moved_xref)
                # Replay deletions of source widgets before applying pending edits.
                for deletion in self.deleted_widgets.get(path,[]):
                    self._delete_widget_structure(doc,int(deletion["page_index"]),int(deletion["xref"]))
                if live_to_output or self.widget_page_moves.get(path):
                    remapped={};move_targets={int(m["live_xref"]):int(m["target_page_index"]) for m in self.widget_page_moves.get(path,[])}
                    for (pg,x),change in changes.items():remapped[(move_targets.get(int(x),pg),live_to_output.get(int(x),int(x)))]=dict(change)
                    changes=remapped
                # A name edit on one Kid means "detach as independent field", not
                # "rename the shared parent". Perform that structural split first.
                rename_items=[((pg,int(xref)),str(change.get("name","")).strip()) for (pg,xref),change in changes.items() if "name" in change and str(change.get("name","")).strip()]
                for (pg,xref),new_name in rename_items:
                    current_owner=field_owner(doc,xref,"T")
                    siblings=self._array_xrefs(doc,current_owner,"Kids") if current_owner!=xref else []
                    if current_owner!=xref and len(siblings)>1:
                        self._detach_widget_to_independent_field(doc,xref,new_name)
                field_keys=set(("name","type","value","flags","maxlen"));widget_keys=set(("rect","font","fontsize","align","text_color","fill_color","border_color","border_width","line_style"))
                field_by_owner={};widget_by_key={}
                for pg in range(doc.page_count):
                    for widget in list(doc.load_page(pg).widgets() or []):
                        direct=dict(changes.get((pg,int(widget.xref)),{}));owner=field_owner(doc,widget.xref,"T")
                        f={k:v for k,v in direct.items() if k in field_keys};w={k:v for k,v in direct.items() if k in widget_keys}
                        if "actions" in direct:
                            f["field_actions"]={k:v for k,v in direct["actions"].items() if k in ("Calculate","Validate","Format","Keystroke")}
                            w["widget_actions"]={k:v for k,v in direct["actions"].items() if k in ("Mouse enter","Mouse exit","Mouse down","Mouse up","Focus","Blur")}
                        if f:field_by_owner.setdefault(owner,{}).update(f)
                        if w:widget_by_key[(pg,int(widget.xref))]=w
                owner_written=set()
                for pg in range(doc.page_count):
                    page=doc.load_page(pg)
                    for widget in list(page.widgets() or []):
                        owner=field_owner(doc,widget.xref,"T");f=field_by_owner.get(owner,{});w=widget_by_key.get((pg,int(widget.xref)),{})
                        if f or w:
                            self.apply_change_to_widget(doc,page,widget,f,w,write_logical=(owner not in owner_written))
                            if f:owner_written.add(owner)
                # If alignment was scoped to every widget in a logical field, mirror /Q on the owner.
                owner_widget_refs={}
                for pg in range(doc.page_count):
                    for widget in list(doc.load_page(pg).widgets() or []):
                        owner_widget_refs.setdefault(field_owner(doc,widget.xref,"T"),set()).add((pg,int(widget.xref)))
                for owner,refs in owner_widget_refs.items():
                    aligned=[widget_by_key[ref]["align"] for ref in refs if ref in widget_by_key and "align" in widget_by_key[ref]]
                    if len(aligned)==len(refs) and aligned and len(set(aligned))==1:
                        doc.xref_set_key(owner,"Q",str(int(aligned[0])))
                # No-change output is pass-through for all form objects and appearances.
                value_was_edited=any("value" in fc for fc in field_by_owner.values())
                calculate_was_edited=any("Calculate" in fc.get("field_actions",{}) for fc in field_by_owner.values())
                appearance_was_edited=bool(widget_by_key)
                repaired_short_fields=repair_missing_short_field_calculations(doc)
                calculation_audit=None
                if path in self.calculation_repair_paths or calculate_was_edited:
                    calculation_audit=check_and_repair_calculation_order(doc,repair=True,recalculate=False)
                else:
                    # Stale /CO (e.g. a deleted calculated owner in a
                    # file loaded with one) is repaired before saving,
                    # never left to fail validation late and silently.
                    co_audit=check_and_repair_calculation_order(doc,repair=False,recalculate=False)
                    if co_audit.get("acroform_xref") and (
                            co_audit.get("stale") or co_audit.get("invalid")
                            or co_audit.get("duplicates")
                            or co_audit.get("missing")):
                        calculation_audit=check_and_repair_calculation_order(doc,repair=True,recalculate=False)
                # A changed Calculate script must be evaluated immediately, even if its source /V did not change.
                # Recalculate the complete /CO sequence after all field/action changes are written.
                recalculated_fields,unsupported_calculations=recalculate_all_fields(doc)
                # Build concrete /AP/N streams only after shared values and calculations
                # reach their final saved values. A shared value edit regenerates every
                # widget of that logical field; a local visual edit regenerates that widget.
                value_owners=set(owner for owner,fc in field_by_owner.items() if "value" in fc)
                calculated_owners=set(int(x) for x in recalculated_fields)
                # Type and flag rewrites change how viewers interpret the widget;
                # their old /AP must be dropped so Acrobat rebuilds the look.
                structure_owners=set(owner for owner,fc in field_by_owner.items() if "type" in fc or "flags" in fc)
                if structure_owners:
                    for pg in range(doc.page_count):
                        page=doc.load_page(pg)
                        for widget in list(page.widgets() or []):
                            if field_owner(doc,widget.xref,"T") in structure_owners:doc.xref_set_key(int(widget.xref),"AP","null")
                        del page
                appearance_property_keys=set(("font","fontsize","align","text_color","fill_color","border_color","border_width","line_style"))
                # Geometry changes invalidate the old /AP BBox as well. Rebuild the
                # text appearance after /Rect is final, otherwise text can be clipped
                # or vanish when Adobe uses the stale appearance dimensions.
                appearance_keys=set(key for key,change in widget_by_key.items() if appearance_property_keys.intersection(change) or "rect" in change)
                # Ensure every effective /DA font is registered before generating AP.
                for pg in range(doc.page_count):
                    for widget in list(doc.load_page(pg).widgets() or []):
                        if field_owner(doc,widget.xref,"T") in value_owners|calculated_owners or (pg,int(widget.xref)) in appearance_keys:
                            dt,dv,ds=inherited_key(doc,widget.xref,"DA");resource,size,color=parse_da(dv)
                            ensure_acroform_font_resource(doc,resource or "Helv")
                generated_appearances=regenerate_text_appearances(
                    doc, owner_xrefs=value_owners|calculated_owners,
                    widget_keys=appearance_keys)
                acro=doc_acroform_xref(doc)
                if acro:
                    # Explicit text appearances are authoritative. Non-text changed widgets,
                    # and any type/flag rewrite, need viewer regeneration.
                    generated_refs={(pg,x) for pg,x,ap in generated_appearances}
                    unresolved=any(key not in generated_refs for key in appearance_keys)
                    doc.xref_set_key(acro,"NeedAppearances","true" if (unresolved or structure_owners) else "false")
                # Existing untouched widget appearances are preserved. /CO is preserved;
                # the targeted repair appends only repaired fields.
                created_output_keys=set()
                for spec in self.created_widgets.get(path,[]):
                    live=int(spec.get("live_xref",-1));mapped=live_to_output.get(live)
                    if mapped:created_output_keys.add((int(spec.get("page_index",0)),int(mapped)))
                all_affected_widgets=set(appearance_keys)|set(changes.keys())|created_output_keys
                all_affected_owners=set(value_owners)|set(calculated_owners)
                for pg,x in all_affected_widgets:
                    try:all_affected_owners.add(field_owner(doc,x,"T"))
                    except Exception:pass
                validation_manifest=build_pdf_validation_manifest(doc,all_affected_owners,all_affected_widgets)
                expected_pages=doc.page_count
                doc.save(tmp,garbage=4,deflate=True,clean=False);doc.close()
                # Temp-verify-rename: page-count verification before
                # the previous output/original is touched.
                verify_pdf_output(tmp,expected_pages=expected_pages)
                validation_result=None
                validation_report_path=out+".__validation_report__.json"
                validation_failed=False
                if self.var_validate_output.get():
                    validation_result=self._validate_and_repair_candidate(tmp,validation_manifest,max_repairs=2)
                    verify_pdf_output(tmp,expected_pages=expected_pages)
                    if not validation_result.get("passed"):
                        validation_failed=True
                        if self.var_block_invalid.get():
                            failed_path=out+".__failed_validation__.pdf"
                            os.replace(tmp,failed_path)
                            self._write_validation_report(validation_report_path,validation_result,validation_manifest)
                            raise RuntimeError("Post-generation validation failed. Candidate kept as %s; report: %s. Previous output untouched."%(os.path.basename(failed_path),os.path.basename(validation_report_path)))
                if inplace:
                    # Windows cannot replace a PDF while the editor still owns an open file handle.
                    live_doc=self.docs.get(path)
                    try:
                        if live_doc:live_doc.close()
                    except Exception:pass
                    self.docs.pop(path,None)
                    try:
                        os.replace(tmp,out)
                    except Exception:
                        # Restore editor access to the untouched original if replacement failed.
                        self.docs[path]=open_pdf(path)
                        raise
                    self._reload_after_inplace_output(path)
                else:
                    os.replace(tmp,out)
                if validation_result is not None:
                    # Report only after the final file is in place, so
                    # a report never describes a stale previous output.
                    self._write_validation_report(validation_report_path,validation_result,validation_manifest)
                if validation_failed:
                    # User chose not to block invalid output: the file
                    # is written, but it is never counted as success.
                    written_invalid+=1;invalid_names.append(os.path.basename(path))
                else:
                    ok+=1
            except Exception as exc:
                fail+=1
                if inplace and path not in self.docs and os.path.exists(path):
                    try:self.docs[path]=open_pdf(path)
                    except Exception:pass
                try:
                    if os.path.exists(tmp):os.remove(tmp)
                except Exception:pass
                self._themed_message("Output failed","%s\n%s"%(os.path.basename(path),exc),"error")
        dest="the original files (in-place)" if inplace else (outdir or "(no folder)")
        summary=("Success: %d\nFailed: %d\nSkipped (empty result): %d\n"
                 "Written but validation failed: %d\nNot run: %d\n\n"
                 "Destination:\n%s"%(ok,fail,skipped,written_invalid,not_run,dest))
        if invalid_names:
            summary+="\n\nValidation failed (written because blocking is off): %s"%", ".join(invalid_names)
        self.var_status.set(
            "Output finished: %d succeeded, %d failed, %d skipped "
            "(empty), %d written-invalid -> %s"
            %(ok,fail,skipped,written_invalid,dest))
        if ok==0 and written_invalid==0:
            self._themed_message(
                "Nothing was written",
                "Nothing was written.\n\n"+summary,"error")
        elif written_invalid or fail or skipped:
            self._themed_message("Output complete with problems",summary,"warning")
        else:
            self._themed_message("Output complete",summary,"info")
        if (ok or written_invalid) and not inplace:self.open_output_folder()
        return {"success":ok,"failed":fail,"skipped_empty":skipped,
                "written_invalid":written_invalid,"not_run":not_run,
                "destination":dest}
    def open_output_folder(self):
        """Reveal the configured output folder in the system file manager."""
        d=self.var_out.get().strip()
        if not d or not os.path.isdir(os.path.expanduser(d)):
            return self._themed_message("Output folder","Folder not found:\n%s"%d,"error")
        try:
            if hasattr(os,"startfile"):os.startfile(os.path.expanduser(d))
            else:subprocess.Popen(["xdg-open",os.path.expanduser(d)])
        except Exception:pass
    def output_selected(self):
        s=self.file_list.curselection()
        if not s and self.current_path:
            # Ctrl+S with no list selection still outputs the visible PDF.
            return self.output_paths([self.current_path])
        if not s:return self._themed_message("No selection","Select one or more input PDFs.","error")
        self.output_paths([self.files[i] for i in s])
    def output_all(self):self.output_paths(list(self.files))
    def close(self):
        if not self.save_settings():
            try:self._themed_message("Settings","Settings could not be saved; the previous settings file is untouched.","warning")
            except Exception:pass
        for d in self.docs.values():
            try:d.close()
            except Exception:pass
        self.destroy()

def main(): App().mainloop()
if __name__=="__main__": main()
