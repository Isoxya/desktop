# -*- coding: utf-8 -*-
"""The WebView2 GTK host creates, resizes and closes a controller."""

import sys
import unittest

from tests.support import require_gtk


@require_gtk
@unittest.skipUnless(sys.platform == "win32", "Win32 host test")
class WebView2HostTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import gi

        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        from gi.repository import Adw

        Adw.init()
        cls.app = Adw.Application(
            application_id="com.github.allaeddineomc.WebStudio.HostTest")
        cls.app.register(None)

    def test_host_realizes_with_an_hwnd_and_bounds(self):
        from gi.repository import Adw, GLib
        from webstudio.browser.webview2.host import WebView2Host

        state = {}

        class FakeController:
            def __init__(self):
                self.bounds = None
                self.navigated = []
                self.closed = False

            def set_bounds(self, x, y, width, height, scale):
                self.bounds = (x, y, width, height, scale)

            def navigate(self, uri):
                self.navigated.append(uri)

            def close(self):
                self.closed = True

        def factory(hwnd, bounds, scale, profile_name, host):
            state["factory"] = (hwnd, bounds, scale, profile_name)
            state["controller"] = FakeController()
            return state["controller"]

        window = Adw.ApplicationWindow(application=self.app)
        window.set_default_size(360, 240)
        host = WebView2Host(controller_factory=factory, profile_name="Work")
        window.set_content(host)
        window.present()

        loop = GLib.MainLoop()

        def check():
            controller = state.get("controller")
            if controller is not None and controller.bounds \
                    and controller.bounds[2] > 0:
                loop.quit()
                return GLib.SOURCE_REMOVE
            return GLib.SOURCE_CONTINUE

        timeout = GLib.timeout_add(20, check)
        GLib.timeout_add(2000, loop.quit)
        loop.run()
        if GLib.MainContext.default().find_source_by_id(timeout) is not None:
            GLib.source_remove(timeout)

        self.assertIn("factory", state)
        hwnd, _initial_bounds, scale, profile = state["factory"]
        controller = state["controller"]
        self.assertGreater(hwnd, 0)
        self.assertEqual(profile, "Work")
        self.assertGreaterEqual(scale, 1)
        self.assertIsNotNone(controller.bounds)
        self.assertGreater(controller.bounds[2], 0)
        self.assertGreater(controller.bounds[3], 0)

        host.load_uri("https://example.test/")
        self.assertEqual(controller.navigated, ["https://example.test/"])
        self.assertEqual(host.get_uri(), "https://example.test/")

        window.destroy()
        self.assertTrue(controller.closed)

    def test_async_controller_is_attached_and_cancelled_with_the_request(self):
        from gi.repository import Adw, GLib
        from webstudio.browser.webview2.host import WebView2Host

        state = {}

        class FakeController:
            def __init__(self):
                self.bounds = None
                self.navigated = []
                self.closed = False

            def set_bounds(self, x, y, width, height, scale):
                self.bounds = (x, y, width, height, scale)

            def navigate(self, uri):
                self.navigated.append(uri)

            def close(self):
                self.closed = True

        class FakeRequest:
            def __init__(self, controller):
                self.controller = controller
                self.cancelled = False

            def cancel(self):
                self.cancelled = True
                self.controller.close()

        def factory(hwnd, bounds, scale, profile_name, host):
            controller = FakeController()
            request = FakeRequest(controller)
            state["controller"] = controller
            state["request"] = request
            return request

        window = Adw.ApplicationWindow(application=self.app)
        window.set_default_size(360, 240)
        host = WebView2Host(controller_factory=factory)
        window.set_content(host)
        window.present()

        loop = GLib.MainLoop()

        def wait_for_request():
            if "request" in state:
                loop.quit()
                return GLib.SOURCE_REMOVE
            return GLib.SOURCE_CONTINUE

        timeout = GLib.timeout_add(20, wait_for_request)
        GLib.timeout_add(2000, loop.quit)
        loop.run()
        if GLib.MainContext.default().find_source_by_id(timeout) is not None:
            GLib.source_remove(timeout)

        self.assertIn("request", state)
        controller = state["controller"]
        request = state["request"]
        host.attach_controller(controller)
        self.assertIsNotNone(controller.bounds)
        self.assertGreater(controller.bounds[2], 0)

        host.load_uri("https://example.test/async")
        self.assertEqual(controller.navigated, ["https://example.test/async"])

        window.destroy()
        self.assertTrue(request.cancelled)
        self.assertTrue(controller.closed)


if __name__ == "__main__":
    unittest.main()
