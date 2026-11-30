# -*- coding: utf-8 -*-
"""A short system sound for a project's run-end alert."""

SENTINEL = object()


def play_notification_sound(display=SENTINEL):
    """Play the desktop's short beep, if there is one.

    ``display`` can be supplied by tests.  A missing display, a platform
    without a beep, or a failing backend is not an error: the notification is
    still useful on its own.
    """
    try:
        if display is SENTINEL:
            from gi.repository import Gdk
            display = Gdk.Display.get_default()
        if display is None:
            return False
        display.beep()
        return True
    except Exception as exc:  # pragma: no cover - depends on the GTK backend
        print(f"Could not play the run notice sound: {exc}")
        return False
