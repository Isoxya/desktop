# -*- coding: utf-8 -*-
"""Where profile archives and working copies live."""

import os
import threading

from webstudio.app.paths import app_cache_dir, app_data_dir
from webstudio.browser.profiles.names import (
    BUILTIN_TOKEN, DEFAULT_PROFILE, sanitize_profile_name, wsp_filename,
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
    """``(data_dir, cache_dir)`` of a built-in profile without creating them."""
    name = sanitize_profile_name(name)
    return os.path.join(DATA_ROOT, name), os.path.join(CACHE_ROOT, name)

def working_root(name, token=BUILTIN_TOKEN):
    """Working copy directory a profile's archive is unpacked into."""
    name = sanitize_profile_name(name)
    if token and token != BUILTIN_TOKEN:
        base = os.path.join(DATA_ROOT, COPIES_DIRNAME, token)
        try:
            os.makedirs(base, exist_ok=True)
        except OSError as exc:
            print(f"Could not create the profile copy directory {base}: {exc}")
        return os.path.join(base, name)
    return os.path.join(DATA_ROOT, name)

def wsp_path(name, token=BUILTIN_TOKEN):
    """Full path of a profile's archive inside the library."""
    return os.path.join(library_root(), wsp_filename(name, token))
