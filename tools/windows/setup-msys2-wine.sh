#!/usr/bin/env bash
# Install MSYS2 UCRT64 and the GTK4/PyGObject toolchain inside a dedicated
# Wine prefix.  Run from Linux; no Windows machine is needed for this step.
set -euo pipefail

PREFIX="${WINEPREFIX:-$HOME/.wine-webstudio}"
ARCH="${WINEARCH:-win64}"
MSYS2_INSTALLER="${MSYS2_INSTALLER:-$HOME/Downloads/msys2-x86_64-latest.exe}"
WINE="${WINE:-wine64}"

if ! command -v "$WINE" >/dev/null 2>&1; then
  echo "Wine is required: install wine (or set WINE)." >&2
  exit 1
fi
if [ ! -f "$MSYS2_INSTALLER" ]; then
  echo "Download the MSYS2 installer to $MSYS2_INSTALLER first." >&2
  exit 1
fi

mkdir -p "$(dirname "$PREFIX")"
WINEPREFIX="$PREFIX" WINEARCH="$ARCH" "$WINE" wineboot --init

# Quiet, unattended MSYS2 install into C:\msys64.
WINEPREFIX="$PREFIX" "$WINE" "$MSYS2_INSTALLER" \
  in --confirm-command --accept-messages --root C:/msys64

BASH="C:\\msys64\\usr\\bin\\bash.exe"
pac() {
  WINEPREFIX="$PREFIX" "$WINE" "$BASH" -lc "$1"
}

# Refresh CA certificates and keys, then install the UCRT64 stack.
pac "pacman-key --init && pacman-key --populate msys2 || true"
pac "pacman -Syu --noconfirm --needed ca-certificates"
pac "pacman -S --noconfirm --needed \
  mingw-w64-ucrt-x86_64-toolchain \
  mingw-w64-ucrt-x86_64-python \
  mingw-w64-ucrt-x86_64-pygobject \
  mingw-w64-ucrt-x86_64-gtk4 \
  mingw-w64-ucrt-x86_64-libadwaita \
  mingw-w64-ucrt-x86_64-adwaita-icon-theme \
  mingw-w64-ucrt-x86_64-gdk-pixbuf2 \
  mingw-w64-ucrt-x86_64-librsvg \
  mingw-w64-ucrt-x86_64-shared-mime-info \
  mingw-w64-ucrt-x86_64-hicolor-icon-theme \
  mingw-w64-ucrt-x86_64-nsis"

echo "MSYS2 UCRT64 is ready in $PREFIX"
