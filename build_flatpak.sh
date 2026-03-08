#!/usr/bin/env bash
set -e

APP_ID="com.github.allaeddineomc.webstudio"
MANIFEST_NAME="${APP_ID}.yml"

# Create a dedicated .build directory for all build artifacts
BUILD_ROOT=".build"
mkdir -p "${BUILD_ROOT}"

echo "=== [1/4] Generating python dependencies manifest via pip ==="
pip3 install --user requirements-parser --quiet || true

# Download and run flatpak-pip-generator strictly inside .build/
PIP_GEN="${BUILD_ROOT}/flatpak-pip-generator.py"
if [ ! -f "$PIP_GEN" ]; then
    curl -sLo "$PIP_GEN" https://raw.githubusercontent.com/flatpak/flatpak-builder-tools/master/pip/flatpak-pip-generator.py
    chmod +x "$PIP_GEN"
fi

python3 "$PIP_GEN" --runtime=org.gnome.Sdk//50 --requirements-file=requirements.txt -o "${BUILD_ROOT}/python-modules.json"

echo "=== [2/4] Verifying local webdrivers exist in drivers/ ==="
mkdir -p drivers
if [ ! -f "drivers/chromedriver" ] && [ -f "$HOME/.local/bin/chromedriver" ]; then
    cp "$HOME/.local/bin/chromedriver" drivers/chromedriver
fi
if [ ! -f "drivers/geckodriver" ] && [ -f "$HOME/.local/bin/geckodriver" ]; then
    cp "$HOME/.local/bin/geckodriver" drivers/geckodriver
fi

if [ ! -f "drivers/chromedriver" ] || [ ! -f "drivers/geckodriver" ]; then
    echo "ERROR: Could not find chromedriver and/or geckodriver in drivers/"
    exit 1
fi

echo "=== [3/4] Building flatpak bundle via flatpak-builder inside ${BUILD_ROOT} ==="
flatpak-builder \
    --disable-rofiles-fuse \
    --user \
    --install \
    --force-clean \
    --state-dir="${BUILD_ROOT}/state" \
    "${BUILD_ROOT}/build-dir" \
    "${MANIFEST_NAME}"

echo "=== [4/4] Exporting standalone .flatpak bundle ==="
flatpak build-export "${BUILD_ROOT}/repo" "${BUILD_ROOT}/build-dir"
flatpak build-bundle "${BUILD_ROOT}/repo" "${BUILD_ROOT}/${APP_ID}.flatpak" "${APP_ID}"

echo "SUCCESS! Standalone bundle created: ${BUILD_ROOT}/${APP_ID}.flatpak"