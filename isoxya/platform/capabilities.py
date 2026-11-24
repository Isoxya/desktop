# -*- coding: utf-8 -*-
"""Runtime capability flags, without importing GTK or WebKit."""

import sys

IS_WINDOWS = sys.platform == "win32"
IS_LINUX = sys.platform.startswith("linux")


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


def cef2gtk_available():
    """Whether the staged official CEF off-screen runtime is present."""
    if not IS_WINDOWS:
        return False
    try:
        from isoxya.browser.cef2gtk import native
        return bool(native.runtime_available())
    except Exception:
        return False


def browser_available():
    """Whether any supported embedded browser backend is present."""
    return webkit_available() or cef2gtk_available()


def browser_backend():
    """The embedded browser backend name for this platform."""
    if IS_WINDOWS:
        return "cef2gtk" if cef2gtk_available() else "none"
    if IS_LINUX and webkit_available():
        return "webkit"
    return "none"
