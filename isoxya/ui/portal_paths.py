# -*- coding: utf-8 -*-
"""Normalize paths returned by the desktop document portal.

The file chooser portal may return a document under
``$XDG_RUNTIME_DIR/doc`` or the newer ``/run/flatpak/doc`` mount.  A document
can also be visible only through the app-specific ``by-app/<app-id>`` view.
This module is GTK-free so the path handling can be tested without a display.
"""

import os
import time

_FLATPAK_DOC_ROOT = "/run/flatpak/doc"


def _unique(values):
    result = []
    for value in values:
        if value and value not in result:
            result.append(value)
    return result


def _document_roots():
    """The document-portal mount points this process may be able to use."""
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if not runtime and hasattr(os, "getuid"):
        runtime = f"/run/user/{os.getuid()}"
    roots = []
    if runtime:
        roots.append(os.path.join(runtime, "doc"))
    roots.append(_FLATPAK_DOC_ROOT)
    return _unique(roots)


def _document_suffix(path):
    for root in _document_roots():
        if path == root:
            return ""
        prefix = root.rstrip("/") + "/"
        if path.startswith(prefix):
            return path[len(prefix):]
    return None


def _document_candidates(path):
    """Equivalent paths for *path* under the known document-portal roots."""
    suffix = _document_suffix(path)
    if suffix is None:
        return []
    app_id = os.environ.get("FLATPAK_ID", "").strip()
    candidates = []
    for root in _document_roots():
        candidates.append(os.path.join(root, suffix))
        if not app_id:
            continue
        app_prefix = "by-app/" + app_id
        if suffix == app_prefix:
            candidates.append(root)
        elif suffix.startswith(app_prefix + "/"):
            candidates.append(os.path.join(
                root, suffix[len(app_prefix) + 1:]))
        else:
            candidates.append(os.path.join(root, "by-app", app_id, suffix))
    return _unique(candidates)


def resolve_picked_path(path, require_exists=True, retry=True):
    """Return a readable equivalent of a document-portal path.

    GTK may hand back a path rooted at ``$XDG_RUNTIME_DIR/doc`` while the
    running sandbox only mounts ``/run/flatpak/doc`` (or the reverse), and a
    document may be reachable only through ``by-app/<app-id>``.  Try those
    forms.  The document FUSE mount can also appear a moment after the portal
    response, so wait briefly before giving up.  Non-portal paths are returned
    unchanged.
    """
    if not path:
        return path
    candidates = _document_candidates(path)
    if not candidates:
        return path

    if not require_exists:
        for candidate in candidates:
            if os.path.exists(candidate):
                return candidate
        return path

    attempts = 12 if retry else 1
    for attempt in range(attempts):
        for candidate in candidates:
            if os.path.exists(candidate):
                return candidate
        if attempt + 1 < attempts:
            time.sleep(0.025)
    return path
