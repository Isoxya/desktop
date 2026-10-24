# -*- coding: utf-8 -*-
"""Chromium browser primitives and the legacy WebView2 binding.

CEF and WebView2 share the CDP client, script bridge, element registry,
dialogs, downloads and related helpers in this package.  The WebView2 COM
host remains behind ``binding_available()`` so the rest of the application
can report its runtime state before any WebView2 DLL is loaded.
"""

from webstudio.browser.chromium.cdp import (
    CDPClient, CDPCancelledError, CDPClosedError, CDPCommandError, CDPError,
    CDPEventSubscription, CDPProtocolError, CDPTimeoutError,
)
from webstudio.browser.chromium.environment import (
    EnvironmentOptions, ensure_user_data_folder, environment_options,
    user_data_folder,
)
from webstudio.browser.chromium.loader import (
    WebView2Loader, WebView2LoaderError, find_loader, load_loader,
    loader_available,
)
from webstudio.browser.chromium.runtime import (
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
