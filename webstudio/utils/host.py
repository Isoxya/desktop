# -*- coding: utf-8 -*-
"""Finding programs on the host and launching host applications."""

import os
import shutil

def find_executable(names):
    search_paths = os.environ.get("PATH", "").split(os.pathsep) + [
        "/app/bin",
        "/usr/bin",
        "/usr/local/bin",
        "/var/lib/flatpak/exports/bin",
        os.path.expanduser("~/.local/share/flatpak/exports/bin")
    ]
    for name in names:
        for path in search_paths:
            full_p = os.path.join(path, name)
            if os.path.isfile(full_p) and os.access(full_p, os.X_OK):
                return full_p
        found = shutil.which(name)
        if found:
            return found
    return None
def create_host_browser_wrapper(app_id, native_names):
    wrapper_dir = os.path.expanduser("~/.config/webstudio/bin")
    os.makedirs(wrapper_dir, exist_ok=True)
    wrapper_path = os.path.join(wrapper_dir, f"launch_{app_id.replace('.', '_')}.sh")

    native_checks = " ".join([f'command -v {name} 2>/dev/null' for name in native_names])

    script_content = f"""#!/bin/sh
if command -v flatpak-spawn >/dev/null 2>&1; then
    exec flatpak-spawn --host sh -c '
        if flatpak info --user {app_id} >/dev/null 2>&1; then
            exec flatpak run --user {app_id} "$@"
        elif flatpak info --system {app_id} >/dev/null 2>&1; then
            exec flatpak run --system {app_id} "$@"
        else
            NATIVE_BIN=$({native_checks} | head -n 1)
            if [ -n "$NATIVE_BIN" ]; then
                exec "$NATIVE_BIN" "$@"
            else
                exec flatpak run {app_id} "$@"
            fi
        fi
    ' -- "$@"
else
    if flatpak info --user {app_id} >/dev/null 2>&1; then
        exec flatpak run --user {app_id} "$@"
    elif flatpak info --system {app_id} >/dev/null 2>&1; then
        exec flatpak run --system {app_id} "$@"
    else
        exec {native_names[0]} "$@"
    fi
fi
"""
    with open(wrapper_path, "w", encoding="utf-8") as f:
        f.write(script_content)

    os.chmod(wrapper_path, 0o755)
    return wrapper_path
