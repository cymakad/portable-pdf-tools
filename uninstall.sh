#!/usr/bin/env bash
# Portable PDF Tools - uninstaller (macOS / Linux)
# Removes the .venv, run scripts and Linux menu entry created
# by install.sh. Tool settings JSON files in tools/ are kept
# unless you delete this whole folder yourself.
set -eu
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "This removes the Portable PDF Tools .venv and launchers in:"
echo "  $ROOT"
printf "Continue? [y/N] "
read -r CONFIRM
case "$CONFIRM" in
    y|Y) ;;
    *) echo "Cancelled."; exit 0 ;;
esac

rm -rf "$ROOT/.venv"
rm -f "$ROOT/portable-pdf-tools.sh" "$ROOT/Portable-PDF-Tools.command"
rm -f "$HOME/.local/share/applications/portable-pdf-tools.desktop"

echo
echo "Done. To remove everything else, delete this folder:"
echo "  $ROOT"
