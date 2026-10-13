# -*- coding: utf-8 -*-
"""Notification and background capability flags."""

import sys

IS_WINDOWS = sys.platform == "win32"


def notifications_available():
    """Windows uses tray/in-app notices until toasts are wired up."""
    return not IS_WINDOWS


def background_available():
    """Background mode without the freedesktop portal uses a tray icon."""
    return not IS_WINDOWS


def background_mode():
    """The background implementation to use on this platform."""
    return "portal" if not IS_WINDOWS else "tray"


def background_preference_supported(preference):
    """Whether a stored background preference can be honored here.

    The preference can survive a move between platforms.  On Windows the tray
    backend is not wired yet, so leaving a saved ``True`` in place must not
    hide the application with no way to bring it back.
    """
    return bool(preference) and background_available()
