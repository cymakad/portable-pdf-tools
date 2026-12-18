"""Shared helper for the Portable PDF Tools suite (see README.md)."""
import re

_PDF_DO_RE = re.compile(rb"/([^\s/<>\[\](){}%]+)\s+Do(?![A-Za-z0-9])")
_PDF_ANY_REF_RE = re.compile(r"(\d+)\s+0\s+R")

def _drawn_names(stream):
    """Resource names used by Do operators in one content stream."""
    try:
        return set(m.group(1).decode("latin-1")
                   for m in _PDF_DO_RE.finditer(stream or b""))
    except Exception:
        return set()

def _content_drawn_names(doc, content_xrefs):
    names = set()
    for xref in content_xrefs or []:
        try:
            if doc.xref_is_stream(xref):
                names |= _drawn_names(doc.xref_stream(xref))
        except Exception:
            pass
    return names

def _inherited_drawn_names(doc, entries, depth=0):
    """Names drawn inside kept form XObjects that inherit the owner resources."""
    if depth > 8:
        return set()
    names = set()
    by_name = dict(entries)
    for name, xref in entries:
        try:
            if doc.xref_get_key(xref, "Subtype")[1] != "/Form":
                continue
            if doc.xref_get_key(xref, "Resources")[0] not in ("null", "none"):
                continue  # draws resolve against the form's own resources
            used = _drawn_names(doc.xref_stream(xref))
        except Exception:
            continue
        names |= used
        children = [(child, by_name[child]) for child in used if child in by_name]
        if children:
            names |= _inherited_drawn_names(doc, children, depth + 1)
    return names

def _shared_resource_counts(doc):
    """Count pages sharing each indirect /Resources or /XObject dictionary."""
    resource_count = {}
    xobject_count = {}
    for page in doc:
        try:
            kind, value = doc.xref_get_key(page.xref, "Resources")
        except Exception:
            continue
        try:
            if kind == "xref":
                res_xref = int(value.split()[0])
                resource_count[res_xref] = resource_count.get(res_xref, 0) + 1
                xo_kind, xo_value = doc.xref_get_key(res_xref, "XObject")
            elif kind == "dict":
                xo_kind, xo_value = doc.xref_get_key(page.xref, "Resources/XObject")
            else:
                continue
        except Exception:
            continue
        if xo_kind == "xref":
            xo_xref = int(xo_value.split()[0])
            xobject_count[xo_xref] = xobject_count.get(xo_xref, 0) + 1
    return resource_count, xobject_count

def _resource_dict_text(entries):
    return "<< " + " ".join("/%s %d 0 R" % (name, xref)
                            for name, xref in entries) + " >>"


def _appearance_drawn_names(doc, page):
    """Names drawn by annotation appearances that fall back to page resources.

    Appearance streams with their own /Resources are left alone, but a stream
    without one resolves names against the page resources, so those names must
    be kept.
    """
    names = set()
    try:
        kind, value = doc.xref_get_key(page.xref, "Annots")
    except Exception:
        return names
    if kind != "array":
        return names
    for annot_xref in [int(x) for x in _PDF_ANY_REF_RE.findall(value or "")]:
        for key in ("AP/N", "AP/R", "AP/D"):
            try:
                ap_kind, ap_value = doc.xref_get_key(annot_xref, key)
            except Exception:
                continue
            refs = []
            if ap_kind == "xref":
                refs = [int(ap_value.split()[0])]
            elif ap_kind in ("dict", "array"):
                refs = [int(x) for x in _PDF_ANY_REF_RE.findall(ap_value or "")]
            for stream_xref in refs:
                try:
                    if doc.xref_get_key(stream_xref, "Resources")[0] not in ("null", "none"):
                        continue
                    names |= _drawn_names(doc.xref_stream(stream_xref))
                except Exception:
                    pass
    return names
