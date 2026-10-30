#!/usr/bin/env bash
# Build the Windows release payload, portable ZIP and NSIS installer.
#
# The runtime is assembled from the MSYS2 UCRT64 prefix inside a Wine prefix.
# Nothing is written into the checkout; the staging tree lives under
# C:\build\webstudio-release inside the Wine prefix and is removed on exit.
#
# This is the Wine fallback used by `tools/build-release.sh --with-wine`.
# Native Windows builds should use tools/windows/build.bat instead.  It can
# also be run directly:
#
#   tools/windows/build.sh --wine tools/windows/wine-flatpak.sh
#
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SOURCE="$ROOT"
OUTPUT="$ROOT/dist"
WORK="$ROOT/.build-windows"
VERSION=""
WINE="${WINE:-}"
WINEPREFIX="${WINEPREFIX:-$HOME/.wine-webstudio}"
WEBVIEW2_LOADER="${WEBVIEW2_LOADER_PATH:-}"
WEBVIEW2_BOOTSTRAPPER="${WEBVIEW2_BOOTSTRAPPER_PATH:-}"
RUN_TESTS=0
KEEP_WORK=0
MAKE_PORTABLE=1
MAKE_INSTALLER=1

# Pinned Microsoft.Web.WebView2 NuGet package.  The loader is redistributable
# and tiny; the actual Evergreen runtime is installed by Microsoft separately.
WEBVIEW2_VERSION="1.0.4370.26"
WEBVIEW2_NUPKG_SHA256="1c0dacac84b70109b3fd42f90c53a0ba942abc3a87590d7a4e0ccd86e4a06cf4"
WEBVIEW2_LOADER_SHA256="37996d81f0f3a13e93549f74f722fce25d70b00e93e4a470c34b75d7231bfd1d"
WEBVIEW2_URL="https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/$WEBVIEW2_VERSION/microsoft.web.webview2.$WEBVIEW2_VERSION.nupkg"

BUILD_DIR_MSYS="/c/build/webstudio-release"
BUILD_DIR_WIN="C:/build/webstudio-release"
STAGE_MSYS="$BUILD_DIR_MSYS/stage/WebStudio"
STAGE_PARENT_MSYS="$BUILD_DIR_MSYS/stage"
STAGE_PARENT_LINUX="$WINEPREFIX/drive_c/build/webstudio-release/stage"
STAGE_LINUX="$STAGE_PARENT_LINUX/WebStudio"
BASH_EXE='C:\msys64\usr\bin\bash.exe'

log() { printf '\n==> %s\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }

usage() {
  cat <<'EOF'
Build the Windows installer and portable ZIP.

Usage:
  tools/windows/build.sh [options]

Options:
  --source DIR             Source tree (default: repository root)
  --output DIR             Artifact directory (default: ./dist)
  --work DIR               Temporary build directory (default: ./.build-windows)
  --version VERSION        Release version (default: read from webstudio/__init__.py)
  --wine COMMAND           Wine command (default: $WINE, wine64, or the Flatpak wrapper)
  --wineprefix DIR         Wine prefix (default: $WINEPREFIX or ~/.wine-webstudio)
  --webview2-loader FILE   Use this WebView2Loader.dll instead of downloading it
  --webview2-bootstrapper FILE
                           Bundle the Evergreen runtime bootstrapper
  --tests                  Run the Windows unit tests before packaging
  --portable-only          Skip the NSIS installer
  --installer-only         Skip the portable ZIP
  --keep-work              Keep the temporary directories
  -h, --help               Show this help
EOF
}

while (($#)); do
  case "$1" in
    --source) SOURCE="$2"; shift 2 ;;
    --output) OUTPUT="$2"; shift 2 ;;
    --work) WORK="$2"; shift 2 ;;
    --version) VERSION="$2"; shift 2 ;;
    --wine) WINE="$2"; shift 2 ;;
    --wineprefix) WINEPREFIX="$2"; shift 2 ;;
    --webview2-loader) WEBVIEW2_LOADER="$2"; shift 2 ;;
    --webview2-bootstrapper) WEBVIEW2_BOOTSTRAPPER="$2"; shift 2 ;;
    --tests) RUN_TESTS=1; shift ;;
    --portable-only) MAKE_INSTALLER=0; shift ;;
    --installer-only) MAKE_PORTABLE=0; shift ;;
    --keep-work) KEEP_WORK=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) die "unknown option: $1 (try --help)" ;;
  esac
done

case "$SOURCE" in /*) ;; *) SOURCE="$(cd "$SOURCE" && pwd -P)" ;; esac
case "$OUTPUT" in /*) ;; *) OUTPUT="$(mkdir -p "$OUTPUT" && cd "$OUTPUT" && pwd -P)" ;; esac
case "$WORK" in /*) ;; *) WORK="$(mkdir -p "$WORK" && cd "$WORK" && pwd -P)" ;; esac
if have realpath; then
  SOURCE="$(realpath -m "$SOURCE")"
  OUTPUT="$(realpath -m "$OUTPUT")"
  WORK="$(realpath -m "$WORK")"
fi
# The work directory is removed recursively on exit.  Refuse paths that would
# remove the checkout, a home directory, or a shared temporary root.
case "$WORK" in
  /|"$HOME"|"$SOURCE"|/tmp|"${TMPDIR:-/tmp}")
    die "refusing to use $WORK as the work directory" ;;
esac
if [[ "$SOURCE" == "$WORK" || "$SOURCE" == "$WORK"/* ]]; then
  die "the work directory must not contain the source tree: $WORK"
fi
if [[ "$WORK" == "$SOURCE"/* ]]; then
  case "$WORK" in
    "$SOURCE/.build-windows"|"$SOURCE/.build-windows-"*) ;;
    *) die "the work directory must not be inside the source tree: $WORK" ;;
  esac
fi
if [[ "$OUTPUT" == "$WORK" || "$OUTPUT" == "$WORK"/* ]]; then
  die "the output directory must not be inside the work directory: $OUTPUT"
fi
case "$OUTPUT" in
  /|"$HOME"|"$SOURCE") die "refusing to use $OUTPUT as the artifact directory" ;;
esac
[[ -d "$SOURCE/webstudio" ]] || die "not a WebStudio source tree: $SOURCE"
[[ -d "$WINEPREFIX/drive_c/msys64" ]] \
  || die "MSYS2 is not installed in $WINEPREFIX; run tools/windows/setup-msys2-wine.sh"
if [[ -n "$WEBVIEW2_BOOTSTRAPPER" ]]; then
  [[ -f "$WEBVIEW2_BOOTSTRAPPER" ]] \
    || die "WebView2 bootstrapper is not a file: $WEBVIEW2_BOOTSTRAPPER"
  WEBVIEW2_BOOTSTRAPPER="$(cd "$(dirname "$WEBVIEW2_BOOTSTRAPPER")" \
    && pwd)/$(basename "$WEBVIEW2_BOOTSTRAPPER")"
fi

if [[ -z "$VERSION" ]]; then
  VERSION="$(sed -n 's/^__version__[[:space:]]*=[[:space:]]*"\(.*\)"/\1/p' \
    "$SOURCE/webstudio/__init__.py" | head -n 1)"
fi
[[ -n "$VERSION" ]] || die "could not read the application version"

if [[ -z "$WINE" ]]; then
  if have wine64; then
    WINE="wine64"
  elif [[ -x "$ROOT/tools/windows/wine-flatpak.sh" ]]; then
    WINE="$ROOT/tools/windows/wine-flatpak.sh"
  else
    die "Wine is required (set --wine or WINE)"
  fi
fi
if [[ "$WINE" == */* ]]; then
  [[ -x "$WINE" ]] || die "Wine command is not executable: $WINE"
  case "$WINE" in /*) ;; *) WINE="$(cd "$(dirname "$WINE")" && pwd)/$(basename "$WINE")" ;; esac
else
  have "$WINE" || die "Wine command not found: $WINE"
fi

[[ -f "$WINEPREFIX/drive_c/msys64/usr/bin/bash.exe" ]] \
  || die "MSYS2 bash is missing from $WINEPREFIX"
WINEPREFIX="$(cd "$WINEPREFIX" && pwd)"
STAGE_PARENT_LINUX="$WINEPREFIX/drive_c/build/webstudio-release/stage"
STAGE_LINUX="$STAGE_PARENT_LINUX/WebStudio"

SOURCE_WIN="/z${SOURCE}"
have zip || die "zip is required for the portable archive"
mkdir -p "$WORK" "$OUTPUT"
cleanup() {
  if (( KEEP_WORK )); then
    printf '\nWine build tree kept: %s\n' "$BUILD_DIR_WIN"
    printf 'Host work directory kept: %s\n' "$WORK"
  else
    WINEPREFIX="$WINEPREFIX" WINEARCH=win64 "$WINE" "$BASH_EXE" -lc \
      "rm -rf '$BUILD_DIR_MSYS'" >/dev/null 2>&1 || true
    rm -rf "$WORK"
  fi
}
trap cleanup EXIT

_pac_once() {
  WINEPREFIX="$WINEPREFIX" WINEARCH=win64 "$WINE" "$BASH_EXE" -lc "$1"
}

# Wine's MSYS2 bash occasionally fails to fork an external command with
# "Resource temporarily unavailable".  The operations here are idempotent, so
# retry before treating a failure as real.
pac() {
  local attempt
  for attempt in 1 2 3; do
    if _pac_once "$1"; then
      return 0
    fi
    printf 'warning: MSYS2 command failed (attempt %s/3)\n' "$attempt" >&2
    sleep 2
  done
  return 1
}

download_webview2_loader() {
  local dest="$WORK/WebView2Loader.dll"
  local nupkg="$WORK/webview2.nupkg"
  if [[ -n "$WEBVIEW2_LOADER" && -f "$WEBVIEW2_LOADER" ]]; then
    printf '%s\n' "$WEBVIEW2_LOADER"
    return 0
  fi
  if [[ -f "$dest" ]]; then
    printf '%s\n' "$dest"
    return 0
  fi
  if ! have curl || ! have unzip || ! have sha256sum; then
    return 1
  fi
  log "Downloading WebView2Loader.dll $WEBVIEW2_VERSION"
  curl -fsSL --retry 3 --max-time 120 "$WEBVIEW2_URL" -o "$nupkg" || return 1
  printf '%s  %s\n' "$WEBVIEW2_NUPKG_SHA256" "$nupkg" | sha256sum -c - >/dev/null \
    || return 1
  unzip -p "$nupkg" 'runtimes/win-x64/native/WebView2Loader.dll' > "$dest" \
    || return 1
  printf '%s  %s\n' "$WEBVIEW2_LOADER_SHA256" "$dest" | sha256sum -c - >/dev/null \
    || return 1
  printf '%s\n' "$dest"
}

log "Preparing Wine/MSYS2 build tree"
pac "rm -rf '$BUILD_DIR_MSYS' && mkdir -p '$STAGE_MSYS/runtime/ucrt64/bin' '$STAGE_MSYS/runtime/ucrt64/lib' '$STAGE_MSYS/runtime/ucrt64/share' '$STAGE_MSYS/runtime/ucrt64/etc' '$STAGE_MSYS/app' '$BUILD_DIR_MSYS/out'"

RUNTIME="$STAGE_MSYS/runtime/ucrt64"

log "Assembling the UCRT64 GTK/Python runtime"
pac "cp -a /ucrt64/bin/*.dll '$RUNTIME/bin/'"
pac "cp -a /ucrt64/bin/python*.exe '$RUNTIME/bin/'"
for helper in \
  gspawn-win64-helper.exe \
  gspawn-win64-helper-console.exe \
  gdbus.exe \
  gapplication.exe \
  glib-compile-schemas.exe \
  gdk-pixbuf-query-loaders.exe; do
  pac "cp -a '/ucrt64/bin/$helper' '$RUNTIME/bin/' 2>/dev/null || true"
done

pac "cp -a /ucrt64/lib/python3.14 '$RUNTIME/lib/'"
pac "cp -a /ucrt64/lib/girepository-1.0 '$RUNTIME/lib/'"
pac "cp -a /ucrt64/lib/gdk-pixbuf-2.0 '$RUNTIME/lib/'"
for directory in glib-2.0 gio graphene-1.0 gtk-4.0; do
  pac "cp -a '/ucrt64/lib/$directory' '$RUNTIME/lib/' 2>/dev/null || true"
done

pac "cp -a /ucrt64/share/glib-2.0 '$RUNTIME/share/'"
pac "cp -a /ucrt64/share/icons '$RUNTIME/share/'"
pac "cp -a /ucrt64/share/fonts '$RUNTIME/share/'"
for directory in gtk-4.0 libadwaita-1 locale mime libthai iso-codes zoneinfo; do
  pac "cp -a '/ucrt64/share/$directory' '$RUNTIME/share/' 2>/dev/null || true"
done
pac "cp -a /ucrt64/etc/fonts '$RUNTIME/etc/'"

# Static/import libraries, tests and caches are not needed at runtime.
pac "find '$RUNTIME/lib' -type f \\( -name '*.a' -o -name '*.dll.a' -o -name '*.la' \\) -delete"
pac "find '$RUNTIME/lib/python3.14' -type d \\( -name test -o -name tests -o -name idlelib -o -name tkinter -o -name turtledemo -o -name ensurepip -o -name lib2to3 \\) -prune -exec rm -rf {} + 2>/dev/null || true"
pac "find '$RUNTIME/lib/python3.14' -type d -name '__pycache__' -prune -exec rm -rf {} + 2>/dev/null || true"
pac "find '$RUNTIME/lib/python3.14' -type f -name '*.pyc' -delete 2>/dev/null || true"

log "Compiling GSettings schemas"
pac "cd '$RUNTIME' && ./bin/glib-compile-schemas.exe share/glib-2.0/schemas"

log "Copying WebStudio"
pac "cp -a '$SOURCE_WIN/webstudio' '$STAGE_MSYS/app/'"
pac "cp -a '$SOURCE_WIN/packaging/windows/webstudio.pyw' '$STAGE_MSYS/webstudio.pyw'"
pac "cp -a '$SOURCE_WIN/packaging/windows/webstudio.cmd' '$STAGE_MSYS/WebStudio.cmd'"
pac "cd '$STAGE_MSYS/app' && python -m compileall -q webstudio"

LOADER="$(download_webview2_loader || true)"
if [[ -n "$LOADER" && -f "$LOADER" ]]; then
  cp "$LOADER" "$STAGE_LINUX/runtime/ucrt64/bin/WebView2Loader.dll"
  cp "$LOADER" "$STAGE_LINUX/WebView2Loader.dll"
else
  printf 'warning: WebView2Loader.dll was not found; the package will use the WebView2 fallback\n' >&2
fi
if [[ -n "$WEBVIEW2_BOOTSTRAPPER" ]]; then
  cp "$WEBVIEW2_BOOTSTRAPPER" "$STAGE_LINUX/MicrosoftEdgeWebView2Setup.exe"
fi

if [[ -f "$SOURCE/packaging/windows/webstudio.ico" ]]; then
  cp "$SOURCE/packaging/windows/webstudio.ico" "$STAGE_LINUX/webstudio.ico"
elif have convert || have magick; then
  ICON_TOOL="convert"
  have convert || ICON_TOOL="magick"
  "$ICON_TOOL" -background none \
    "$SOURCE/webstudio/build-assets/com.github.allaeddineomc.webstudio.svg" \
    -define icon:auto-resize=256,128,64,48,32,16 \
    "$STAGE_LINUX/webstudio.ico" 2>/dev/null \
    || rm -f "$STAGE_LINUX/webstudio.ico"
fi

: > "$STAGE_LINUX/portable.flag"
cat > "$STAGE_LINUX/WebStudio.vbs" <<'EOF'
Set fso = CreateObject("Scripting.FileSystemObject")
base = fso.GetParentFolderName(WScript.ScriptFullName)
pythonw = fso.BuildPath(base, "runtime\ucrt64\bin\pythonw.exe")
script = fso.BuildPath(base, "webstudio.pyw")
Set shell = CreateObject("WScript.Shell")
command = """" & pythonw & """ """ & script & """"
shell.Run command, 0, False
EOF
cat > "$STAGE_LINUX/README.txt" <<EOF
WebStudio $VERSION (Windows x64)

Portable build: double-click WebStudio.vbs for a console-free launch, or
WebStudio.cmd to see the launcher output.  Settings, profiles, cache and
WebView2 data are stored in the portable folder next to this file.

Installed build: use the Start menu or desktop shortcut.  Settings and data
are stored in the normal Windows AppData folders.

WebView2 requires the Microsoft Edge WebView2 Evergreen Runtime.  It is
normally already installed on Windows 10/11.  If the browser panel reports a
missing runtime, install it from Microsoft and start WebStudio again.

The bundled runtime includes GTK4, libadwaita, Python, PyGObject and the
WebView2 loader.  Do not move individual files out of this folder.
EOF

if (( RUN_TESTS )); then
  log "Running Windows unit tests"
  pac "cd '$SOURCE_WIN' && PYTHONDONTWRITEBYTECODE=1 PYTHONPATH='$SOURCE_WIN' python -m unittest discover -s tests -t ."
fi

if (( MAKE_PORTABLE )); then
  log "Creating portable ZIP"
  rm -f "$OUTPUT/WebStudio-$VERSION-windows-x64-portable.zip"
  (
    cd "$STAGE_PARENT_LINUX"
    zip -r -q "$OUTPUT/WebStudio-$VERSION-windows-x64-portable.zip" WebStudio
  )
fi

if (( MAKE_INSTALLER )); then
  log "Building NSIS installer"
  pac "command -v makensis >/dev/null 2>&1" \
    || die "makensis is missing from the MSYS2 UCRT64 environment"
  pac "cd '$BUILD_DIR_MSYS' && makensis -DAPP_VERSION='$VERSION' -DSOURCE_DIR='stage\\WebStudio' -DOUT_FILE='out/WebStudio-$VERSION-windows-x64-setup.exe' -DICON_FILE='stage\\WebStudio\\webstudio.ico' '$SOURCE_WIN/packaging/windows/webstudio.nsi'"
  cp "$WINEPREFIX/drive_c/build/webstudio-release/out/WebStudio-$VERSION-windows-x64-setup.exe" \
    "$OUTPUT/"
fi

if compgen -G "$OUTPUT/WebStudio-*" >/dev/null; then
  ( cd "$OUTPUT" && sha256sum WebStudio-* > SHA256SUMS )
fi

printf '\nWindows artifacts in %s:\n' "$OUTPUT"
ls -lh "$OUTPUT"/WebStudio-* 2>/dev/null || true
