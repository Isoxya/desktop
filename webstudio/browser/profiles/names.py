# -*- coding: utf-8 -*-
"""Profile names, browser tokens and archive file names."""

import os

from webstudio.browser.config import (
    BROWSER_LABEL, BUILTIN_TOKEN,
)


DEFAULT_PROFILE = "Default"

# A permanent selector entry whose data lives in a throwaway directory.  It is
# never written to the profile library, never renamed, and never deleted.
INCOGNITO_PROFILE = "Incognito"

KNOWN_TOKENS = {BUILTIN_TOKEN}


class ProfileSessionError(RuntimeError):
    """A built-in profile could not be opened without risking the wrong data."""


# A run can have an Incognito session of its own, so two runs never share (or
# wipe) each other's.  It is the same profile with a scope after the colon:
# ``Incognito:<run id>``.  Without a scope it is the one session the editor
# and the command line use.
INCOGNITO_SCOPE_SEPARATOR = ":"


def is_incognito(name):
    """True for the built-in temporary profile (case-insensitive), scoped or
    not."""
    base = sanitize_profile_name(name).casefold()
    incognito = INCOGNITO_PROFILE.casefold()
    return (base == incognito
            or base.startswith(incognito + INCOGNITO_SCOPE_SEPARATOR))


def incognito_scope(name):
    """The scope of an Incognito profile name; ``""`` for the shared one."""
    if not is_incognito(name):
        return ""
    _head, _sep, scope = sanitize_profile_name(name).partition(
        INCOGNITO_SCOPE_SEPARATOR)
    return scope


def scoped_incognito(scope):
    """The Incognito profile name for ``scope`` (shared when empty)."""
    scope = str(scope or "").strip()
    if not scope:
        return INCOGNITO_PROFILE
    return f"{INCOGNITO_PROFILE}{INCOGNITO_SCOPE_SEPARATOR}{scope}"


def sanitize_profile_name(name):
    """Reduce ``name`` to a single, filesystem-safe path component."""
    name = str(name or "").strip()
    for sep in (os.sep, "/", "\\", "\0"):
        name = name.replace(sep, " ")
    name = name.strip(" .")
    if not name:
        return DEFAULT_PROFILE
    return name[:80]


def browser_token(_browser_name, _browser_type=None):
    """Archive token of a browser.

    The built-in browser is the only browser backend, so every browser name
    maps to the built-in token.
    """
    return BUILTIN_TOKEN


def token_to_label(token):
    """Human-readable browser label of an archive token."""
    if not token:
        return "Browser"
    return BROWSER_LABEL


def parse_wsp_filename(filename):
    """``(profile_name, browser_token)`` of a ``name.browser.wsp`` file.

    Returns ``(name, None)`` when the file name carries no known browser
    token; the caller may then consult the archive's manifest.  The profile
    name may itself contain dots.
    """
    base = os.path.basename(str(filename or ""))
    if not base.lower().endswith(".wsp"):
        return None, None
    stem = base[:-4]
    if not stem:
        return None, None
    name, dot, token = stem.rpartition(".")
    token = token.lower()
    if dot and name and token in KNOWN_TOKENS:
        return name, token
    return stem, None


def wsp_filename(name, token=BUILTIN_TOKEN):
    """Canonical archive file name of a profile."""
    return "%s.%s.wsp" % (sanitize_profile_name(name), token)
