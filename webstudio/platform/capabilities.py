# -*- coding: utf-8 -*-
"""Runtime capability flags, without importing GTK or WebKit."""

import os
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


def webview2_runtime_available():
    """Whether the Microsoft Edge WebView2 Evergreen Runtime is installed."""
    if not IS_WINDOWS:
        return False
    try:
        from webstudio.browser.chromium.runtime import runtime_available
        return bool(runtime_available())
    except Exception:
        return False


def webview2_binding_available():
    """Whether WebStudio can create a WebView2 controller."""
    if not IS_WINDOWS:
        return False
    try:
        from webstudio.browser.chromium import binding_available
        return bool(binding_available())
    except Exception:
        return False


def webview2_available():
    """Whether the legacy Windows WebView2 backend is usable.

    WebView2 is no longer selected, but keeping this probe lets older callers
    report the runtime without trying to load the deleted child-HWND host.
    """
    return webview2_runtime_available() and webview2_binding_available()


def cef2gtk_available():
    """Whether the staged official CEF off-screen runtime is present."""
    if not (IS_WINDOWS or IS_LINUX):
        return False
    try:
        from webstudio.browser.cef2gtk import native
        return bool(native.runtime_available())
    except Exception:
        return False


def browser_available():
    # WebView2 runtime detection remains available for diagnostics, but the
    # legacy child-HWND backend is no longer selectable on any platform.
    return webkit_available() or cef2gtk_available()


def browser_backend():
    """The embedded browser backend name for this platform."""
    if IS_WINDOWS:
        return "cef2gtk" if cef2gtk_available() else "none"
    if IS_LINUX:
        from webstudio.settings.ui_preferences import (
            compatibility_mode_enabled,
        )
        if compatibility_mode_enabled():
            return "cef2gtk" if cef2gtk_available() else "none"
    if webkit_available():
        return "webkit"
    if cef2gtk_available():
        return "cef2gtk"
    return "none"


def portal_available():
    """Whether the freedesktop background portal applies."""
    return IS_LINUX and bool(os.environ.get("DBUS_SESSION_BUS_ADDRESS"))
