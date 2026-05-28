# -*- coding: utf-8 -*-
"""Writing mutated working copies back over their archives."""

import os

from webstudio.browser.profiles.archive import (
    prepare_working_dir, zip_working_dir,
)
from webstudio.browser.profiles.names import (
    BUILTIN_TOKEN, ProfileSessionError, sanitize_profile_name,
)
from webstudio.browser.profiles.paths import (
    _DIRTY, _DIRTY_LOCK, _LOCK, _SESSIONS, profile_dirs, working_root,
    wsp_path,
)


def mark_dirty(name, token=BUILTIN_TOKEN):
    """Remember that a profile's working copy may hold unsaved mutations."""
    with _DIRTY_LOCK:
        _DIRTY.add((sanitize_profile_name(name), token))

def forget_profile(name, token=BUILTIN_TOKEN):
    """Drop the cached session and dirty state of a renamed/deleted profile."""
    name = sanitize_profile_name(name)
    root = working_root(name, token)
    with _LOCK:
        for key in [k for k in _SESSIONS if k[0] == name and k[1] == root]:
            _SESSIONS.pop(key, None)
    with _DIRTY_LOCK:
        for key in [k for k in _DIRTY if k[0] == name and k[1] == token]:
            _DIRTY.discard(key)

def _sync_one(name, token):
    """Snapshot one working copy over its archive; True when up to date."""
    root = working_root(name, token)
    archive = wsp_path(name, token)
    try:
        if not os.path.isdir(root):
            return True  # no working copy; the archive stays as it is
        if not os.listdir(root):
            if not os.path.exists(archive):
                # Nothing on disk and nothing archived: an empty snapshot is
                # the profile's state, so write it once.
                zip_working_dir(root, archive, token)
            # An empty working copy never replaces an existing archive (that
            # would throw away the profile), but it stops being dirty.
            return True
        zip_working_dir(root, archive, token)
        return True
    except Exception as exc:
        print(f"Could not write profile '{name}' back to its archive: {exc}")
        return False

def sync_dirty_profiles(include_builtin_sessions=False):
    """Write every mutated profile back over its ``.wsp`` archive.

    Called after each automation run and when the window closes; with
    ``include_builtin_sessions`` every built-in profile that was opened is
    snapshotted too, so manual browsing mutations are kept as well.
    """
    with _DIRTY_LOCK:
        pending = set(_DIRTY)
    if include_builtin_sessions:
        with _LOCK:
            for name, _data_dir in _SESSIONS:
                pending.add((name, BUILTIN_TOKEN))
    for name, token in sorted(pending):
        if _sync_one(name, token):
            with _DIRTY_LOCK:
                _DIRTY.discard((name, token))

def ensure_profile(name):
    """Create the built-in profile's directories if needed; returns paths."""
    data_dir, cache_dir = profile_dirs(name)
    for path in (data_dir, cache_dir):
        try:
            os.makedirs(path, exist_ok=True)
        except OSError as exc:
            print(f"Could not create browser profile directory {path}: {exc}")
    return data_dir, cache_dir
