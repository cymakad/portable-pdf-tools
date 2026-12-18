#!/usr/bin/env bash
# ============================================================
#  Portable PDF Tools - one-click installer (macOS / Linux)
#
#  What it does (no sudo, everything stays in this folder):
#    1. Finds Python 3.10+ and checks tkinter is available
#    2. Creates a .venv beside this script (kept if it exists)
#    3. Installs requirements.txt into that venv
#    4. Creates a run script (portable-pdf-tools.sh; on macOS
#       also a double-clickable Portable-PDF-Tools.command;
#       on Linux also a .desktop menu entry)
#  Re-running is safe: it updates dependencies in place and
#  does not touch your settings files.
#  Uninstall: run ./uninstall.sh, or just delete this folder.
# ============================================================
set -eu
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"
OS="$(uname -s)"

echo
echo " Portable PDF Tools - installer"
echo " =============================="
echo " Folder: $ROOT"
echo

# ---- 1. Find Python 3.10+ ------------------------------------
PY=""
for cand in python3 python; do
    if command -v "$cand" >/dev/null 2>&1; then
        if "$cand" -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' 2>/dev/null; then
            PY="$cand"
            break
        fi
    fi
done
if [ -z "$PY" ]; then
    echo " [ERROR] Python 3.10 or newer was not found."
    echo
    if [ "$OS" = "Darwin" ]; then
        echo " Install it from https://www.python.org/downloads/macos/"
        echo " (or: brew install python) then run ./install.sh again."
    else
        echo " Install it with your package manager, e.g.:"
        echo "   Debian/Ubuntu: sudo apt install python3 python3-venv python3-tk"
        echo "   Fedora:        sudo dnf install python3 python3-tkinter"
        echo "   Arch:          sudo pacman -S python tk"
        echo " then run ./install.sh again."
    fi
    exit 1
fi
echo " [OK] Using Python: $PY ($("$PY" --version 2>&1))"

# tkinter check (the GUIs need it; it is a system component,
# pip cannot install it)
if ! "$PY" -c 'import tkinter' 2>/dev/null; then
    echo " [ERROR] Python's tkinter module is missing - the tool"
    echo " windows cannot open without it."
    echo
    if [ "$OS" = "Darwin" ]; then
        echo " The python.org installer includes tkinter. If you used"
        echo " Homebrew: brew install python-tk"
    else
        echo " Install it with your package manager, e.g.:"
        echo "   Debian/Ubuntu: sudo apt install python3-tk"
        echo "   Fedora:        sudo dnf install python3-tkinter"
        echo "   Arch:          sudo pacman -S tk"
    fi
    echo " then run ./install.sh again."
    exit 1
fi
echo " [OK] tkinter available"

# ---- 2. Create venv (idempotent) -----------------------------
if [ -x "$ROOT/.venv/bin/python" ]; then
    echo " [OK] Existing .venv found - reusing it."
else
    echo " Creating virtual environment in .venv ..."
    if ! "$PY" -m venv "$ROOT/.venv"; then
        echo " [ERROR] Could not create the virtual environment."
        if [ "$OS" != "Darwin" ]; then
            echo " On Debian/Ubuntu you may need: sudo apt install python3-venv"
        fi
        exit 1
    fi
fi
VPY="$ROOT/.venv/bin/python"

# ---- 3. Install dependencies ---------------------------------
echo " Installing dependencies from requirements.txt ..."
"$VPY" -m pip install --upgrade pip
"$VPY" -m pip install -r "$ROOT/requirements.txt"

# ---- 4. Run script -------------------------------------------
cat > "$ROOT/portable-pdf-tools.sh" <<EOF
#!/usr/bin/env bash
# Portable PDF Tools launcher - created by install.sh
cd "$ROOT"
exec "$ROOT/.venv/bin/python" "$ROOT/launcher.pyw" "\$@"
EOF
chmod +x "$ROOT/portable-pdf-tools.sh"
echo " [OK] Created portable-pdf-tools.sh"

if [ "$OS" = "Darwin" ]; then
    cat > "$ROOT/Portable-PDF-Tools.command" <<EOF
#!/usr/bin/env bash
cd "$ROOT"
exec "$ROOT/.venv/bin/python" "$ROOT/launcher.pyw"
EOF
    chmod +x "$ROOT/Portable-PDF-Tools.command"
    echo " [OK] Created Portable-PDF-Tools.command (double-click to run)"
else
    # Linux desktop menu entry (best effort, per-user)
    APPDIR="$HOME/.local/share/applications"
    mkdir -p "$APPDIR"
    cat > "$APPDIR/portable-pdf-tools.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Portable PDF Tools
Comment=100% local PDF utilities - files never leave this computer
Exec="$ROOT/portable-pdf-tools.sh"
Path=$ROOT
Terminal=false
Categories=Office;Utility;
EOF
    chmod +x "$APPDIR/portable-pdf-tools.desktop" || true
    echo " [OK] Created menu entry: $APPDIR/portable-pdf-tools.desktop"
fi

echo
echo " ============================================================"
echo "  Install complete."
if [ "$OS" = "Darwin" ]; then
    echo "  Run it by double-clicking Portable-PDF-Tools.command"
    echo "  in this folder, or: ./portable-pdf-tools.sh"
else
    echo "  Run it from your applications menu (Portable PDF Tools)"
    echo "  or: ./portable-pdf-tools.sh"
fi
echo "  Everything runs locally - your files never leave"
echo "  this computer."
echo " ============================================================"
echo
