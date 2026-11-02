# -*- coding: utf-8 -*-
"""Factory for the cef2gtk automation driver."""

from webstudio.browser.cef2gtk.driver import Cef2GtkBrowserDriver


def create_cef2gtk_driver(parent_window):
    """Attach an automation session to the embedded CEF browser panel."""
    driver = Cef2GtkBrowserDriver(parent_window)
    driver.startup()
    return driver


__all__ = ["create_cef2gtk_driver"]
