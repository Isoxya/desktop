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
        from webstudio.browser.webview2.runtime import runtime_available
        return bool(runtime_available())
    except Exception:
        return False


def webview2_binding_available():
    """Whether WebStudio can create a WebView2 controller."""
    if not IS_WINDOWS:
        return False
    try:
        from webstudio.browser.webview2 import binding_available
        return bool(binding_available())
    except Exception:
        return False


def webview2_available():
    """Whether the Windows WebView2 backend can actually run a browser."""
    return webview2_runtime_available() and webview2_binding_available()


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
