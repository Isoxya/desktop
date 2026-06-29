# -*- coding: utf-8 -*-
"""Persistent browser profiles stored as ``.wsp`` archives.

Profiles are exchanged as profile-only ``.webstudio`` bundles; the ``.wsp``
archives remain the internal storage format.  This package is the public
profile API.  The mutable roots are forwarded to
:mod:`webstudio.browser.profiles.paths`, so tests and callers can still set
``profiles.DATA_ROOT`` or ``profiles.LIBRARY_ROOT`` as before.
"""

import sys
import types

from webstudio.browser.config import (
    BROWSER_LABEL, BROWSER_NAME, BROWSER_TYPE, BUILTIN_TOKEN,
)
from webstudio.browser.profiles.archive import (
    extract_wsp, prepare_working_dir, read_manifest, zip_working_dir,
)
from webstudio.browser.profiles.discovery import (
    chrome_profile_directory, discover_browser_profiles, discover_profile_dir,
    import_from_browser_source, installed_browsers, prepare_external_profile,
    selectable_browsers,
)
from webstudio.browser.profiles.library import (
    adopt_working_dirs, clear_profile_data, create_profile, delete_profile,
    duplicate_profile, export_to_bundle, export_to_file, import_from_bundle,
    import_from_file, list_library_profiles, rename_profile,
)
from webstudio.browser.profiles.names import (
    DEFAULT_PROFILE, KNOWN_TOKENS, ProfileSessionError, browser_token,
    parse_wsp_filename, sanitize_profile_name, token_to_label, wsp_filename,
)
from webstudio.browser.profiles.paths import (
    CACHE_DIR_NAMES, COPIES_DIRNAME, LOCK_FILE_NAMES, library_root,
    profile_dirs, wsp_path, working_root,
)
from webstudio.browser.profiles.sync import (
    ensure_profile, forget_profile, mark_dirty, sync_dirty_profiles,
)

_MUTABLE_ROOTS = ("DATA_ROOT", "CACHE_ROOT", "LIBRARY_ROOT")


class _ProfilesModule(types.ModuleType):
    def __getattr__(self, name):
        if name in _MUTABLE_ROOTS:
            from webstudio.browser.profiles import paths
            return getattr(paths, name)
        raise AttributeError(
            f"module {self.__name__!r} has no attribute {name!r}")

    def __setattr__(self, name, value):
        if name in _MUTABLE_ROOTS:
            from webstudio.browser.profiles import paths
            setattr(paths, name, value)
            return
        super().__setattr__(name, value)


sys.modules[__name__].__class__ = _ProfilesModule

__all__ = [
    "BROWSER_LABEL", "BROWSER_NAME", "BROWSER_TYPE", "BUILTIN_TOKEN",
    "CACHE_DIR_NAMES", "CACHE_ROOT", "COPIES_DIRNAME", "DATA_ROOT",
    "DEFAULT_PROFILE", "KNOWN_TOKENS", "LIBRARY_ROOT", "LOCK_FILE_NAMES",
    "ProfileSessionError", "adopt_working_dirs", "browser_token",
    "chrome_profile_directory", "clear_profile_data", "create_profile",
    "delete_profile", "discover_browser_profiles", "discover_profile_dir",
    "duplicate_profile", "ensure_profile", "export_to_bundle",
    "export_to_file", "extract_wsp", "forget_profile",
    "import_from_browser_source", "import_from_bundle", "import_from_file",
    "installed_browsers", "library_root", "list_library_profiles",
    "mark_dirty", "parse_wsp_filename",
    "prepare_external_profile", "prepare_working_dir", "profile_dirs",
    "read_manifest", "rename_profile", "sanitize_profile_name",
    "selectable_browsers", "sync_dirty_profiles", "token_to_label",
    "working_root", "wsp_filename", "wsp_path", "zip_working_dir",
]
