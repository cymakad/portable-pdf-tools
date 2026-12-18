# Portable PDF Tools

**100% local. Your files never leave your computer.**

A suite of small GUI tools for everyday PDF work — form fields, page
organising, scan cleanup, colour conversion, batch printing and more.

Every tool in this suite runs **entirely on your own machine**:

- **No uploads** — your PDFs are never sent to any server, cloud
  service, or online converter
- **No account, no sign-in, no subscription**
- **No telemetry, no tracking, no analytics**
- **Works fully offline** — once installed, no internet connection
  is needed or used; the tools contain no network code at all

If a document is confidential — contracts, exam papers, medical or
financial records — it stays exactly where it is: on your disk,
processed locally, written back locally.

Completed with the help of MS Copilot and Muse.

## Tools

| Tool | What it does |
|---|---|
| **Form Field Visual Editor** | Visually edit PDF form fields (AcroForm) on the page — geometry, appearance, values, JavaScript actions. New fields default to no border and no background colour (addable back per field); checkbox tick is centred. |
| **Page Editor** | Organise pages across PDFs: merge, split, reorder, delete, with visual thumbnails and blank-page detection. |
| **Page Replacer** | Replace pages across many PDFs from a replacement-page pool, per-file or shared settings. |
| **Sync Reader** | Read several PDFs side by side with synchronised, shiftable page alignment. |
| **Enhance Scans** | Batch-clean scanned PDFs: darken, contrast, denoise, sharpen, threshold, white balance. |
| **Convert Colors** | Convert a document's colour profile — grey, black-and-white, sRGB, or CMYK with your own ICC profile — following Acrobat-style rules (a grey document can only convert to grey/B/W, decided per whole document). **Output is image-based: pages are rendered at the PDF's own resolution, so live text is not preserved.** |
| **Batch Print** | Drag-and-drop batch PDF printing with presets, copies and greyscale. **Windows only, and needs a user-installed [SumatraPDF](https://www.sumatrapdfreader.org/)** (not bundled — see below). A command-line engine is included: `tools/batch_print_pdf_sumatrapdf.py`. |
| **Print At Size** | Create 100% actual-size PDFs from images, including calibrated target-area scaling. |
| **Folder Creator** | Create folder trees in bulk from CSV / TSV / TXT lists. |

Not included in this release: a Word-conversion tool from the original
set is held back because its output is page images inside a DOCX (no
live text), which the name would overpromise.

## Install

Requires **Python 3.10 or newer** (developed and tested on 3.12) with
tkinter, which is included in the standard python.org installers for
Windows and macOS. On Debian/Ubuntu you may need `sudo apt install
python3-tk`.

```bash
git clone https://github.com/cymakad/portable-pdf-tools.git
cd portable-pdf-tools
pip install -r requirements.txt
```

Core dependencies are only permissively licensed packages: `pypdf`,
`pypdfium2` (PDFium), `Pillow`, and `reportlab`. Optional extras
(drag-and-drop, themes, font enumeration) are listed in
`requirements-optional.txt`; every tool runs without them.

## Run

Launcher (all tools in one window):

```bash
python launcher.pyw        # Windows: pyw launcher.pyw, or double-click
```

Or run any tool directly:

```bash
python tools/BatchPdfPageEditor_v5_13.pyw
python tools/folder_creator_gui.pyw
python tools/batch_print_pdf_sumatrapdf.py --help   # CLI print engine
```

Each tool keeps its settings in a JSON file beside its own script in
`tools/`, created on first run.

### Batch Print and SumatraPDF

Printing is done through SumatraPDF's command line. SumatraPDF is
GPL-licensed, so it is **not bundled** with this MIT-licensed suite.
Install it yourself from <https://www.sumatrapdfreader.org/>; Batch
Print looks for it next to the script, in the standard Program Files
locations, or at a `sumatra_path` you set in its config. All other
tools work without it, on Windows, macOS and Linux.

## Known limitations (v0.1.0)

This is a first public release of a long-used personal toolset. Honest
notes:

- **No output guards yet.** Some operations can still produce an empty
  or no-op result without warning (for example, removing every page in
  Page Editor). A verification layer that rejects no-output operations
  before they run is planned.
- **UI is functional, not unified.** Each tool keeps its own window
  style; a generalised UI with icons is planned.
- **No installers yet.** Source + `pip install -r requirements.txt`
  only. Windows/macOS/Linux packaged builds are planned.
- Convert Colors output is image-based (see the tool table) — by
  design, and stated in the tool itself.
- The PDF/A preset in Convert Colors is labelled "PDF/A-2b-style" and
  is **not validated** against a PDF/A validator.

## Licence

MIT — see [LICENSE](LICENSE). Copyright (c) 2026 Victor Mak.

Third-party dependencies keep their own licences (pypdf: BSD,
pypdfium2/PDFium: BSD/Apache, Pillow: HPND, reportlab: BSD).
SumatraPDF, if you install it for Batch Print, is GPL-licensed and
separate from this suite.
