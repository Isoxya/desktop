# -*- coding: utf-8 -*-
"""Where profile archives and working copies live."""

import os
import shutil
import tempfile
import threading

from webstudio.app.paths import app_cache_dir, app_data_dir
from webstudio.browser.profiles.names import (
    BUILTIN_TOKEN, incognito_scope, is_incognito, sanitize_profile_name,
    wsp_filename,
)


LIBRARY_ROOT = None

DATA_ROOT = os.path.join(app_data_dir(), "browser_profiles")

CACHE_ROOT = os.path.join(app_cache_dir(), "browser_profiles")

COPIES_DIRNAME = "_browser_copies"

CACHE_DIR_NAMES = {
    "cache", "caches", "cache2", "code cache", "code_cache", "gpucache",
    "shadercache", "grshadercache", "dawncache", "startupcache", "crashpad",
    "thumbnails", "cachestorage",
}

LOCK_FILE_NAMES = {
    "lock", "parent.lock", ".parentlock", "lockfile", "singletonlock",
    "singletonsocket", "singletoncookie",
}

_SESSIONS = {}

_LOCK = threading.Lock()          # guards _SESSIONS

_DIRTY = set()                    # (name, token) pairs with unsaved mutations

_DIRTY_LOCK = threading.Lock()    # guards _DIRTY

_SYNC_LOCK = threading.Lock()     # serializes zip/unpack/delete file work

# The temporary profile gets one throwaway root per scope and reset (the shared
# session has the empty scope; a run can have its own).  Keeping the path here
# (rather than in DATA_ROOT) is what makes "not saved" true even when WebKit
# writes cookies and local storage to disk while the app is running.
_INCOGNITO_ROOTS = {}
_INCOGNITO_LOCK = threading.Lock()
_INCOGNITO_PREFIX = "webstudio-incognito-"


def _pid_is_alive(pid):
    """Best-effort check used to clean roots left by crashed processes."""
    if pid == os.getpid():
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return True
    return True


def _cleanup_stale_incognito_roots_locked():
    """Remove throwaway roots whose owning process is gone."""
    try:
        entries = os.listdir(tempfile.gettempdir())
    except OSError:
        return
    for entry in entries:
        if not entry.startswith(_INCOGNITO_PREFIX):
            continue
        root = os.path.join(tempfile.gettempdir(), entry)
        if root in _INCOGNITO_ROOTS.values() or not os.path.isdir(root):
            continue
        try:
            pid = int(entry[len(_INCOGNITO_PREFIX):].split("-", 1)[0])
            stat = os.stat(root)
        except (OSError, ValueError):
            continue
        if stat.st_uid != os.getuid():
            continue
        # A root of this process other than the live one is retired: a live
        # WebView may have recreated it after a reset, so remove it even
        # though our own PID is still alive.  Roots of other processes are
        # only removed once their owner is gone.
        if pid != os.getpid() and _pid_is_alive(pid):
            continue
        shutil.rmtree(root, ignore_errors=True)


def cleanup_stale_incognito_roots():
    """Public cleanup hook for app startup and tests."""
    with _INCOGNITO_LOCK:
        _cleanup_stale_incognito_roots_locked()


def incognito_root(create=True, scope=""):
    """Current throwaway root of an Incognito session, or None."""
    with _INCOGNITO_LOCK:
        current = _INCOGNITO_ROOTS.get(scope)
        if current and os.path.isdir(current):
            return current
        if not create:
            return None
        _cleanup_stale_incognito_roots_locked()
        root = tempfile.mkdtemp(
            prefix=f"{_INCOGNITO_PREFIX}{os.getpid()}-")
        os.makedirs(os.path.join(root, "data"), exist_ok=True)
        os.makedirs(os.path.join(root, "cache"), exist_ok=True)
        _INCOGNITO_ROOTS[scope] = root
        return root


def incognito_dirs(create=True, scope=""):
    """``(data_dir, cache_dir)`` of an Incognito session's temporary files."""
    root = incognito_root(create=create, scope=scope)
    if root is None:
        return None, None
    return os.path.join(root, "data"), os.path.join(root, "cache")


def reset_incognito_paths(scope=""):
    """Discard one session's temporary root so its next use starts afresh."""
    with _INCOGNITO_LOCK:
        root = _INCOGNITO_ROOTS.pop(scope, None)
    if root:
        shutil.rmtree(root, ignore_errors=True)


def cleanup_incognito_paths():
    """Delete every current root and any roots left by dead processes."""
    with _INCOGNITO_LOCK:
        scopes = list(_INCOGNITO_ROOTS)
    for scope in scopes:
        reset_incognito_paths(scope)
    cleanup_stale_incognito_roots()


def library_root():
    """Directory holding the ``.wsp`` archives (created on demand)."""
    root = LIBRARY_ROOT or os.path.join(
        os.path.dirname(os.path.abspath(DATA_ROOT)), "profile_library")
    try:
        os.makedirs(root, exist_ok=True)
    except OSError as exc:
        print(f"Could not create the profile library at {root}: {exc}")
    return root

def profile_dirs(name):
    """``(data_dir, cache_dir)`` of a built-in profile.

    Persistent profiles are described without creating their directories.  The
    Incognito profile is different: it needs a live throwaway root, so asking
    for its paths creates the temporary session on first use.
    """
    name = sanitize_profile_name(name)
    if is_incognito(name):
        return incognito_dirs(scope=incognito_scope(name))
    return os.path.join(DATA_ROOT, name), os.path.join(CACHE_ROOT, name)

def working_root(name, token=BUILTIN_TOKEN):
    """Working copy directory a profile's archive is unpacked into."""
    name = sanitize_profile_name(name)
    if is_incognito(name):
        return incognito_dirs(scope=incognito_scope(name))[0]
    if token and token != BUILTIN_TOKEN:
        base = os.path.join(DATA_ROOT, COPIES_DIRNAME, token)
        try:
            os.makedirs(base, exist_ok=True)
        except OSError as exc:
            print(f"Could not create the profile copy directory {base}: {exc}")
        return os.path.join(base, name)
    return os.path.join(DATA_ROOT, name)

def wsp_path(name, token=BUILTIN_TOKEN):
    """Full path of a profile's archive inside the library.

    The Incognito profile has no archive at all, so an empty path is returned.
    Every writer guards against it; the empty value also keeps a stale archive
    from a pre-reservation install from being unpacked into the session.
    """
    if is_incognito(name):
        return ""
    return os.path.join(library_root(), wsp_filename(name, token))
