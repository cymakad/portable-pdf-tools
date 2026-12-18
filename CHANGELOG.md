# Changelog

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
