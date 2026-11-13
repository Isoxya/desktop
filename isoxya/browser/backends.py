# -*- coding: utf-8 -*-
"""Embedded browser backend selection and capability reporting.

This module is the GTK-free boundary between the rest of the application and
the platform browser implementation.  It never imports a browser runtime at
module import time; callers get a small capability record they can show in the
UI or turn into a clear error before starting a browser run.
"""

from dataclasses import dataclass


WEBKIT = "webkit"
CEF2GTK = "cef2gtk"
NONE = "none"

WEBKIT_LABEL = "WebKitGTK"
CEF2GTK_LABEL = "CEF (GTK off-screen)"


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
    from isoxya.platform import capabilities
    return capabilities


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


def cef2gtk_info():
    """The CEF off-screen backend record for Windows."""
    caps = _capabilities()
    if not caps.IS_WINDOWS:
        return BackendInfo(
            CEF2GTK, CEF2GTK_LABEL, False,
            "The CEF off-screen backend is only used on Windows.")

    try:
        from isoxya.browser.cef2gtk import native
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
        return cef2gtk_info()
    if caps.IS_LINUX:
        return webkit_info()
    return none_info(
        "The embedded browser is only supported on Linux and Windows.")


def unavailable_message(info=None):
    """A multiline message suitable for a browser-panel placeholder."""
    info = info or select_backend()
    if info.name == WEBKIT:
        return ("WebKitGTK (WebKit 6.0) is not available.\n"
                "Embedded browser preview requires python3-webkit6.")
    if info.name == CEF2GTK:
        return ("The CEF off-screen browser runtime is not available.\n"
                "Stage cef2gtk/runtime/ with cef2gtk.dll, libcef.dll and the "
                "CEF resource files.")
    return info.reason or "No embedded browser backend is available."


__all__ = [
    "BackendInfo", "CEF2GTK", "CEF2GTK_LABEL", "NONE", "WEBKIT",
    "WEBKIT_LABEL", "cef2gtk_info", "none_info", "select_backend",
    "unavailable_message", "webkit_info",
]
