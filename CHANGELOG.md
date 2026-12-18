# Changelog

## v0.1.1

Packaging (one-click installers, then packaged apps) plus
output-verification guards across the whole suite.

- **Output verification:** any operation that would produce no
  output is rejected before it runs, with a message naming the
  cause — removing every page, blank page ranges (no longer
  treated as "all pages"), empty replacement mappings, zero
  copies, empty folder lists, and outputs colliding with queued
  inputs are all refused up front and nothing is written.
  Written PDFs are page-count-verified before replacing the
  previous output; batch items with empty results are skipped
  and reported, total failure is reported distinctly, and the
  batch-print CLI exits non-zero when nothing was queued.

- `install.bat` (Windows) and `install.sh` (macOS/Linux):
  one-click setup — finds Python 3.10+, creates a `.venv` beside
  the scripts, installs `requirements.txt`, creates shortcuts /
  launchers. No admin rights, idempotent. `uninstall.bat` /
  `uninstall.sh` remove what the installer created.
- PyInstaller packaging (`packaging/`): single-executable dispatch
  (`--tool <file>` re-invocation, `--selftest` headless smoke
  test), one-folder builds, placeholder icons from the suite
  palette, Inno Setup script for a per-user Windows installer.
- GitHub Actions release workflow: Windows x64 + ARM64 installer
  `.exe`, macOS arm64 `.dmg`, Linux x86_64 AppImage, attached to
  the GitHub Release on version tags. Builds are unsigned
  (SmartScreen/Gatekeeper first-run notes in the README).
- Folder Creator settings now live beside the executable in
  packaged builds, like the other tools.
- Bug fix: Enhance Scans crashed on startup (`NameError: hint`,
  an orphan line left by the Ghostscript-engine removal). Found
  by the packaged-build smoke test; also present in v0.1.0.

## v0.1.0 — first public release

First GitHub release of the Portable PDF Tools suite: Python source
plus `requirements.txt`, run from source. No installers yet.

Included tools: Form Field Visual Editor, Page Editor, Page Replacer,
Sync Reader, Enhance Scans, Convert Colors, Batch Print (GUI + CLI
engine), Print At Size, and Folder Creator, with a common launcher.

Notes:

- All dependencies are permissively licensed (`pypdf`, `pypdfium2`,
  `Pillow`, `reportlab`); optional extras are in
  `requirements-optional.txt`. Earlier versions of some tools used
  PyMuPDF/Ghostscript; those engines have been replaced (PDFium/pypdf)
  and verified against the originals' output. Batch Print still prints
  through a user-installed SumatraPDF, which is not bundled.
- Convert Colors converts by rendering at the PDF's own resolution and
  applying the chosen ICC profile; output is image-based and live text
  is not preserved. Acrobat-style whole-document profile rules apply.
- Form Field Editor: new fields default to no border and no
  background colour (addable back per field), with a centred checkbox
  tick.
- Known limitations: no no-output operation guards yet, UI not yet
  unified, no packaged installers. See README.

Completed with the help of MS Copilot and Muse.
