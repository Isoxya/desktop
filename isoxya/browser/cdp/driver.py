# -*- coding: utf-8 -*-
"""Action-facing browser driver backed by embedded CDP.

The driver deliberately reuses the WebKitGTK driver's element registry and
JavaScript helpers.  Only the transport changes: page scripts are evaluated
through ``Runtime.evaluate`` on the browser host instead of WebKit's
``evaluate_javascript``.  This keeps the action catalog on one stable,
backend-neutral surface.
"""

from isoxya.browser.builtin.elements import BuiltinElementMixin
from isoxya.browser.builtin.windows import BuiltinWindowMixin
from isoxya.browser.cdp.cookies import CdpCookieMixin
from isoxya.browser.cdp.downloads import CdpDownloadMixin
from isoxya.browser.cdp.mainloop import CdpMainLoopMixin
from isoxya.browser.cdp.navigation import CdpNavigationMixin
from isoxya.browser.cdp.screenshots import CdpScreenshotMixin
from isoxya.browser.cdp.uploads import CdpUploadMixin


class CdpBrowserDriver(
        CdpMainLoopMixin,
        CdpNavigationMixin,
        BuiltinElementMixin,
        CdpScreenshotMixin,
        CdpCookieMixin,
        CdpDownloadMixin,
        CdpUploadMixin,
        BuiltinWindowMixin):
    """WebDriver-shaped facade over one or more embedded CDP tabs."""

    IS_BUILTIN = True
    IS_CDP = True


__all__ = ["CdpBrowserDriver"]
