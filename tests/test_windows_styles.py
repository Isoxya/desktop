# -*- coding: utf-8 -*-
"""The platform-specific parts of the window stylesheet."""

import unittest

from tests.support import require_gtk


class WindowsStyleTest(unittest.TestCase):
    @require_gtk
    def test_windows_monospace_uses_a_scalable_family(self):
        from webstudio.ui.shell.styles import WINDOWS_MONO_FONT_CSS

        self.assertIn('"Courier New"', WINDOWS_MONO_FONT_CSS)
        self.assertIn(".command-history-text", WINDOWS_MONO_FONT_CSS)
        self.assertIn(".command-status", WINDOWS_MONO_FONT_CSS)

    @require_gtk
    def test_wine_disables_the_client_side_shadow(self):
        from webstudio.ui.shell.styles import WINE_WINDOW_CSS

        self.assertIn("window.csd", WINE_WINDOW_CSS)
        self.assertIn("box-shadow: none", WINE_WINDOW_CSS)
