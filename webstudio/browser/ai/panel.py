# -*- coding: utf-8 -*-
"""Showing and verifying the built-in browser panel."""

import time

from webstudio.browser.ai.bridge import pump
from webstudio.browser.ai.common import BrowserToolError


def panel_visible(window):
    """True when the built-in browser is on screen (attached or detached)."""
    detached = getattr(window, "detached_browser_window", None)
    if detached is not None:
        try:
            return bool(detached.get_visible())
        except Exception:
            return False
    stack = getattr(window, "sidebar_stack", None)
    split = getattr(window, "overlay_split_view", None)
    if stack is None or split is None:
        return False
    try:
        return (stack.get_visible_child_name() == "browser"
                and bool(split.get_show_sidebar()))
    except Exception:
        return False

def show_panel(window):
    """Bring the built-in browser on screen without changing its tabs."""
    detached = getattr(window, "detached_browser_window", None)
    if detached is not None:
        try:
            detached.present()
            return True
        except Exception:
            return False
    show = getattr(window, "_show_panel", None)
    if callable(show):
        try:
            show("browser")
            return True
        except Exception:
            return False
    toggle = getattr(window, "on_toggle_browser_sidebar", None)
    if callable(toggle):
        try:
            toggle(None)
            return True
        except Exception:
            return False
    return False

def ensure_visible(window):
    """Open the panel when needed, then verify it is actually on screen."""
    if panel_visible(window):
        return
    show_panel(window)
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline:
        pump(0.03)
        if panel_visible(window):
            return
    raise BrowserToolError(
        "The built-in browser could not be shown. Open the browser panel and "
        "try again.")
