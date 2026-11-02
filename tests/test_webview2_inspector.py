# -*- coding: utf-8 -*-
"""The native WebView2 DevTools inspector facade."""

import sys
import unittest

from tests.support import require_gtk


@require_gtk
@unittest.skipUnless(sys.platform == "win32", "WebView2 inspector test")
class WebView2InspectorTest(unittest.TestCase):
    def test_native_window_signals_and_controller(self):
        from webstudio.browser.chromium.inspector import WebView2Inspector

        class FakeController:
            closed = False
            failed = False

            def __init__(self):
                self.opened = 0

            def open_dev_tools_window(self):
                self.opened += 1

        controller = FakeController()
        inspector = WebView2Inspector(controller)

        self.assertTrue(inspector.uses_native_window)
        self.assertIsNone(inspector.get_web_view())
        self.assertIs(inspector.controller, controller)

        events = []
        inspector.connect("open-window", lambda _inspector: events.append("open"))
        inspector.connect("closed", lambda _inspector: events.append("closed"))

        inspector.show()
        self.assertEqual(controller.opened, 1)
        self.assertEqual(events, ["open"])

        inspector.close()
        inspector.close()
        self.assertEqual(events, ["open", "closed"])

    def test_closed_or_failed_controller_is_rejected(self):
        from webstudio.browser.chromium.inspector import (
            WebView2Inspector, WebView2InspectorError)

        class FakeController:
            def __init__(self):
                self.closed = False
                self.failed = False

            def open_dev_tools_window(self):
                raise AssertionError("should not be called")

        for attribute in ("closed", "failed"):
            controller = FakeController()
            setattr(controller, attribute, True)
            inspector = WebView2Inspector(controller)
            with self.assertRaises(WebView2InspectorError):
                inspector.show()


if __name__ == "__main__":
    unittest.main()
