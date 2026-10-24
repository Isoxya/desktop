# -*- coding: utf-8 -*-
"""Automation driver for the cef2gtk backend.

The WebView2 driver mixins are transport-neutral once the host exposes a
synchronous ``cdp`` client.  CEF's DevTools observer provides exactly that
surface, so the driver only needs to identify itself as a CEF host.
"""

from webstudio.browser.chromium.driver import WebView2BrowserDriver


class Cef2GtkBrowserDriver(WebView2BrowserDriver):
    """WebDriver-shaped facade over embedded cef2gtk tabs."""

    IS_BUILTIN = True
    IS_CEF2GTK = True
    IS_WEBVIEW2 = True


__all__ = ["Cef2GtkBrowserDriver"]
