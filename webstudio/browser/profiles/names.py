# -*- coding: utf-8 -*-
"""Profile names, browser tokens and archive file names."""

import os

from webstudio.browser.config import (
    BROWSER_LABEL, BROWSER_NAME, BROWSER_TYPE, BUILTIN_TOKEN,
)


DEFAULT_PROFILE = "Default"

KNOWN_TOKENS = {
    "webstudio", "chrome", "google-chrome", "chromium", "chromium-browser",
    "firefox", "firefox-esr", "edge", "microsoft-edge", "brave", "vivaldi",
    "opera",
}


class ProfileSessionError(RuntimeError):
    """A built-in profile could not be opened without risking the wrong data."""

def sanitize_profile_name(name):
    """Reduce ``name`` to a single, filesystem-safe path component."""
    name = str(name or "").strip()
    for sep in (os.sep, "/", "\\", "\0"):
        name = name.replace(sep, " ")
    name = name.strip(" .")
    if not name:
        return DEFAULT_PROFILE
    return name[:80]

def browser_token(browser_name, browser_type=None):
    """Archive token of a browser, e.g. ``Chrome`` -> ``chrome``."""
    if browser_type == BROWSER_TYPE or browser_name in (BROWSER_NAME, "Built-in Browser"):
        return BUILTIN_TOKEN
    token = str(browser_name or "").strip().lower().replace(" ", "-")
    return token or "unknown"

def token_to_label(token):
    """Human-readable browser label of an archive token."""
    labels = {
        "webstudio": "Built-in Browser", "chrome": "Chrome",
        "google-chrome": "Chrome", "chromium": "Chromium",
        "chromium-browser": "Chromium-browser", "firefox": "Firefox",
        "firefox-esr": "Firefox ESR", "edge": "Microsoft Edge",
        "microsoft-edge": "Microsoft Edge", "brave": "Brave",
        "vivaldi": "Vivaldi", "opera": "Opera",
    }
    if not token:
        return "Browser"
    return labels.get(token, token.capitalize())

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
