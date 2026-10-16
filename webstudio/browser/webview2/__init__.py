# -*- coding: utf-8 -*-
"""Windows WebView2 backend.

The COM host is intentionally behind ``binding_available()`` so the rest of
the application can report the runtime and binding state before any WebView2
DLL is loaded.  Until the in-house binding lands, the backend is unavailable
even when the Evergreen Runtime is installed.
"""

from webstudio.browser.webview2.environment import (
    EnvironmentOptions, ensure_user_data_folder, environment_options,
    user_data_folder,
)
from webstudio.browser.webview2.loader import (
    WebView2Loader, WebView2LoaderError, find_loader, load_loader,
    loader_available,
)
from webstudio.browser.webview2.runtime import (
    WebView2Runtime, find_runtime, runtime_available,
)


# Set to True by the in-house WebView2 host once it can create a controller.
BINDING_AVAILABLE = False


def binding_available():
    """Whether WebStudio can create a WebView2 controller."""
    return BINDING_AVAILABLE


__all__ = [
    "BINDING_AVAILABLE", "EnvironmentOptions", "WebView2Loader",
    "WebView2LoaderError", "WebView2Runtime", "binding_available",
    "ensure_user_data_folder", "environment_options", "find_loader",
    "find_runtime", "load_loader", "loader_available", "runtime_available",
    "user_data_folder",
]
