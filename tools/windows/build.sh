#!/usr/bin/env bash
# Build a portable WebStudio runtime under Wine/MSYS2, then wrap it in an
# NSIS installer.  Run from the repository root on Linux.
set -euo pipefail

PREFIX="${WINEPREFIX:-$HOME/.wine-webstudio}"
WINE="${WINE:-wine64}"
BASH="C:\\msys64\\usr\\bin\\bash.exe"
SOURCE_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
BUILD_DIR="${BUILD_DIR:-C:/build/webstudio}"

pac() {
  WINEPREFIX="$PREFIX" "$WINE" "$BASH" -lc "$1"
}

# Z: maps to the Linux filesystem inside MSYS2.
pac "rm -rf '$BUILD_DIR' && mkdir -p '$BUILD_DIR'"
pac "cp -r /z${SOURCE_DIR}/* '$BUILD_DIR/'"
pac "cd '$BUILD_DIR' && python -m compileall -q webstudio"
pac "cd '$BUILD_DIR' && PYTHONPATH='$BUILD_DIR' python -m unittest discover -s tests -t ."

# The NSIS script and runtime payload are built from the same tree.
pac "cd '$BUILD_DIR' && makensis packaging/windows/webstudio.nsi"

echo "Installer written under $BUILD_DIR/packaging/windows"
