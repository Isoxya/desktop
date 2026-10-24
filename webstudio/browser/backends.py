# -*- coding: utf-8 -*-
"""Embedded browser backend selection and capability reporting.

This module is the GTK-free boundary between the rest of the application and
the platform browser implementation.  It never imports WebKit or WebView2 at
module import time; callers get a small capability record they can show in the
UI or turn into a clear error before starting a browser run.
"""

from dataclasses import dataclass


WEBKIT = "webkit"
WEBVIEW2 = "webview2"
CEF2GTK = "cef2gtk"
NONE = "none"

WEBKIT_LABEL = "WebKitGTK"
WEBVIEW2_LABEL = "WebView2"
CEF2GTK_LABEL = "CEF (GTK off-screen)"

# The UI keeps this in application preferences.  A process-wide cache lets the
# browser and headless code select a backend without reading app_settings.json
# on every tab creation.  ``None`` means "read the preference on first use".
_compatibility_mode = None


@dataclass(frozen=True)
class BackendInfo:
    """What the current platform can offer the embedded browser."""

    name: str
    label: str
    available: bool
    reason: str = ""
    runtime_version: str = ""
    runtime_path: str = ""

    @property
    def is_available(self):
        return self.available

    def unavailable_message(self):
        """A user-facing explanation for an unavailable backend."""
        return self.reason or f"{self.label} is not available."


def _capabilities():
    from webstudio.platform import capabilities
    return capabilities


def set_compatibility_mode(enabled):
    """Apply the Linux CEF compatibility preference for this process."""
    global _compatibility_mode
    _compatibility_mode = bool(enabled)


def reset_compatibility_mode():
    """Forget the cached preference, so the next call reads the file again."""
    global _compatibility_mode
    _compatibility_mode = None


def compatibility_mode_enabled():
    """Whether Linux should use the CEF backend instead of WebKitGTK."""
    if _compatibility_mode is not None:
        return bool(_compatibility_mode)
    from webstudio.settings.ui_preferences import (
        compatibility_mode_enabled as read_preference,
    )
    return bool(read_preference())


def webkit_info():
    """The WebKitGTK backend record for this platform."""
    caps = _capabilities()
    if caps.webkit_available():
        return BackendInfo(WEBKIT, WEBKIT_LABEL, True)
    if caps.IS_WINDOWS:
        reason = ("WebKitGTK is not available on Windows. "
                  "Windows uses the CEF off-screen backend.")
    else:
        reason = ("WebKitGTK (WebKit 6.0) is not available. "
                  "Install python3-webkit6.")
    return BackendInfo(WEBKIT, WEBKIT_LABEL, False, reason)


def webview2_info():
    """The WebView2 backend record, including runtime detection."""
    caps = _capabilities()
    if not caps.IS_WINDOWS:
        return BackendInfo(
            WEBVIEW2, WEBVIEW2_LABEL, False,
            "WebView2 is only available on Windows.")

    try:
        from webstudio.browser.chromium import binding_available
        from webstudio.browser.chromium.runtime import find_runtime
    except Exception as exc:  # pragma: no cover - defensive import guard
        return BackendInfo(
            WEBVIEW2, WEBVIEW2_LABEL, False,
            f"The WebView2 backend could not be loaded: {exc}")

    runtime = find_runtime()
    if runtime is None:
        return BackendInfo(
            WEBVIEW2, WEBVIEW2_LABEL, False,
            "Microsoft Edge WebView2 Runtime is not installed. "
            "Install the Evergreen Runtime and restart WebStudio.")

    if not binding_available():
        return BackendInfo(
            WEBVIEW2, WEBVIEW2_LABEL, False,
            "Microsoft Edge WebView2 Runtime is installed, but the WebStudio "
            "WebView2 loader/host is not available. Ship WebView2Loader.dll "
            "beside WebStudio.",
            runtime_version=runtime.version,
            runtime_path=runtime.client_path)

    return BackendInfo(
        WEBVIEW2, WEBVIEW2_LABEL, True,
        runtime_version=runtime.version,
        runtime_path=runtime.client_path)


def cef2gtk_info():
    """The CEF off-screen backend record for Windows and Linux."""
    caps = _capabilities()
    if not (caps.IS_WINDOWS or caps.IS_LINUX):
        return BackendInfo(
            CEF2GTK, CEF2GTK_LABEL, False,
            "The CEF off-screen backend is only available on Linux and "
            "Windows.")

    try:
        from webstudio.browser.cef2gtk import native
    except Exception as exc:  # pragma: no cover - defensive import guard
        return BackendInfo(
            CEF2GTK, CEF2GTK_LABEL, False,
            f"The CEF off-screen backend could not be loaded: {exc}")

    runtime = native.find_runtime()
    if runtime is None:
        return BackendInfo(
            CEF2GTK, CEF2GTK_LABEL, False, native.runtime_reason())
    return BackendInfo(
        CEF2GTK, CEF2GTK_LABEL, True,
        runtime_version="CEF 134",
        runtime_path=str(runtime))


def none_info(reason="No embedded browser backend is available."):
    return BackendInfo(NONE, "Built-in Browser", False, reason)


def select_backend():
    """The backend this platform should use, available or not."""
    caps = _capabilities()
    if caps.IS_WINDOWS:
        # Windows uses CEF OSR. The old child-HWND WebView2 backend is kept
        # only as a compatibility source tree, not as the selected backend.
        return cef2gtk_info()
    if caps.IS_LINUX:
        if compatibility_mode_enabled():
            return cef2gtk_info()
        return webkit_info()
    return none_info(
        "The embedded browser is only supported on Linux and Windows.")


def backend_label():
    """The UI label for the selected backend."""
    info = select_backend()
    if info.name == CEF2GTK:
        return "Built-in Browser (CEF)"
    if info.name == WEBVIEW2:
        return "Built-in Browser (WebView2)"
    if info.name == WEBKIT:
        return "Built-in Browser (WebKitGTK)"
    return "Built-in Browser"


def unavailable_message(info=None):
    """A multiline message suitable for a browser-panel placeholder."""
    info = info or select_backend()
    if info.name == WEBKIT:
        return ("WebKitGTK (WebKit 6.0) is not available.\n"
                "Embedded browser preview requires python3-webkit6.")
    if info.name == CEF2GTK:
        caps = _capabilities()
        if caps.IS_LINUX:
            files = "cef2gtk.so, libcef.so and the CEF resource files"
        else:
            files = "cef2gtk.dll, libcef.dll and the CEF resource files"
        return ("The CEF off-screen browser runtime is not available.\n"
                f"Stage cef2gtk/runtime/ with {files}.")
    if info.name == WEBVIEW2:
        if info.runtime_version:
            return ("Microsoft Edge WebView2 Runtime "
                    f"{info.runtime_version} is installed, but the WebStudio "
                    "WebView2 loader/host is not available. Ship "
                    "WebView2Loader.dll beside WebStudio.")
        return ("WebView2 is not available.\n"
                "Install the Microsoft Edge WebView2 Runtime, then restart "
                "WebStudio.")
    return info.reason or "No embedded browser backend is available."


def has_backend():
    """Whether a usable embedded browser backend is present."""
    return select_backend().available


__all__ = [
    "BackendInfo", "CEF2GTK", "CEF2GTK_LABEL", "NONE", "WEBKIT",
    "WEBKIT_LABEL", "WEBVIEW2", "WEBVIEW2_LABEL", "backend_label",
    "cef2gtk_info", "compatibility_mode_enabled", "has_backend", "none_info",
    "reset_compatibility_mode", "select_backend", "set_compatibility_mode",
    "unavailable_message", "webkit_info", "webview2_info",
]
