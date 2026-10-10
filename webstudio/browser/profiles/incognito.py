# -*- coding: utf-8 -*-
"""Lifecycle of the built-in, never-saved Incognito profile."""

import atexit

from webstudio.browser.profiles.names import (
    BUILTIN_TOKEN, INCOGNITO_PROFILE, scoped_incognito,
)
from webstudio.browser.profiles.paths import (
    cleanup_incognito_paths, reset_incognito_paths,
)
from webstudio.browser.profiles.sync import forget_profile


def reset_incognito(scope=""):
    """Start a new temporary session, discarding the old one.

    ``scope`` picks a run's own session; the default is the shared one.
    """
    forget_profile(scoped_incognito(scope), BUILTIN_TOKEN)
    reset_incognito_paths(scope)


def cleanup_incognito():
    """Delete the current session and any roots left by dead processes."""
    forget_profile(INCOGNITO_PROFILE, BUILTIN_TOKEN)
    cleanup_incognito_paths()


atexit.register(cleanup_incognito)
