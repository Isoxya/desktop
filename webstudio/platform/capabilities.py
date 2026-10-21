# -*- coding: utf-8 -*-
"""Runtime capability flags, without importing GTK or WebKit."""

import os
import sys

IS_WINDOWS = sys.platform == "win32"
IS_LINUX = sys.platform.startswith("linux")


def _detect_wine():
    """Whether this Windows process is running under Wine.

    Wine's window surface does not blend GTK's client-side shadow the way
    DWM does on Windows, so a few visual workarounds only apply there.
    """
    if not IS_WINDOWS:
        return False
    try:
        import ctypes
        return hasattr(ctypes.windll.ntdll, "wine_get_version")
    except Exception:
        return False


IS_WINE = _detect_wine()


def _module_available(name):
    try:
        import importlib.util
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def webkit_available():
    """Whether WebKitGTK 6.0 can be imported in this process."""
    if IS_WINDOWS:
        return False
    if not _module_available("gi"):
        return False
    try:
        import importlib
        gi = importlib.import_module("gi")
        gi.require_version("WebKit", "6.0")
        importlib.import_module("gi.repository.WebKit")
        return True
    except Exception:
        return False


def webview2_available():
    """Whether the Windows WebView2 binding is available."""
    if not IS_WINDOWS:
        return False
    return _module_available("webstudio.browser.webview2")


def browser_available():
    return webkit_available() or webview2_available()


def browser_backend():
    """The embedded browser backend name for this platform."""
    if webkit_available():
        return "webkit"
    if webview2_available():
        return "webview2"
    return "none"


def portal_available():
    """Whether the freedesktop background portal applies."""
    return IS_LINUX and bool(os.environ.get("DBUS_SESSION_BUS_ADDRESS"))
