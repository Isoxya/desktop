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
