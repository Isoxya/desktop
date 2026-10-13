#!/usr/bin/env bash
# Install MSYS2 UCRT64 and the GTK4/PyGObject toolchain inside a dedicated
# Wine prefix.  Run from Linux; no Windows machine is needed for this step.
#
# Flatpak Wine cannot finish the MSYS2 installer's final ``bash --login``
# check, but the installed pacman.exe works.  This script therefore drives
# pacman directly instead of going through an MSYS2 shell.  The Wine test
# prefix deliberately skips package signatures: pacman-key needs the same
# hanging bash.  A real Windows MSYS2 install should keep signatures enabled.
set -euo pipefail

PREFIX="${WINEPREFIX:-$HOME/.wine-webstudio}"
ARCH="${WINEARCH:-win64}"
MSYS2_INSTALLER="${MSYS2_INSTALLER:-$HOME/Downloads/msys2-x86_64-latest.exe}"
WINE="${WINE:-wine64}"
MSYS2_ROOT='C:\msys64'
PACMAN='C:\msys64\usr\bin\pacman.exe'
PACMAN_CONF="$PREFIX/drive_c/msys64/etc/pacman.conf"

if ! command -v "$WINE" >/dev/null 2>&1; then
  echo "Wine is required: install wine (or set WINE)." >&2
  echo "For the Flatpak build, set WINE=tools/windows/wine-flatpak.sh." >&2
  exit 1
fi

run_wine() {
  WINEPREFIX="$PREFIX" WINEARCH="$ARCH" "$WINE" "$@"
}

mkdir -p "$(dirname "$PREFIX")"
run_wine wineboot --init

if [ ! -f "$PREFIX/drive_c/msys64/usr/bin/pacman.exe" ]; then
  if [ ! -f "$MSYS2_INSTALLER" ]; then
    echo "Download the MSYS2 installer to $MSYS2_INSTALLER first." >&2
    exit 1
  fi
  # The installer may exit non-zero after installing because its final
  # bash.exe check hangs under Flatpak Wine.  pacman is what matters here.
  run_wine "$MSYS2_INSTALLER" \
    in --confirm-command --accept-messages --root "$MSYS2_ROOT" || true
fi

if [ ! -f "$PREFIX/drive_c/msys64/usr/bin/pacman.exe" ]; then
  echo "MSYS2 was not installed in $PREFIX." >&2
  exit 1
fi

if [ -f "$PACMAN_CONF" ]; then
  cp -n "$PACMAN_CONF" "$PACMAN_CONF.bak" 2>/dev/null || true
  sed -i 's/^SigLevel.*/SigLevel = Never/' "$PACMAN_CONF"
fi
rm -f "$PREFIX/drive_c/msys64/var/lib/pacman/db.lck"

pacman() {
  run_wine "$PACMAN" "$@"
}

pacman -Sy --noconfirm --disable-download-timeout
pacman -S --noconfirm --needed --disable-download-timeout \
  mingw-w64-ucrt-x86_64-python \
  mingw-w64-ucrt-x86_64-python-gobject \
  mingw-w64-ucrt-x86_64-gtk4 \
  mingw-w64-ucrt-x86_64-libadwaita \
  mingw-w64-ucrt-x86_64-adwaita-icon-theme \
  mingw-w64-ucrt-x86_64-gdk-pixbuf2 \
  mingw-w64-ucrt-x86_64-librsvg \
  mingw-w64-ucrt-x86_64-shared-mime-info \
  mingw-w64-ucrt-x86_64-hicolor-icon-theme \
  mingw-w64-ucrt-x86_64-nsis \
  mingw-w64-ucrt-x86_64-python-urllib3 \
  mingw-w64-ucrt-x86_64-python-pillow \
  mingw-w64-ucrt-x86_64-cantarell-fonts

echo "MSYS2 UCRT64 is ready in $PREFIX"
