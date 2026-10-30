# -*- coding: utf-8 -*-
"""Action-facing browser driver backed by embedded WebView2 CDP.

The driver deliberately reuses the WebKitGTK driver's element registry and
JavaScript helpers.  Only the transport changes: page scripts are evaluated
through ``Runtime.evaluate`` on the WebView2 controller instead of WebKit's
``evaluate_javascript``.  This keeps the action catalog on one stable,
backend-neutral surface.
"""

from webstudio.browser.builtin.elements import BuiltinElementMixin
from webstudio.browser.builtin.windows import BuiltinWindowMixin
from webstudio.browser.webview2.cookies import WebView2CookieMixin
from webstudio.browser.webview2.downloads import WebView2DownloadMixin
from webstudio.browser.webview2.mainloop import WebView2MainLoopMixin
from webstudio.browser.webview2.navigation import WebView2NavigationMixin
from webstudio.browser.webview2.screenshots import WebView2ScreenshotMixin
from webstudio.browser.webview2.uploads import WebView2UploadMixin


class WebView2BrowserDriver(
        WebView2MainLoopMixin,
        WebView2NavigationMixin,
        BuiltinElementMixin,
        WebView2ScreenshotMixin,
        WebView2CookieMixin,
        WebView2DownloadMixin,
        WebView2UploadMixin,
        BuiltinWindowMixin):
    """WebDriver-shaped facade over one or more embedded WebView2 tabs."""

    IS_BUILTIN = True
    IS_WEBVIEW2 = True


__all__ = ["WebView2BrowserDriver"]
