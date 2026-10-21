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
                self.visible = None

            def set_bounds(self, x, y, width, height, scale):
                self.bounds = (x, y, width, height, scale)

            def set_visible(self, visible):
                self.visible = bool(visible)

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
        self.assertTrue(controller.visible)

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
                self.visible = None

            def set_bounds(self, x, y, width, height, scale):
                self.bounds = (x, y, width, height, scale)

            def set_visible(self, visible):
                self.visible = bool(visible)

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
        self.assertTrue(controller.visible)

        host.load_uri("https://example.test/async")
        self.assertEqual(controller.navigated, ["https://example.test/async"])

        window.destroy()
        self.assertTrue(request.cancelled)
        self.assertTrue(controller.closed)

    @staticmethod
    def _spin(milliseconds=300):
        from gi.repository import GLib

        loop = GLib.MainLoop()
        GLib.timeout_add(milliseconds, loop.quit)
        loop.run()

    def test_hidden_tab_hides_and_reveals_the_native_controller(self):
        from gi.repository import Adw
        from webstudio.browser.webview2.host import WebView2Host

        controllers = []

        class FakeController:
            def __init__(self, name):
                self.name = name
                self.bounds = None
                self.visible = None
                self.navigated = []
                self.closed = False

            def set_bounds(self, x, y, width, height, scale):
                self.bounds = (x, y, width, height, scale)

            def set_visible(self, visible):
                self.visible = bool(visible)

            def navigate(self, uri):
                self.navigated.append(uri)

            def close(self):
                self.closed = True

        def factory(name):
            def make(_hwnd, _bounds, _scale, _profile, _host):
                controller = FakeController(name)
                controllers.append(controller)
                return controller
            return make

        window = Adw.ApplicationWindow(application=self.app)
        window.set_default_size(480, 320)
        tab_view = Adw.TabView()
        window.set_content(tab_view)
        first = WebView2Host(controller_factory=factory("first"))
        second = WebView2Host(controller_factory=factory("second"))
        first.load_uri("https://first.test/")
        second.load_uri("https://second.test/")
        first_page = tab_view.append(first)
        second_page = tab_view.append(second)
        try:
            window.present()
            self._spin()
            self.assertEqual([c.name for c in controllers], ["first"])
            first_controller = controllers[0]
            self.assertTrue(first_controller.visible)

            tab_view.set_selected_page(second_page)
            self._spin()
            self.assertEqual([c.name for c in controllers], ["first", "second"])
            second_controller = controllers[1]
            self.assertFalse(first_controller.visible)
            self.assertTrue(second_controller.visible)
            self.assertEqual(second_controller.navigated,
                             ["https://second.test/"])

            tab_view.set_selected_page(first_page)
            self._spin(200)
            self.assertTrue(first_controller.visible)
            self.assertFalse(second_controller.visible)
        finally:
            window.destroy()
        self.assertTrue(first_controller.closed)
        self.assertTrue(second_controller.closed)

    def test_reparenting_recreates_the_controller_at_the_new_toplevel(self):
        from gi.repository import Adw
        from webstudio.browser.webview2.host import WebView2Host

        controllers = []

        class FakeController:
            def __init__(self):
                self.bounds = None
                self.visible = None
                self.navigated = []
                self.closed = False

            def set_bounds(self, x, y, width, height, scale):
                self.bounds = (x, y, width, height, scale)

            def set_visible(self, visible):
                self.visible = bool(visible)

            def navigate(self, uri):
                self.navigated.append(uri)

            def close(self):
                self.closed = True

        def factory(_hwnd, _bounds, _scale, _profile, _host):
            controller = FakeController()
            controllers.append(controller)
            return controller

        first_window = Adw.ApplicationWindow(application=self.app)
        second_window = Adw.ApplicationWindow(application=self.app)
        first_window.set_default_size(400, 300)
        second_window.set_default_size(400, 300)
        host = WebView2Host(controller_factory=factory)
        host.load_uri("https://keep.test/page")
        first_window.set_content(host)
        try:
            first_window.present()
            second_window.present()
            self._spin()
            original = controllers[0]
            self.assertEqual(original.navigated, ["https://keep.test/page"])

            first_window.set_content(None)
            second_window.set_content(host)
            second_window.present()
            self._spin(400)
            self.assertTrue(original.closed)
            self.assertEqual(len(controllers), 2)
            replacement = controllers[1]
            self.assertTrue(replacement.visible)
            self.assertEqual(replacement.navigated, ["https://keep.test/page"])
            self.assertEqual(host.get_uri(), "https://keep.test/page")
        finally:
            first_window.destroy()
            second_window.destroy()
        self.assertTrue(controllers[-1].closed)

    def test_synchronous_factory_error_cancels_the_returned_request(self):
        from gi.repository import Adw
        from webstudio.browser.webview2.host import WebView2Host

        state = {}

        class FakeRequest:
            def __init__(self):
                self.cancelled = False

            def cancel(self):
                self.cancelled = True

        def factory(_hwnd, _bounds, _scale, _profile, host):
            host.show_error("no runtime")
            request = FakeRequest()
            state["request"] = request
            return request

        window = Adw.ApplicationWindow(application=self.app)
        host = WebView2Host(controller_factory=factory)
        window.set_content(host)
        try:
            window.present()
            self._spin(200)
        finally:
            window.destroy()
        self.assertTrue(state["request"].cancelled)
        self.assertIsNone(host._controller_request)

    def test_failed_navigation_and_history_actions_clear_the_load_state(self):
        from webstudio.browser.webview2.host import WebView2Host

        class FakeController:
            def __init__(self):
                self.closed = False

            def navigate(self, _uri):
                raise RuntimeError("rejected")

            def go_back(self):
                raise RuntimeError("no history")

            def close(self):
                self.closed = True

        host = WebView2Host(controller_factory=lambda *_args: None)
        host._install_webview2_hooks = lambda: None
        controller = FakeController()
        host.attach_controller(controller)

        with self.assertRaises(RuntimeError):
            host.load_uri("https://rejected.test/")
        self.assertFalse(host._loading)
        self.assertEqual(host._pending_uri, "")

        with self.assertRaises(RuntimeError):
            host.go_back()
        self.assertFalse(host._loading)

        host._close_controller()
        self.assertTrue(controller.closed)

    def test_evaluate_callback_matches_the_webkit_async_shape(self):
        from webstudio.browser.builtin.script import javascript_to_python
        from webstudio.browser.webview2.host import WebView2Host

        host = WebView2Host(controller_factory=lambda *_args: None)
        host._evaluate_javascript_value = lambda _script, _kwargs: {"ok": 7}
        state = {}

        def callback(source, result, user_data):
            state["source"] = source
            state["result"] = result
            state["user_data"] = user_data

        host.evaluate_javascript(
            "return 1;", -1, None, None, None, callback, "data")
        self.assertIs(state["source"], host)
        self.assertEqual(state["user_data"], "data")
        self.assertEqual(
            javascript_to_python(host.evaluate_javascript_finish(
                state["result"])),
            {"ok": 7})

        def fail(_script, _kwargs):
            raise RuntimeError("boom")

        host._evaluate_javascript_value = fail
        host.evaluate_javascript(
            "throw 1;", -1, None, None, None, callback, None)
        with self.assertRaises(RuntimeError):
            host.evaluate_javascript_finish(state["result"])


if __name__ == "__main__":
    unittest.main()
