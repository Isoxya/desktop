# -*- coding: utf-8 -*-
"""Element handles for the WebView2 driver.

The page-side token registry and the ``BuiltinElement`` object are shared with
the WebKitGTK driver.  WebView2 only swaps the JavaScript transport, so a
separate element implementation would duplicate the locator, property and
action logic for no benefit.
"""

from webstudio.browser.builtin.element import (
    BuiltinElement as WebView2Element,
    SwitchTo,
)
from webstudio.browser.builtin.elements import (
    BuiltinElementMixin as WebView2ElementMixin,
)

__all__ = ["SwitchTo", "WebView2Element", "WebView2ElementMixin"]
