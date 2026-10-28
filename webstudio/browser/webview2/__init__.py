# -*- coding: utf-8 -*-
"""Windows WebView2 backend.

The COM host is intentionally behind ``binding_available()`` so the rest of
the application can report the runtime and binding state before any WebView2
DLL is loaded.  A binding is usable only on Windows with both the official
loader and the Evergreen Runtime present.
"""

from webstudio.browser.webview2.cdp import (
    CDPClient, CDPCancelledError, CDPClosedError, CDPCommandError, CDPError,
    CDPEventSubscription, CDPProtocolError, CDPTimeoutError,
)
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


# The in-house environment/controller binding is implemented; loader discovery
# still decides whether this machine can actually load it.
BINDING_AVAILABLE = True


def binding_available():
    """Whether WebStudio can create a WebView2 controller on this machine."""
    return BINDING_AVAILABLE and loader_available()


__all__ = [
    "BINDING_AVAILABLE", "CDPClient", "CDPCancelledError", "CDPClosedError",
    "CDPCommandError", "CDPError", "CDPEventSubscription", "CDPProtocolError",
    "CDPTimeoutError", "EnvironmentOptions", "WebView2Loader",
    "WebView2LoaderError", "WebView2Runtime", "binding_available",
    "ensure_user_data_folder", "environment_options", "find_loader",
    "find_runtime", "load_loader", "loader_available", "runtime_available",
    "user_data_folder",
]
