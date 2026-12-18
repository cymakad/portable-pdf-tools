"""Portable PDF Tools - suite launcher.

Lists the tools in tools/ and launches each as a subprocess with the
current Python interpreter (pythonw on Windows when available, so no
console window appears). The working directory is set to tools/ because
several tools keep their settings JSON beside their own file, and
PYTHONPATH is set to this folder so the shared workbench.core package
imports resolve.

Run:
    Windows:  pyw launcher.pyw     (or double-click)
    macOS/Linux:  python3 launcher.pyw
"""
import os
import subprocess
import sys

FROZEN = getattr(sys, "frozen", False)
if FROZEN:
    # Packaged build (PyInstaller): tools/ ships as bundled data
    # under sys._MEIPASS; settings files live beside the executable
    # (see packaging/README-packaging.md for the dispatch design).
    ROOT = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.executable)))
else:
    ROOT = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.join(ROOT, "tools")

TOOLS = [
    {"name": "Form Field Visual Editor", "file": "BatchPdfFormFieldVisualEditor_v1_56.pyw",
     "desc": "Visually edit PDF form fields (AcroForm) on the page - geometry, appearance, values, JavaScript actions."},
    {"name": "Page Editor", "file": "BatchPdfPageEditor_v5_13.pyw",
     "desc": "Organise pages across PDFs: merge, split, reorder, delete, with visual thumbnails and blank-page detection."},
    {"name": "Page Replacer", "file": "BatchPdfPageReplacer_v1_17.pyw",
     "desc": "Replace pages across many PDFs from a replacement-page pool, per-file or shared settings."},
    {"name": "Sync Reader", "file": "BatchPdfSyncReader_v1_00.pyw",
     "desc": "Read several PDFs side by side with synchronised, shiftable page alignment."},
    {"name": "Enhance Scans", "file": "BatchPdfEnhanceScans.pyw",
     "desc": "Batch-clean scanned PDFs: darken, contrast, denoise, sharpen, threshold, white balance."},
    {"name": "Convert Colors", "file": "BatchPdfConvertColors_v2_6.pyw",
     "desc": "Convert PDF colour profiles (grey / black-and-white / sRGB / CMYK). Output is image-based."},
    {"name": "Batch Print", "file": "drag_drop_print_pdf.py",
     "desc": "Drag-and-drop batch PDF printing with presets, copies and greyscale. Needs a user-installed SumatraPDF (Windows). CLI: tools/batch_print_pdf_sumatrapdf.py."},
    {"name": "Print At Size", "file": "print_at_size_v15_4_image_drag_drop.pyw",
     "desc": "Create 100% actual-size PDFs from images, incl. calibrated target-area scaling."},
    {"name": "Folder Creator", "file": "folder_creator_gui.pyw",
     "desc": "Create folder trees in bulk from CSV / TSV / TXT lists."},
]

DARK = {
    "bg": "#0c111d", "panel": "#161b26", "panel_alt": "#1d2433",
    "text": "#f2f4f7", "muted": "#cdd3dc", "accent": "#84caff",
    "button_bg": "#2a3342", "button_hover": "#364153",
    "button_fg": "#f2f4f7", "border": "#6b7488", "danger": "#f97066",
}


def tool_path(tool):
    return os.path.join(TOOLS_DIR, tool["file"])


def python_exe():
    """Current interpreter; pythonw variant on Windows when present."""
    exe = sys.executable or "python"
    if os.name == "nt":
        pythonw = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.exists(pythonw):
            return pythonw
    return exe


def build_launch_command(tool):
    """Return (argv, cwd, env) for launching a tool.

    Source run: a fresh interpreter process on the tool's .pyw file.
    Frozen run: re-invoke this executable with --tool <file>; the
    packaging entry point (packaging/app_main.py) dispatches to the
    bundled tool script. cwd is the executable's folder so settings
    JSON files land beside it, matching the tools' app_dir logic.
    """
    env = dict(os.environ)
    env["PYTHONPATH"] = ROOT + os.pathsep + env.get("PYTHONPATH", "")
    if FROZEN:
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        return [sys.executable, "--tool", tool["file"]], exe_dir, env
    return [python_exe(), tool_path(tool)], TOOLS_DIR, env


def launch(tool):
    """Launch one tool. Returns (ok, message); never raises for a missing file."""
    path = tool_path(tool)
    if not os.path.exists(path):
        return False, ("Cannot launch %s: the tool file is missing:\n%s"
                       % (tool["name"], path))
    argv, cwd, env = build_launch_command(tool)
    try:
        subprocess.Popen(argv, cwd=cwd, env=env)
    except Exception as exc:
        return False, "Cannot launch %s: %s" % (tool["name"], exc)
    return True, "Launched %s (%s)" % (tool["name"], tool["file"])


def main():
    import tkinter as tk
    from tkinter import messagebox

    root = tk.Tk()
    root.title("Portable PDF Tools - Launcher")
    root.configure(bg=DARK["bg"])
    root.geometry("860x640")
    root.minsize(720, 480)

    header = tk.Frame(root, bg=DARK["bg"])
    header.pack(fill="x", padx=16, pady=(14, 4))
    tk.Label(header, text="Portable PDF Tools", bg=DARK["bg"], fg=DARK["text"],
             font=("Segoe UI", 17, "bold")).pack(anchor="w")
    tk.Label(header, text="One launcher for all the tools. Everything runs "
                          "locally - files never leave this computer.",
             bg=DARK["bg"], fg=DARK["muted"], font=("Segoe UI", 9)).pack(anchor="w")

    status = tk.Label(root, text="", bg=DARK["bg"], fg=DARK["accent"],
                      font=("Segoe UI", 9), anchor="w")
    status.pack(fill="x", padx=16, pady=(2, 8), side="bottom")

    list_frame = tk.Frame(root, bg=DARK["bg"])
    list_frame.pack(fill="both", expand=True, padx=16, pady=(0, 8))

    def on_launch(tool):
        ok, msg = launch(tool)
        status.config(text=msg if ok else msg.split("\n")[0],
                      fg=DARK["accent"] if ok else DARK["danger"])
        if not ok:
            messagebox.showerror("Portable PDF Tools", msg, parent=root)

    for tool in TOOLS:
        exists = os.path.exists(tool_path(tool))
        row = tk.Frame(list_frame, bg=DARK["panel"] if exists else DARK["panel_alt"],
                       highlightbackground=DARK["border"], highlightthickness=1)
        row.pack(fill="x", pady=3)
        text_frame = tk.Frame(row, bg=row["bg"])
        text_frame.pack(side="left", fill="both", expand=True, pady=5)
        tk.Label(text_frame, text=tool["name"], bg=row["bg"], fg=DARK["text"],
                 font=("Segoe UI", 11, "bold"), anchor="w").pack(fill="x")
        tk.Label(text_frame, text=tool["desc"] if exists else
                 tool["desc"] + "  [FILE MISSING: " + tool["file"] + "]",
                 bg=row["bg"], fg=DARK["muted"] if exists else DARK["danger"],
                 font=("Segoe UI", 8), anchor="w", wraplength=640,
                 justify="left").pack(fill="x")
        btn = tk.Button(row, text="Launch", width=10,
                        bg=DARK["button_bg"], fg=DARK["button_fg"],
                        activebackground=DARK["button_hover"],
                        activeforeground=DARK["button_fg"],
                        font=("Segoe UI", 9, "bold"), relief="flat",
                        command=lambda t=tool: on_launch(t))
        btn.pack(side="right", padx=10, pady=8)

    root.mainloop()


if __name__ == "__main__":
    main()
