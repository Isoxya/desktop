#!/usr/bin/env bash
#
# Build the WebStudio Flatpak bundle.
#
# Usage:
#   ./build_flatpak.sh              # build + install locally + export a bundle
#   ./build_flatpak.sh --no-install # build + export a bundle, do not install
#   ./build_flatpak.sh --deps-only  # only regenerate .build/python-modules.json
#
# Everything is written under .build/ so the source tree stays clean.
set -euo pipefail

APP_ID="com.github.allaeddineomc.webstudio"
MANIFEST_NAME="${APP_ID}.yml"
BUILD_ROOT=".build"
RUNTIME_VERSION="50"                 # keep in sync with the manifest
SDK="org.gnome.Sdk//${RUNTIME_VERSION}"

INSTALL=1
DEPS_ONLY=0
for arg in "$@"; do
    case "$arg" in
        --no-install) INSTALL=0 ;;
        --deps-only)  DEPS_ONLY=1 ;;
        -h|--help)
            sed -n '3,10p' "$0" | sed 's/^# \{0,1\}//'
            exit 0 ;;
        *)
            echo "Unknown option: $arg" >&2
            exit 2 ;;
    esac
done

mkdir -p "${BUILD_ROOT}"

# --- [1/4] python dependencies -------------------------------------------- #
echo "=== [1/4] Generating python dependencies manifest via pip ==="
PIP_GEN="${BUILD_ROOT}/flatpak-pip-generator.py"
if [ ! -f "$PIP_GEN" ]; then
    curl -fsSLo "$PIP_GEN" \
        https://raw.githubusercontent.com/flatpak/flatpak-builder-tools/master/pip/flatpak-pip-generator.py
    chmod +x "$PIP_GEN"
fi

# Two independent fixes to the upstream generator, applied in one pass.  Each
# is guarded on its own marker, so re-running the build (or a partially patched
# generator) never skips one because the other is already present.
#
#   1. The generator passes the auto-generated requirements file to `flatpak
#      run` with `--filesystem=<file>`.  That asks the document portal to
#      expose a single file, which fails inside Toolbox with:
#          bwrap: Can't find source path /run/user/<uid>/doc/by-app/org.gnome.Sdk
#      The file already lives in the temp dir, which is shared wholesale via
#      `--filesystem=<tempdir>`, so the per-file flag is redundant.
#
#   2. `flatpak run` mounts the document portal at
#      /run/user/<uid>/doc/by-app/<app-id> unconditionally.  Inside Toolbox
#      that FUSE mount is not connected, so bwrap aborts before pip starts:
#          Transport endpoint is not connected
#      pip reaches the temp dir through --filesystem, not the portal.
if ! grep -q 'The file is already inside the shared temp dir' "$PIP_GEN" \
   || ! grep -q -- '--no-documents-portal' "$PIP_GEN"; then
    python3 - "$PIP_GEN" <<'PY'
import sys

MARKER = "The file is already inside the shared temp dir"
PORTAL_MARKER = '        "--no-documents-portal",'
path = sys.argv[1]
with open(path) as fh:
    src = fh.read()

old = '''    if opts.requirements_file and os.path.exists(requirements_file_output):
        prefix = os.path.realpath(requirements_file_output)
        flag = f"--filesystem={prefix}"
        flatpak_cmd.insert(1, flag)
'''
new = '''    if opts.requirements_file and os.path.exists(requirements_file_output):
        # The file is already inside the shared temp dir; exposing it again as
        # an individual file needs the document portal, which is unusable in
        # Toolbox containers.  Only add the flag when it is genuinely elsewhere.
        prefix = os.path.realpath(requirements_file_output)
        if os.path.commonpath([prefix, os.path.realpath(tempfile.gettempdir())]) \\
                != os.path.realpath(tempfile.gettempdir()):
            flag = f"--filesystem={prefix}"
            flatpak_cmd.insert(1, flag)
'''
if old in src:
    with open(path, "w") as fh:
        fh.write(src.replace(old, new))
    print("Patched the pip generator to skip the redundant per-file --filesystem.")
elif MARKER not in src:
    sys.exit("Could not patch the pip generator: the expected block was not found.")
# else: already patched by an earlier run -- nothing to do.

# `flatpak run` mounts the document portal at
# /run/user/<uid>/doc/by-app/<app-id> by default.  Inside Toolbox (and other
# containers) that portal FUSE mount is not connected, so bwrap aborts with:
#     Can't find source path /run/user/<uid>/doc/by-app/org.gnome.Sdk:
#     Transport endpoint is not connected
# pip never needs the portal here: the requirements file is already exposed as
# a plain directory via --filesystem.  Disable it explicitly.
portal_marker = '        "--no-documents-portal",'
portal_old = '''        "--share=network",
        f"--filesystem={tempfile.gettempdir()}",
'''
portal_new = '''        "--share=network",
        # The document portal is a FUSE mount that does not exist inside
        # Toolbox containers; it is not needed to reach the shared temp dir.
        "--no-documents-portal",
        f"--filesystem={tempfile.gettempdir()}",
'''
if portal_marker not in src:
    if portal_old not in src:
        sys.exit("Could not patch the pip generator: the flatpak_cmd block was not found.")
    with open(path, "w") as fh:
        fh.write(src.replace(portal_old, portal_new))
    print("Patched the pip generator to disable the unusable document portal.")
PY
fi

# The generator needs requirements-parser to read requirements.txt.
if ! python3 -c "import requirements_parser" >/dev/null 2>&1; then
    if python3 -m pip --version >/dev/null 2>&1; then
        python3 -m pip install --user --quiet requirements-parser
    elif command -v pip3 >/dev/null 2>&1; then
        pip3 install --user --quiet requirements-parser
    else
        echo "ERROR: the 'requirements-parser' module is missing and pip is not" >&2
        echo "       available to install it. Install either one, then retry." >&2
        exit 1
    fi
fi

python3 "$PIP_GEN" \
    --runtime="$SDK" \
    --requirements-file=requirements.txt \
    --output "${BUILD_ROOT}/python-modules.json"

if [ "$DEPS_ONLY" -eq 1 ]; then
    echo "Dependencies manifest written to ${BUILD_ROOT}/python-modules.json"
    exit 0
fi

# --- [2/4] webdrivers ------------------------------------------------------ #
echo "=== [2/4] Verifying local webdrivers exist in drivers/ ==="
mkdir -p drivers
for drv in chromedriver geckodriver; do
    if [ ! -f "drivers/${drv}" ] && [ -f "$HOME/.local/bin/${drv}" ]; then
        cp "$HOME/.local/bin/${drv}" "drivers/${drv}"
    fi
    if [ ! -f "drivers/${drv}" ]; then
        found="$(find "$HOME/.cache/selenium" -name "${drv}" -type f 2>/dev/null | head -n1 || true)"
        [ -n "$found" ] && cp "$found" "drivers/${drv}"
    fi
    if [ ! -f "drivers/${drv}" ]; then
        echo "ERROR: drivers/${drv} not found." >&2
        echo "       Put a ${drv} binary in drivers/ (it is copied into the app)." >&2
        exit 1
    fi
    chmod +x "drivers/${drv}"
done

# --- [3/4] build ----------------------------------------------------------- #
echo "=== [3/4] Building the flatpak with flatpak-builder ==="
BUILDER_ARGS=(
    --disable-rofiles-fuse
    --user
    --force-clean
    --state-dir="${BUILD_ROOT}/state"
    --repo="${BUILD_ROOT}/repo"
)
if [ "$INSTALL" -eq 1 ]; then
    BUILDER_ARGS+=(--install)
fi

flatpak-builder "${BUILDER_ARGS[@]}" \
    "${BUILD_ROOT}/build-dir" \
    "${MANIFEST_NAME}"

# --- [4/4] export ---------------------------------------------------------- #
echo "=== [4/4] Exporting standalone .flatpak bundle ==="
flatpak build-bundle "${BUILD_ROOT}/repo" \
    "${BUILD_ROOT}/${APP_ID}.flatpak" "${APP_ID}"

echo
echo "SUCCESS! Standalone bundle created: ${BUILD_ROOT}/${APP_ID}.flatpak"
if [ "$INSTALL" -eq 1 ]; then
    echo "It is installed for the current user. Run it with:"
    echo "    flatpak run ${APP_ID}"
fi
