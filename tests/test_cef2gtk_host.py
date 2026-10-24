# -*- coding: utf-8 -*-
"""Small CEF host input mappings that do not need a live browser."""

import sys
import unittest
from unittest import mock

from tests.support import require_gtk


@require_gtk
@unittest.skipUnless(sys.platform == "win32", "Win32 CEF host test")
class ScrollDirectionTest(unittest.TestCase):
    def _wheel_call(self, dx, dy):
        from webstudio.browser.cef2gtk.host import Cef2GtkHost

        library = mock.Mock()
        host = mock.Mock()
        host._native = mock.Mock(library=library)
        host._native_host = 123
        host._last_mouse = (10, 20)
        host._event_modifiers.return_value = 0

        result = Cef2GtkHost._on_scroll(host, None, dx, dy)
        return result, library.cef2gtk_host_mouse_wheel.call_args

    def test_gtk_down_scroll_sends_a_negative_cef_wheel_delta(self):
        result, call = self._wheel_call(0.0, 1.0)

        self.assertTrue(result)
        self.assertEqual(call.args, (123, 10, 20, 0, 0, -120))

    def test_gtk_up_scroll_sends_a_positive_cef_wheel_delta(self):
        _, call = self._wheel_call(0.0, -1.0)

        self.assertEqual(call.args, (123, 10, 20, 0, 0, 120))

    def test_horizontal_wheel_direction_is_unchanged(self):
        _, call = self._wheel_call(1.0, 0.0)

        self.assertEqual(call.args, (123, 10, 20, 0, 120, 0))


if __name__ == "__main__":
    unittest.main()
