# -*- coding: utf-8 -*-
"""Factory for the WebView2 automation driver."""

from webstudio.browser.webview2.driver import WebView2BrowserDriver


def create_webview2_driver(parent_window):
    """Attach an automation session to the embedded WebView2 panel."""
    driver = WebView2BrowserDriver(parent_window)
    driver.startup()
    return driver


__all__ = ["create_webview2_driver"]
