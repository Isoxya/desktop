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
NONE = "none"

WEBKIT_LABEL = "WebKitGTK"
WEBVIEW2_LABEL = "WebView2"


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


def webkit_info():
    """The WebKitGTK backend record for this platform."""
    caps = _capabilities()
    if caps.webkit_available():
        return BackendInfo(WEBKIT, WEBKIT_LABEL, True)
    if caps.IS_WINDOWS:
        reason = ("WebKitGTK is not available on Windows. "
                  "Windows uses the WebView2 backend.")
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
        from webstudio.browser.webview2 import binding_available
        from webstudio.browser.webview2.runtime import find_runtime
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


def none_info(reason="No embedded browser backend is available."):
    return BackendInfo(NONE, "Built-in Browser", False, reason)


def select_backend():
    """The backend this platform should use, available or not."""
    caps = _capabilities()
    if caps.IS_WINDOWS:
        return webview2_info()
    if caps.IS_LINUX:
        return webkit_info()
    return none_info(
        "The embedded browser is only supported on Linux and Windows.")


def backend_label():
    """The UI label for the selected backend."""
    info = select_backend()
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
    "BackendInfo", "NONE", "WEBKIT", "WEBKIT_LABEL", "WEBVIEW2",
    "WEBVIEW2_LABEL", "backend_label", "has_backend", "none_info",
    "select_backend", "unavailable_message", "webkit_info", "webview2_info",
]
