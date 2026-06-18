# -*- coding: utf-8 -*-
"""Factory for the built-in browser driver."""

from webstudio.browser.builtin.common import HAS_WEBKIT
from webstudio.browser.builtin.driver import BuiltinBrowserDriver


def create_builtin_driver(parent_window):
    """Attach an automation session to the embedded browser panel."""
    if not HAS_WEBKIT:
        raise RuntimeError(
            "The built-in browser needs WebKitGTK (WebKit 6.0 gir), which is not "
            "available. Install python3-webkit6 or pick an external browser in Settings.")
    driver = BuiltinBrowserDriver(parent_window)
    driver.startup()
    return driver
