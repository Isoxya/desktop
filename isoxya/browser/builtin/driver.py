# -*- coding: utf-8 -*-
"""The WebDriver facade over the embedded WebKitGTK browser panel."""

from isoxya.browser.builtin.cookies import BuiltinCookieMixin
from isoxya.browser.builtin.downloads import BuiltinDownloadMixin
from isoxya.browser.builtin.elements import BuiltinElementMixin
from isoxya.browser.builtin.mainloop import BuiltinMainLoopMixin
from isoxya.browser.builtin.navigation import BuiltinNavigationMixin
from isoxya.browser.builtin.screenshot import BuiltinScreenshotMixin
from isoxya.browser.builtin.uploads import BuiltinUploadMixin
from isoxya.browser.builtin.windows import BuiltinWindowMixin


class BuiltinBrowserDriver(
        BuiltinMainLoopMixin, BuiltinNavigationMixin, BuiltinElementMixin,
        BuiltinScreenshotMixin, BuiltinCookieMixin, BuiltinDownloadMixin,
        BuiltinUploadMixin, BuiltinWindowMixin):
    """WebDriver facade over the embedded WebKitGTK browser panel."""

    IS_BUILTIN = True
