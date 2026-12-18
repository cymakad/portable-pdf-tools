# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Portable PDF Tools (one-folder build).

One-folder (not one-file) on purpose: much faster startup (no
self-extraction of ~100 MB on every launch, and the launcher spawns
a subprocess per tool), friendlier to antivirus scanners, and the
installers (Inno Setup / .dmg / AppImage) provide the single-file
download experience anyway.

Build (from the release root):
    pyinstaller packaging/PortablePDFTools.spec --noconfirm
Output:
    dist/PortablePDFTools/PortablePDFTools[.exe]   (Windows/Linux)
    dist/Portable PDF Tools.app                    (macOS)

Set PPT_CONSOLE=1 to build a console variant for debugging /
--selftest output on Windows (default is windowed).
"""
import os
import sys

SPEC_DIR = os.path.dirname(os.path.abspath(SPEC))
ROOT = os.path.dirname(SPEC_DIR)
CONSOLE = os.environ.get("PPT_CONSOLE") == "1"

from PyInstaller.utils.hooks import collect_all

datas = [
    (os.path.join(ROOT, "tools"), "tools"),
    (os.path.join(ROOT, "launcher.pyw"), "."),
    (os.path.join(ROOT, "VERSION"), "."),
]
binaries = []
hiddenimports = [
    "workbench.core.app_dir_helpers",
    "workbench.core.pdf_engine_helpers",
    "workbench.core.shell_helpers",
    "workbench.core.output_guards",
    # The tools ship as data files, so PyInstaller's analysis never
    # sees their imports. Everything the tools import beyond the
    # entry point's own graph must be listed here (audited from
    # tools/*.pyw + launcher.pyw).
    "tkinter.ttk", "tkinter.filedialog", "tkinter.messagebox",
    "tkinter.simpledialog", "tkinter.font", "tkinter.colorchooser",
    "tkinter.scrolledtext",
    "PIL.Image", "PIL.ImageTk", "PIL.ImageDraw", "PIL.ImageFont",
    "PIL.ImageOps", "PIL.ImageEnhance", "PIL.ImageFilter",
    "PIL.ImageCms", "PIL.ImageChops",
    "pypdf.generic",
    "reportlab.lib.pagesizes", "reportlab.lib.utils",
    "reportlab.pdfbase.pdfmetrics", "reportlab.pdfgen.canvas",
]

# pypdfium2 ships the PDFium native library; collect it wholesale.
for pkg in ("pypdfium2",):
    pkg_datas, pkg_binaries, pkg_hidden = collect_all(pkg)
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hidden

icon = None
if sys.platform == "win32":
    icon = os.path.join(SPEC_DIR, "icons", "icon.ico")
elif sys.platform == "darwin":
    icon = os.path.join(SPEC_DIR, "icons", "icon.icns")
else:
    icon = os.path.join(SPEC_DIR, "icons", "icon.png")

a = Analysis(
    [os.path.join(SPEC_DIR, "app_main.py")],
    pathex=[ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # Optional extras are not bundled; tools fall back cleanly.
        "matplotlib", "fontTools", "tkinterdnd2", "sv_ttk",
        "pdfrw", "PyPDFForm",
        # Never bundle copyleft engines (not dependencies anyway).
        "fitz",
    ],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="PortablePDFTools",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=CONSOLE,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=icon,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="PortablePDFTools",
)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="Portable PDF Tools.app",
        icon=icon,
        bundle_identifier="com.cymakad.portable-pdf-tools",
        info_plist={
            "NSHighResolutionCapable": True,
            "CFBundleShortVersionString": open(
                os.path.join(ROOT, "VERSION")).read().strip(),
        },
    )
