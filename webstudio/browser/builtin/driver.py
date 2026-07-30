# -*- coding: utf-8 -*-
"""The WebDriver facade over the embedded WebKitGTK browser panel."""

from webstudio.browser.builtin.cookies import BuiltinCookieMixin
from webstudio.browser.builtin.downloads import BuiltinDownloadMixin
from webstudio.browser.builtin.elements import BuiltinElementMixin
from webstudio.browser.builtin.mainloop import BuiltinMainLoopMixin
from webstudio.browser.builtin.navigation import BuiltinNavigationMixin
from webstudio.browser.builtin.screenshot import BuiltinScreenshotMixin
from webstudio.browser.builtin.uploads import BuiltinUploadMixin
from webstudio.browser.builtin.windows import BuiltinWindowMixin


class BuiltinBrowserDriver(
        BuiltinMainLoopMixin, BuiltinNavigationMixin, BuiltinElementMixin,
        BuiltinScreenshotMixin, BuiltinCookieMixin, BuiltinDownloadMixin,
        BuiltinUploadMixin, BuiltinWindowMixin):
    """WebDriver facade over the embedded WebKitGTK browser panel."""

    IS_BUILTIN = True
