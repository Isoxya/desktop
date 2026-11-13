# -*- coding: utf-8 -*-
"""Automation driver for the cef2gtk backend.

The CDP driver mixins are transport-neutral once the host exposes a
synchronous ``cdp`` client.  CEF's DevTools observer provides exactly that
surface, so the driver only needs to identify itself as a CEF host.
"""

from isoxya.browser.cdp.driver import CdpBrowserDriver


class Cef2GtkBrowserDriver(CdpBrowserDriver):
    """WebDriver-shaped facade over embedded cef2gtk tabs."""

    IS_BUILTIN = True
    IS_CEF2GTK = True
    IS_CDP = True


__all__ = ["Cef2GtkBrowserDriver", "create_cef2gtk_driver"]


def create_cef2gtk_driver(parent_window):
    """Attach an automation session to the embedded CEF browser panel."""
    driver = Cef2GtkBrowserDriver(parent_window)
    driver.startup()
    return driver
