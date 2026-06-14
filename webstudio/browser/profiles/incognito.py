# -*- coding: utf-8 -*-
"""Lifecycle of the built-in, never-saved Incognito profile."""

import atexit

from webstudio.browser.profiles.names import (
    BUILTIN_TOKEN, INCOGNITO_PROFILE,
)
from webstudio.browser.profiles.paths import (
    cleanup_incognito_paths, reset_incognito_paths,
)
from webstudio.browser.profiles.sync import forget_profile


def reset_incognito():
    """Start a new temporary session, discarding the old one."""
    forget_profile(INCOGNITO_PROFILE, BUILTIN_TOKEN)
    reset_incognito_paths()


def cleanup_incognito():
    """Delete the current session and any roots left by dead processes."""
    forget_profile(INCOGNITO_PROFILE, BUILTIN_TOKEN)
    cleanup_incognito_paths()


atexit.register(cleanup_incognito)
