# -*- coding: utf-8 -*-
"""Notification and background capability flags.

Linux uses the freedesktop background portal and GApplication notifications.
Windows uses a native notification-area icon (``Shell_NotifyIconW``); the icon
shows balloon/toast notices and provides Open and Quit actions.
"""

import sys

IS_WINDOWS = sys.platform == "win32"


def native_notifications_available():
    """Whether this platform has a non-GIO notification backend."""
    return IS_WINDOWS


def notifications_available():
    """Whether some notification backend is available."""
    return native_notifications_available() or not IS_WINDOWS


def background_available():
    """Whether closing the last window can leave the app running."""
    return True


def background_mode():
    """The background implementation to use on this platform."""
    return "portal" if not IS_WINDOWS else "tray"


def background_preference_supported(preference):
    """Whether a stored background preference can be honored here."""
    return bool(preference) and background_available()


def get_native_notifier(app):
    """Return the cached Windows tray backend for ``app``, creating it once."""
    if not native_notifications_available():
        return None
    notifier = getattr(app, "_native_notifier", None)
    if notifier is not None:
        return notifier
    from webstudio.platform.windows_tray import WindowsTray
    notifier = WindowsTray(
        on_open=getattr(app, "activate", None),
        on_quit=getattr(app, "quit_completely", None),
        dispatch=getattr(app, "_dispatch_to_main_loop", None),
    )
    try:
        app._native_notifier = notifier
    except Exception:
        pass
    return notifier
