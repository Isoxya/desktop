#!/usr/bin/env bash
# Run the Flathub Wine build with the host's dedicated WebStudio prefix.
# The setup/build scripts expect a wine64-compatible command; point WINE at
# this wrapper until the Fedora toolbox toolchain is ready.
set -euo pipefail

PREFIX="${WINEPREFIX:-$HOME/.wine-webstudio}"
export WINEPREFIX="$PREFIX"
export WINEDEBUG="${WINEDEBUG:--all}"

exec flatpak run \
  --filesystem=home \
  --env=WINEPREFIX="$WINEPREFIX" \
  --env=WINEDEBUG="$WINEDEBUG" \
  --command=wine org.winehq.Wine "$@"
