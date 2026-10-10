# -*- coding: utf-8 -*-
"""Writing mutated working copies back over their archives."""

import os
import threading

from webstudio.browser.profiles.archive import (
    _should_skip_arcname, zip_working_dir,
)
from webstudio.browser.profiles.names import (
    BUILTIN_TOKEN, incognito_scope, is_incognito, sanitize_profile_name,
)
from webstudio.browser.profiles.paths import (
    _DIRTY, _DIRTY_LOCK, _LOCK, _SESSIONS, incognito_root, profile_dirs,
    working_root, wsp_path,
)


# The last working-directory fingerprint that was successfully archived.
# A dirty flag only says "may have changed"; this cheap walk lets a close or a
# redundant autosave skip zipping a profile whose files are unchanged.
_LAST_FINGERPRINTS = {}
_FINGERPRINT_LOCK = threading.Lock()


def _tree_fingerprint(root):
    """A cheap ``(count, bytes, newest_change_ns)`` fingerprint of a tree.

    Cache directories and lock files are skipped because the archive does not
    contain them.  SQLite sidecars are included: a ``-wal`` write can change
    the database even when the main file's mtime does not.  The newest mtime
    and ctime are both folded in so a coarse-mtime filesystem still notices a
    same-size rewrite.
    """
    count = 0
    total = 0
    newest = 0
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = os.path.relpath(dirpath, root)
        rel_dir = "" if rel_dir == os.curdir else rel_dir.replace(os.sep, "/")
        keep = []
        for entry in sorted(dirnames):
            rel = f"{rel_dir}/{entry}" if rel_dir else entry
            if not _should_skip_arcname(rel + "/"):
                keep.append(entry)
        dirnames[:] = keep
        for fname in sorted(filenames):
            rel = f"{rel_dir}/{fname}" if rel_dir else fname
            if _should_skip_arcname(rel):
                continue
            try:
                stat = os.stat(os.path.join(dirpath, fname))
            except OSError:
                continue
            count += 1
            total += stat.st_size
            changed = max(stat.st_mtime_ns, stat.st_ctime_ns)
            if changed > newest:
                newest = changed
    return count, total, newest


def mark_dirty(name, token=BUILTIN_TOKEN):
    """Remember that a profile's working copy may hold unsaved mutations."""
    name = sanitize_profile_name(name)
    if is_incognito(name):
        return
    with _DIRTY_LOCK:
        _DIRTY.add((name, token))

def forget_profile(name, token=BUILTIN_TOKEN):
    """Drop the cached session and dirty state of a renamed/deleted profile."""
    name = sanitize_profile_name(name)
    if is_incognito(name):
        # Never create a fresh throwaway root just to forget the old one.
        # Match every spelling: a project may store "incognito" while the
        # canonical selector name is "Incognito".  Only the named session is
        # dropped: a run's own Incognito session does not touch another's.
        scope = incognito_scope(name)

        def same_session(key):
            return is_incognito(key[0]) and incognito_scope(key[0]) == scope

        root = incognito_root(create=False, scope=scope)
        with _LOCK:
            for key in [k for k in _SESSIONS if same_session(k)]:
                _SESSIONS.pop(key, None)
        with _DIRTY_LOCK:
            for key in [k for k in _DIRTY if same_session(k)]:
                _DIRTY.discard(key)
        with _FINGERPRINT_LOCK:
            if root:
                _LAST_FINGERPRINTS.pop((os.path.abspath(root), token), None)
        return
    root = working_root(name, token)
    with _LOCK:
        for key in [k for k in _SESSIONS if k[0] == name and k[1] == root]:
            _SESSIONS.pop(key, None)
    with _DIRTY_LOCK:
        for key in [k for k in _DIRTY if k[0] == name and k[1] == token]:
            _DIRTY.discard(key)
    with _FINGERPRINT_LOCK:
        _LAST_FINGERPRINTS.pop((os.path.abspath(root), token), None)

def _sync_one(name, token):
    """Snapshot one working copy over its archive; True when up to date."""
    name = sanitize_profile_name(name)
    if is_incognito(name):
        return True
    root = working_root(name, token)
    archive = wsp_path(name, token)
    key = (os.path.abspath(root), token)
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
            with _FINGERPRINT_LOCK:
                _LAST_FINGERPRINTS[key] = _tree_fingerprint(root)
            return True
        before = _tree_fingerprint(root)
        with _FINGERPRINT_LOCK:
            if (os.path.exists(archive)
                    and _LAST_FINGERPRINTS.get(key) == before):
                return True
        zip_working_dir(root, archive, token)
        # Only remember the fingerprint when the tree stayed still during the
        # zip.  If it changed, the archive may not contain the newest bytes and
        # the next sync must run again.
        after = _tree_fingerprint(root)
        with _FINGERPRINT_LOCK:
            if after == before:
                _LAST_FINGERPRINTS[key] = after
            else:
                _LAST_FINGERPRINTS.pop(key, None)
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
                if not is_incognito(name):
                    pending.add((name, BUILTIN_TOKEN))
    for name, token in sorted(pending):
        if is_incognito(name):
            with _DIRTY_LOCK:
                _DIRTY.discard((name, token))
            continue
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
