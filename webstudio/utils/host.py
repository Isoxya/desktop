# -*- coding: utf-8 -*-
"""Finding programs on the host."""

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
