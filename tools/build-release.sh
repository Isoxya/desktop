#!/usr/bin/env bash
# Build WebStudio release artifacts into one directory:
#
#   WebStudio-<version>-windows-x64-setup.exe
#   WebStudio-<version>-windows-x64-portable.zip
#   WebStudio-<version>-x86_64.flatpak
#   WebStudio-<version>-x86_64.AppImage
#   SHA256SUMS
#
# Windows artifacts are normally built natively with tools/windows/build.bat
# and collected here with --windows-artifacts.  --with-wine is a Linux
# fallback.  The script builds from a throw-away source snapshot, keeps
# Flatpak/Meson state out of the checkout, and removes its work directory on
# exit unless --keep-work is used.  Artifacts are staged first and copied to
# the output directory only after every requested stage succeeds.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
OUTPUT="$ROOT/dist"
WORK=""
KEEP_WORK=0
SKIP_FLATPAK=0
SKIP_APPIMAGE=0
# Windows artifacts are normally built natively by tools/windows/build.bat.
# The Wine fallback is opt-in with --with-wine.
SKIP_WINDOWS=1
RUN_TESTS=0
WINE="${WINE:-}"
WINEPREFIX="${WINEPREFIX:-$HOME/.wine-webstudio}"
WEBVIEW2_LOADER="${WEBVIEW2_LOADER_PATH:-}"
WEBVIEW2_BOOTSTRAPPER="${WEBVIEW2_BOOTSTRAPPER_PATH:-}"
WINDOWS_ARTIFACTS=""
ONLY=""
MANIFEST="com.github.allaeddineomc.webstudio.yml"
APP_ID="com.github.allaeddineomc.webstudio"
RUNTIME_ID="org.gnome.Platform"
SDK_ID="org.gnome.Sdk"
RUNTIME_VERSION=""
FLATPAK_TREE_READY=0

log() { printf '\n==> %s\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }

usage() {
  cat <<'EOF'
Build WebStudio release artifacts into one directory.

Usage:
  tools/build-release.sh [options]

Options:
  -o, --output DIR        Artifact directory (default: ./dist)
  -w, --work DIR          Temporary build directory (default: ./.build-release)
      --keep-work         Keep the work directory for debugging
      --only LIST         Build only flatpak, appimage, windows (comma-separated)
      --skip-flatpak      Do not build the Flatpak bundle
      --skip-appimage     Do not build the AppImage
      --skip-windows      Do not build Windows artifacts under Wine
      --with-wine         Build Windows artifacts under Wine (fallback)
      --windows-artifacts DIR
                          Copy Windows artifacts built by tools/windows/build.bat
                          instead of invoking Wine
      --tests             Run the Windows unit tests before packaging
      --wine COMMAND      Wine command for --with-wine (default: wine64)
      --wineprefix DIR    Wine prefix (default: $WINEPREFIX or ~/.wine-webstudio)
      --webview2-loader F Use this WebView2Loader.dll instead of downloading it
      --webview2-bootstrapper F
                          Bundle the Evergreen runtime bootstrapper
  -h, --help              Show this help

Prerequisites:
  Flatpak: flatpak, flatpak-builder, org.gnome.Platform/Sdk 51
  AppImage: appimagetool (preferred) or linuxdeploy; uses the Flatpak runtime
  Windows: build natively with tools\windows\build.bat on Windows, see
           docs/BUILDING.md; --with-wine additionally needs Wine/MSYS2

The AppImage stage intentionally reuses the GNOME Flatpak runtime, so the
result is self-contained but larger than a host-library build.  The Windows
portable ZIP contains its own MSYS2 UCRT64 GTK/Python runtime.  WebView2 itself
is the installed Evergreen runtime; only WebView2Loader.dll is bundled.

Recommended split build:
  1. On Windows: tools\windows\build.bat
  2. On Linux:  tools/build-release.sh --windows-artifacts /path/to/windows/dist
This avoids Wine entirely and still collects every artifact in ./dist.
Use --with-wine only when a native Windows build is not available.
EOF
}

while (($#)); do
  case "$1" in
    -o|--output) OUTPUT="$2"; shift 2 ;;
    -w|--work) WORK="$2"; shift 2 ;;
    --keep-work) KEEP_WORK=1; shift ;;
    --only) ONLY="$2"; shift 2 ;;
    --skip-flatpak) SKIP_FLATPAK=1; shift ;;
    --skip-appimage) SKIP_APPIMAGE=1; shift ;;
    --skip-windows) SKIP_WINDOWS=1; shift ;;
    --with-wine) SKIP_WINDOWS=0; shift ;;
    --windows-artifacts) WINDOWS_ARTIFACTS="$2"; shift 2 ;;
    --tests) RUN_TESTS=1; shift ;;
    --wine) WINE="$2"; shift 2 ;;
    --wineprefix) WINEPREFIX="$2"; shift 2 ;;
    --webview2-loader) WEBVIEW2_LOADER="$2"; shift 2 ;;
    --webview2-bootstrapper) WEBVIEW2_BOOTSTRAPPER="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) die "unknown option: $1 (try --help)" ;;
  esac
done

if [[ -n "$ONLY" ]]; then
  SKIP_FLATPAK=1
  SKIP_APPIMAGE=1
  SKIP_WINDOWS=1
  IFS=',' read -r -a _only <<< "$ONLY"
  for item in "${_only[@]}"; do
    case "$item" in
      flatpak) SKIP_FLATPAK=0 ;;
      appimage) SKIP_APPIMAGE=0 ;;
      windows) SKIP_WINDOWS=0 ;;
      *) die "unknown --only value: $item" ;;
    esac
  done
fi

if [[ -n "$WINDOWS_ARTIFACTS" ]]; then
  case "$WINDOWS_ARTIFACTS" in
    /*) ;;
    *) WINDOWS_ARTIFACTS="$ROOT/$WINDOWS_ARTIFACTS" ;;
  esac
  SKIP_WINDOWS=1
fi

if (( SKIP_FLATPAK && SKIP_APPIMAGE && SKIP_WINDOWS )) && [[ -z "$WINDOWS_ARTIFACTS" ]]; then
  die "nothing to build"
fi

VERSION="$(sed -n 's/^__version__[[:space:]]*=[[:space:]]*"\(.*\)"/\1/p' \
  "$ROOT/webstudio/__init__.py" | head -n 1)"
[[ -n "$VERSION" ]] || die "could not read webstudio/__init__.py version"

# Resolve relative paths against the repository root.
case "$OUTPUT" in
  /*) ;;
  *) OUTPUT="$ROOT/$OUTPUT" ;;
esac
if [[ -z "$WORK" ]]; then
  WORK="$ROOT/.build-release"
else
  case "$WORK" in
    /*) ;;
    *) WORK="$ROOT/$WORK" ;;
  esac
fi

case "$OUTPUT" in
  /|"$HOME"|"$ROOT") die "refusing to use $OUTPUT as the artifact directory" ;;
esac

if have realpath; then
  OUTPUT="$(realpath -m "$OUTPUT")"
  WORK="$(realpath -m "$WORK")"
fi

# The work directory is deleted recursively on entry and on exit.  Refuse
# values that would remove the repository, a home directory, or a shared
# temporary root.
case "$WORK" in
  /|"$HOME"|"$ROOT"|/tmp|"${TMPDIR:-/tmp}")
    die "refusing to use $WORK as the work directory" ;;
esac
if [[ "$ROOT" == "$WORK" || "$ROOT" == "$WORK"/* ]]; then
  die "the work directory must not contain the source tree: $WORK"
fi
if [[ "$WORK" == "$ROOT"/* ]]; then
  case "$WORK" in
    "$ROOT/.build-release"|"$ROOT/.build-release-"*) ;;
    *) die "the work directory must not be inside the source tree: $WORK" ;;
  esac
fi
if [[ "$OUTPUT" == "$WORK" || "$OUTPUT" == "$WORK"/* ]]; then
  die "the output directory must not be inside the work directory: $OUTPUT"
fi

rm -rf "$WORK"
mkdir -p "$WORK/source" "$WORK/artifacts"

cleanup() {
  if (( KEEP_WORK )); then
    printf '\nWork directory kept: %s\n' "$WORK"
  else
    rm -rf "$WORK"
  fi
}
trap cleanup EXIT

log "Snapshotting source (version $VERSION)"
TAR_EXCLUDES=(
  --exclude='./.git'
  --exclude='./.gitignore'
  --exclude='./.flatpak-builder'
  --exclude='./.build'
  --exclude='./.build-release'
  --exclude='./.build-release-*'
  --exclude='./.build-windows'
  --exclude='./dist'
  --exclude='./_build'
  --exclude='./build'
  --exclude='./old-versions'
  --exclude='./0.*'
  --exclude='*/__pycache__'
  --exclude='*.pyc'
  --exclude='*.pyo'
  --exclude='.pytest_cache'
  --exclude='.ruff_cache'
  --exclude='*.wsp'
  --exclude='*.flatpak'
  --exclude='*.AppImage'
  --exclude='*.exe'
  --exclude='*.zip'
)
case "$OUTPUT" in
  "$ROOT"/*) TAR_EXCLUDES+=("--exclude=./${OUTPUT#$ROOT/}") ;;
esac
tar -C "$ROOT" -cf - "${TAR_EXCLUDES[@]}" . | tar -C "$WORK/source" -xf -
SOURCE="$WORK/source"
[[ -f "$SOURCE/$MANIFEST" ]] || die "manifest missing from source snapshot"
[[ -f "$SOURCE/webstudio/__init__.py" ]] || die "source snapshot is incomplete"

# A quick syntax check; it writes only into the throw-away snapshot.  Remove
# the bytecode cache afterwards so Meson does not install build-machine .pyc
# files into the Flatpak or AppImage payload.
if have python3; then
  python3 -m compileall -q "$SOURCE/webstudio" >/dev/null
  find "$SOURCE" -type d -name __pycache__ -prune -exec rm -rf {} +
fi

APP_ID="$(sed -n 's/^app-id:[[:space:]]*//p' "$SOURCE/$MANIFEST" | head -n 1)"
RUNTIME_ID="$(sed -n 's/^runtime:[[:space:]]*//p' "$SOURCE/$MANIFEST" | head -n 1)"
SDK_ID="$(sed -n 's/^sdk:[[:space:]]*//p' "$SOURCE/$MANIFEST" | head -n 1)"
RUNTIME_VERSION="$(sed -n "s/^runtime-version:[[:space:]]*['\"]\([^'\"]*\)['\"].*/\1/p" \
  "$SOURCE/$MANIFEST" | head -n 1)"
[[ -n "$APP_ID" && -n "$RUNTIME_ID" && -n "$SDK_ID" && -n "$RUNTIME_VERSION" ]] \
  || die "could not read app/runtime metadata from $MANIFEST"

build_flatpak_tree() {
  (( FLATPAK_TREE_READY )) && return 0
  have flatpak-builder || die "flatpak-builder is required (install it with your distro)"
  have flatpak || die "flatpak is required"
  flatpak info "$RUNTIME_ID/x86_64/$RUNTIME_VERSION" >/dev/null 2>&1 \
    || die "missing runtime $RUNTIME_ID//$RUNTIME_VERSION; install it from Flathub"
  flatpak info "$SDK_ID/x86_64/$RUNTIME_VERSION" >/dev/null 2>&1 \
    || die "missing SDK $SDK_ID//$RUNTIME_VERSION; install it from Flathub"

  log "Building Flatpak tree"
  (
    cd "$SOURCE"
    flatpak-builder \
      --force-clean \
      --user \
      --disable-rofiles-fuse \
      --state-dir="$WORK/flatpak-state" \
      --repo="$WORK/flatpak-repo" \
      "$WORK/flatpak-build" \
      "$MANIFEST"
  )
  FLATPAK_TREE_READY=1
}

stage_flatpak() {
  build_flatpak_tree
  log "Bundling Flatpak"
  flatpak build-bundle \
    --runtime-repo=https://flathub.org/repo/flathub.flatpakrepo \
    --arch=x86_64 \
    "$WORK/flatpak-repo" \
    "$WORK/artifacts/WebStudio-$VERSION-x86_64.flatpak" \
    "$APP_ID"
}

stage_appimage() {
  build_flatpak_tree
  have appimagetool || have linuxdeploy \
    || die "appimagetool or linuxdeploy is required for the AppImage"

  local runtime_location runtime_files app_files appdir out
  runtime_location="$(flatpak info --show-location \
    "$RUNTIME_ID/x86_64/$RUNTIME_VERSION")" \
    || die "could not locate the Flatpak runtime"
  runtime_files="$runtime_location/files"
  app_files="$WORK/flatpak-build/files"
  [[ -d "$runtime_files" ]] || die "runtime files are missing: $runtime_files"
  [[ -d "$app_files" ]] || die "Flatpak build did not produce $app_files"

  appdir="$WORK/appimage/AppDir"
  out="$WORK/appimage/out"
  rm -rf "$WORK/appimage"
  mkdir -p "$appdir/usr" "$out"

  log "Assembling AppImage from the GNOME runtime"
  # The runtime is the /usr tree the app was built against.  Reusing it keeps
  # Python, PyGObject, GTK, typelibs, schemas and icons in one coherent set.
  tar -C "$runtime_files" \
    --exclude='./manifest.json' \
    --exclude='./.ref' \
    --exclude='./var' \
    -cf - . | tar -C "$appdir/usr" -xf -
  tar -C "$app_files" -cf - . | tar -C "$appdir/usr" -xf -

  # The GNOME runtime's fontconfig fragment includes /run/host/font-dirs.xml,
  # which only exists inside a Flatpak sandbox.  Drop it for the AppImage; the
  # remaining fontconfig files still use the bundled and host font directories.
  rm -f "$appdir/usr/etc/fonts/conf.d/50-flatpak.conf"

  install -m 755 "$SOURCE/packaging/linux/AppRun" "$appdir/AppRun"
  install -m 644 "$SOURCE/packaging/linux/webstudio.desktop" \
    "$appdir/webstudio.desktop"
  install -m 644 \
    "$SOURCE/webstudio/build-assets/com.github.allaeddineomc.webstudio.svg" \
    "$appdir/webstudio.svg"
  install -m 644 "$SOURCE/packaging/linux/webstudio.png" \
    "$appdir/webstudio.png"
  # appimagetool expects the AppDir icon to be a PNG.  The SVG is kept for
  # scalable icon lookups, but .DirIcon must not be SVG.
  cp "$appdir/webstudio.png" "$appdir/.DirIcon"
  # The AppDir is assembled from a Flatpak runtime; normalize modes so files
  # created by the build container are readable by the AppImage's final user.
  chmod -R a+rX "$appdir"

  log "Packaging AppImage"
  if have appimagetool; then
    ( cd "$out" && ARCH=x86_64 appimagetool "$appdir" \
        "WebStudio-x86_64.AppImage" )
  else
    ( cd "$out" && ARCH=x86_64 linuxdeploy --appdir "$appdir" --output appimage )
  fi
  local built
  built="$(find "$out" -maxdepth 1 -type f -name '*.AppImage' | head -n 1)"
  [[ -n "$built" ]] || die "the AppImage tool did not produce an AppImage"
  cp "$built" "$WORK/artifacts/WebStudio-$VERSION-x86_64.AppImage"
  chmod +x "$WORK/artifacts/WebStudio-$VERSION-x86_64.AppImage"
}

stage_windows() {
  local wine="$WINE"
  if [[ -z "$wine" ]]; then
    if have wine64; then
      wine="wine64"
    elif [[ -x "$ROOT/tools/windows/wine-flatpak.sh" ]]; then
      wine="$ROOT/tools/windows/wine-flatpak.sh"
    else
      die "Wine is required for the Windows artifacts (use --wine)"
    fi
  fi
  local args=(
    --source "$SOURCE"
    --output "$WORK/artifacts"
    --work "$WORK/windows"
    --version "$VERSION"
    --wine "$wine"
    --wineprefix "$WINEPREFIX"
  )
  if [[ -n "$WEBVIEW2_LOADER" ]]; then
    args+=(--webview2-loader "$WEBVIEW2_LOADER")
  fi
  if [[ -n "$WEBVIEW2_BOOTSTRAPPER" ]]; then
    args+=(--webview2-bootstrapper "$WEBVIEW2_BOOTSTRAPPER")
  fi
  if (( RUN_TESTS )); then
    args+=(--tests)
  fi
  if (( KEEP_WORK )); then
    args+=(--keep-work)
  fi
  log "Building Windows installer and portable ZIP"
  "$ROOT/tools/windows/build.sh" "${args[@]}"
}

stage_windows_artifacts() {
  local dir="$WINDOWS_ARTIFACTS"
  [[ -d "$dir" ]] || die "Windows artifact directory not found: $dir"
  log "Collecting Windows artifacts from $dir"
  local setup_count=0 portable_count=0 file
  while IFS= read -r -d '' file; do
    cp -a "$file" "$WORK/artifacts/"
    setup_count=$((setup_count + 1))
  done < <(find "$dir" -maxdepth 1 -type f \
    -name "WebStudio-$VERSION-windows-x64-setup.exe" -print0)
  while IFS= read -r -d '' file; do
    cp -a "$file" "$WORK/artifacts/"
    portable_count=$((portable_count + 1))
  done < <(find "$dir" -maxdepth 1 -type f \
    -name "WebStudio-$VERSION-windows-x64-portable.zip" -print0)
  (( setup_count > 0 )) \
    || die "no Windows installer matched in $dir for version $VERSION"
  (( portable_count > 0 )) \
    || die "no Windows portable ZIP matched in $dir for version $VERSION"
}

(( SKIP_FLATPAK )) || stage_flatpak
(( SKIP_APPIMAGE )) || stage_appimage
if [[ -n "$WINDOWS_ARTIFACTS" ]]; then
  stage_windows_artifacts
elif (( ! SKIP_WINDOWS )); then
  stage_windows
fi

shopt -s nullglob
artifacts=("$WORK/artifacts"/WebStudio-*)
(( ${#artifacts[@]} )) || die "no artifacts were produced"
shopt -u nullglob

log "Copying artifacts to $OUTPUT"
mkdir -p "$OUTPUT"
find "$OUTPUT" -maxdepth 1 -type f \
  \( -name 'WebStudio-*' -o -name 'SHA256SUMS' \) -delete
cp -a "${artifacts[@]}" "$OUTPUT/"
(
  cd "$OUTPUT"
  sha256sum WebStudio-* > SHA256SUMS
)

printf '\nArtifacts:\n'
ls -lh "$OUTPUT"
