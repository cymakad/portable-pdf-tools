"""Packaged entry point for Portable PDF Tools (PyInstaller).

Dispatch design
---------------
One executable serves the whole suite:

    PortablePDFTools                  -> launcher window
    PortablePDFTools --tool <file>    -> run one bundled tool
    PortablePDFTools --selftest       -> headless smoke test, exit 0/1

The launcher spawns tools as subprocesses. In a source run that is
``[python, tools/<file>.pyw]``; in the frozen build there is no
separate interpreter or loose .pyw to point at, so the launcher
re-invokes this same executable with ``--tool <file>`` and this
module runs the bundled script in-process via runpy with
``__name__ == "__main__"`` and ``__file__`` set to the bundled path,
exactly as if it had been launched directly. Each tool still gets
its own process, so a tool crash cannot take the launcher down and
multiple tools can run side by side, matching source behaviour.

Layout assumptions (see PortablePDFTools.spec): ``tools/`` and
``launcher.pyw`` ship as bundled data. Frozen: they live under
``sys._MEIPASS``. Source run of this file (for testing): they live
in the release root, i.e. the parent of this packaging/ folder.
Settings JSON files are written beside the executable (the tools'
app_dir helpers already do this when ``sys.frozen`` is set), so the
installers use per-user locations that are writable without admin
rights.

SumatraPDF is never bundled (GPL); Batch Print discovers a
user-installed copy at runtime, frozen or not.
"""
import os
import runpy
import sys

FROZEN = getattr(sys, "frozen", False)


def bundle_root():
    if FROZEN:
        return getattr(sys, "_MEIPASS",
                       os.path.dirname(os.path.abspath(sys.executable)))
    # packaging/app_main.py -> release root is one level up
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


ROOT = bundle_root()
TOOLS_DIR = os.path.join(ROOT, "tools")


def _prepare_path():
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)


def run_tool(filename, args):
    """Run one bundled tool script as __main__. Returns exit code."""
    # Only bare filenames from our own tools/ folder are accepted;
    # this is a dispatch table, not a general script runner.
    if os.path.basename(filename) != filename:
        print("Invalid tool name: %r" % filename, file=sys.stderr)
        return 2
    path = os.path.join(TOOLS_DIR, filename)
    if not os.path.isfile(path):
        print("Tool not found: %s" % path, file=sys.stderr)
        return 2
    _prepare_path()
    # Sibling imports between tools (e.g. Batch Print GUI importing
    # its CLI engine) resolve from the tools folder, matching the
    # source run where cwd/sys.path[0] is tools/.
    if TOOLS_DIR not in sys.path:
        sys.path.insert(0, TOOLS_DIR)
    sys.argv = [path] + list(args)
    try:
        runpy.run_path(path, run_name="__main__")
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 0
    return 0


def run_launcher():
    _prepare_path()
    path = os.path.join(ROOT, "launcher.pyw")
    sys.argv = [path]
    runpy.run_path(path, run_name="__main__")
    return 0


def selftest():
    """Headless smoke test: deps import, tools present, engines work."""
    _prepare_path()
    failures = []

    def check(name, fn):
        try:
            fn()
            print("  [OK] %s" % name)
        except Exception as exc:  # noqa: BLE001 - report, don't crash
            failures.append(name)
            print("  [FAIL] %s: %s" % (name, exc))

    print("Portable PDF Tools selftest (frozen=%s, root=%s)" % (FROZEN, ROOT))

    def _deps():
        import PIL  # noqa: F401
        import pypdf  # noqa: F401
        import pypdfium2  # noqa: F401
        import reportlab  # noqa: F401
        import tkinter  # noqa: F401
        from workbench.core import app_dir_helpers  # noqa: F401
        from workbench.core import output_guards  # noqa: F401
    check("dependencies import (pypdf/pypdfium2/Pillow/reportlab/tkinter/core)", _deps)

    def _tools_present():
        expected = [
            "BatchPdfFormFieldVisualEditor_v1_56.pyw",
            "BatchPdfPageEditor_v5_13.pyw",
            "BatchPdfPageReplacer_v1_17.pyw",
            "BatchPdfSyncReader_v1_00.pyw",
            "BatchPdfEnhanceScans.pyw",
            "BatchPdfConvertColors_v2_6.pyw",
            "drag_drop_print_pdf.py",
            "batch_print_pdf_sumatrapdf.py",
            "print_at_size_v15_4_image_drag_drop.pyw",
            "folder_creator_gui.pyw",
        ]
        missing = [f for f in expected
                   if not os.path.isfile(os.path.join(TOOLS_DIR, f))]
        if missing:
            raise AssertionError("missing tools: %s" % ", ".join(missing))
        if not os.path.isfile(os.path.join(ROOT, "launcher.pyw")):
            raise AssertionError("launcher.pyw missing")
    check("all 10 tool files + launcher present", _tools_present)

    def _pdf_roundtrip():
        import io
        from pypdf import PdfReader, PdfWriter
        writer = PdfWriter()
        writer.add_blank_page(width=595, height=842)
        buf = io.BytesIO()
        writer.write(buf)
        buf.seek(0)
        reader = PdfReader(buf)
        assert len(reader.pages) == 1
    check("pypdf write/read round-trip", _pdf_roundtrip)

    def _pdfium_render():
        import io
        import pypdfium2 as pdfium
        from pypdf import PdfWriter
        writer = PdfWriter()
        writer.add_blank_page(width=200, height=200)
        buf = io.BytesIO()
        writer.write(buf)
        pdf = pdfium.PdfDocument(buf.getvalue())
        page = pdf[0]
        bitmap = page.render(scale=1.0)
        assert bitmap.width == 200 and bitmap.height == 200, (
            bitmap.width, bitmap.height)
    check("PDFium render (native library loads)", _pdfium_render)

    if failures:
        print("SELFTEST FAILED: %s" % ", ".join(failures))
        return 1
    print("SELFTEST PASS")
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["--selftest"]:
        return selftest()
    if argv[:1] == ["--tool"]:
        if len(argv) < 2:
            print("Usage: --tool <tool-file> [args...]", file=sys.stderr)
            return 2
        return run_tool(argv[1], argv[2:])
    if argv[:1] in (["--help"], ["-h"]):
        print(__doc__)
        return 0
    return run_launcher()


if __name__ == "__main__":
    sys.exit(main())
