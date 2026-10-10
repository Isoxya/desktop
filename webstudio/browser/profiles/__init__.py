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
from webstudio.browser.profiles.incognito import (
    cleanup_incognito, reset_incognito,
)
from webstudio.browser.profiles.library import (
    adopt_working_dirs, clear_profile_data, create_profile, delete_profile,
    duplicate_profile, export_to_bundle, export_to_file, import_from_bundle,
    import_from_file, incognito_record, list_library_profiles,
    list_profile_choices, rename_profile,
)
from webstudio.browser.profiles.names import (
    DEFAULT_PROFILE, INCOGNITO_PROFILE, KNOWN_TOKENS, ProfileSessionError,
    browser_token, incognito_scope, is_incognito, parse_wsp_filename,
    sanitize_profile_name, scoped_incognito, token_to_label, wsp_filename,
)
from webstudio.browser.profiles.paths import (
    CACHE_DIR_NAMES, COPIES_DIRNAME, LOCK_FILE_NAMES,
    cleanup_stale_incognito_roots, incognito_dirs, incognito_root, library_root,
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
    "DEFAULT_PROFILE", "INCOGNITO_PROFILE", "KNOWN_TOKENS", "LIBRARY_ROOT",
    "LOCK_FILE_NAMES", "ProfileSessionError", "adopt_working_dirs",
    "browser_token", "cleanup_incognito", "cleanup_stale_incognito_roots",
    "clear_profile_data", "create_profile", "delete_profile",
    "duplicate_profile", "ensure_profile", "export_to_bundle",
    "export_to_file", "extract_wsp", "forget_profile", "incognito_dirs",
    "incognito_record", "incognito_root", "import_from_bundle",
    "import_from_file", "incognito_scope", "is_incognito", "library_root",
    "list_library_profiles", "list_profile_choices", "mark_dirty",
    "parse_wsp_filename", "prepare_working_dir", "profile_dirs",
    "read_manifest", "rename_profile", "reset_incognito",
    "sanitize_profile_name", "scoped_incognito", "sync_dirty_profiles",
    "token_to_label",
    "working_root", "wsp_filename", "wsp_path", "zip_working_dir",
]
