# -*- coding: utf-8 -*-
"""WebView2 environment/controller wrappers and async request flow."""

import ctypes
import unittest
from unittest import mock

from webstudio.browser.chromium import com, controller


class _FakeComPtr:
    instances = []

    def __init__(self, pointer, owner=None):
        self.pointer = ctypes.c_void_p(pointer)
        self.calls = []
        self.released = False
        _FakeComPtr.instances.append(self)

    def invoke(self, index, restype, argtypes, args):
        self.calls.append((index, args))
        if self.pointer.value == 0xCD0:
            return 0
        if self.pointer.value == 123:
            if index == controller._CONTROLLER_GET_CORE:
                args[0]._obj.value = 0xC0DE
            elif index == controller._CONTROLLER_GET_IS_VISIBLE:
                args[0]._obj.value = 1
        elif self.pointer.value == 456:
            if index == controller._ENV_GET_BROWSER_VERSION:
                args[0]._obj.value = "value"
        elif index == controller._CORE_GET_DEVTOOLS_PROTOCOL_EVENT_RECEIVER:
            args[1]._obj.value = 0xCD0
        elif index in (
                controller._CORE_GET_SOURCE,
                controller._CORE_GET_DOCUMENT_TITLE):
            args[0]._obj.value = "value"
        elif index in (
                controller._CORE_GET_CAN_GO_BACK,
                controller._CORE_GET_CAN_GO_FORWARD):
            args[0]._obj.value = 1
        return 0

    def release(self):
        self.released = True
        self.pointer = ctypes.c_void_p()


class ControllerWrapperTest(unittest.TestCase):
    def setUp(self):
        _FakeComPtr.instances = []
        patcher = mock.patch.object(controller, "ComPtr", _FakeComPtr)
        self.addCleanup(patcher.stop)
        patcher.start()
        free_patcher = mock.patch.object(controller, "co_task_mem_free")
        self.addCleanup(free_patcher.stop)
        free_patcher.start()

    def test_bounds_are_scaled_to_physical_pixels(self):
        browser = controller.WebView2Controller(123)
        browser.set_bounds(10, 20, 300, 200, 2)
        index, args = browser._ptr.calls[-1]
        self.assertEqual(index, controller._CONTROLLER_PUT_BOUNDS)
        rect = args[0]
        self.assertEqual(
            (rect.left, rect.top, rect.right, rect.bottom),
            (20, 40, 620, 440))

    def test_visibility_focus_and_navigation(self):
        browser = controller.WebView2Controller(123)
        browser.set_visible(True)
        browser.focus()
        browser.navigate("https://example.test/")

        indices = [index for index, _args in browser._ptr.calls]
        self.assertIn(controller._CONTROLLER_PUT_IS_VISIBLE, indices)
        self.assertIn(controller._CONTROLLER_MOVE_FOCUS, indices)
        self.assertIn(controller._CONTROLLER_GET_CORE, indices)
        core = _FakeComPtr.instances[-1]
        self.assertIn(controller._CORE_NAVIGATE,
                      [index for index, _args in core.calls])

    def test_source_title_and_history_reads(self):
        browser = controller.WebView2Controller(123)
        self.assertEqual(browser.get_source(), "value")
        self.assertEqual(browser.get_title(), "value")
        self.assertTrue(browser.can_go_back())
        self.assertTrue(browser.can_go_forward())
        self.assertTrue(browser.is_visible())

    def test_close_releases_core_and_controller(self):
        browser = controller.WebView2Controller(123)
        core = browser.core
        browser.close()
        self.assertTrue(core.released)
        self.assertTrue(browser._ptr.released)
        self.assertIn(controller._CONTROLLER_CLOSE,
                      [index for index, _args in browser._ptr.calls])

    def test_open_dev_tools_window_uses_the_core_vtable(self):
        browser = controller.WebView2Controller(123)
        browser.open_dev_tools_window()
        core = _FakeComPtr.instances[-1]
        self.assertIn(
            controller._CORE_OPEN_DEVTOOLS_WINDOW,
            [index for index, _args in core.calls])

    def test_close_is_idempotent(self):
        browser = controller.WebView2Controller(123)
        browser.close()
        calls = list(browser._ptr.calls)
        browser.close()
        self.assertEqual(browser._ptr.calls, calls)

    def test_closed_and_failed_controllers_reject_com_calls(self):
        browser = controller.WebView2Controller(123)
        browser.close()
        with self.assertRaises(controller.WebView2ControllerError):
            browser.focus()

        failed = controller.WebView2Controller(123)
        failed._mark_failed()
        with self.assertRaises(controller.WebView2ControllerError):
            failed.navigate("https://example.test/")

    def test_environment_browser_version(self):
        environment = controller.WebView2Environment(456)
        self.assertEqual(environment.browser_version(), "value")
        self.assertIn(controller._ENV_GET_BROWSER_VERSION,
                      [index for index, _args in environment._ptr.calls])

    def test_event_handlers_emit_title_source_and_load_state(self):
        loads = []
        sources = []
        titles = []
        browser = controller.WebView2Controller(
            123,
            on_title_changed=titles.append,
            on_source_changed=sources.append,
            on_load_event=loads.append,
        )
        browser.install_events()
        core = browser.core
        add_indices = [index for index, _args in core.calls]
        for index in (
                controller._CORE_ADD_CONTENT_LOADING,
                controller._CORE_ADD_NAVIGATION_COMPLETED,
                controller._CORE_ADD_SOURCE_CHANGED,
                controller._CORE_ADD_DOCUMENT_TITLE_CHANGED):
            self.assertIn(index, add_indices)

        handlers = [handler for handler, _index, _token in browser._events]
        for handler in handlers:
            handler.handle(None, None)

        self.assertEqual(
            loads, [controller.LoadEvent.COMMITTED,
                    controller.LoadEvent.FINISHED])
        self.assertEqual(sources, ["value"])
        self.assertEqual(titles, ["value"])

    def test_same_document_source_change_finishes_the_load(self):
        loads = []
        browser = controller.WebView2Controller(
            123,
            on_source_changed=lambda source: None,
            on_load_event=loads.append,
        )
        browser.install_events()
        handler = next(
            item for item, _index, _token in browser._events
            if isinstance(item, controller._SourceChangedHandler))
        with mock.patch.object(controller, "_arg_bool", return_value=False):
            handler.handle(None, 1)
        self.assertEqual(loads, [controller.LoadEvent.FINISHED])

    def test_new_window_process_and_permission_events_are_registered(self):
        browser = controller.WebView2Controller(
            123,
            on_new_window=lambda uri: None,
            on_process_failed=lambda kind: None,
            on_permission_requested=lambda uri, kind: None,
        )
        browser.install_events()
        core = browser.core
        indices = [index for index, _args in core.calls]
        for index in (
                controller._CORE_ADD_NEW_WINDOW_REQUESTED,
                controller._CORE_ADD_PROCESS_FAILED,
                controller._CORE_ADD_PERMISSION_REQUESTED):
            self.assertIn(index, indices)
        browser.close()
        removed = [index for index, _args in core.calls]
        for index in (
                controller._CORE_REMOVE_NEW_WINDOW_REQUESTED,
                controller._CORE_REMOVE_PROCESS_FAILED,
                controller._CORE_REMOVE_PERMISSION_REQUESTED):
            self.assertIn(index, removed)

    def test_navigation_emits_started(self):
        loads = []
        browser = controller.WebView2Controller(123, on_load_event=loads.append)
        browser.navigate("https://example.test/")
        self.assertEqual(loads, [controller.LoadEvent.STARTED])

    def test_cdp_call_uses_the_core_vtable(self):
        browser = controller.WebView2Controller(123)
        handler = mock.Mock(pointer=ctypes.c_void_p(0xBEEF))
        browser.call_dev_tools_protocol_method(
            "Page.navigate", '{"url":"https://example.test/"}', handler)
        core = browser.core
        self.assertIn(
            controller._CORE_CALL_DEVTOOLS_PROTOCOL_METHOD,
            [index for index, _args in core.calls])

    def test_cdp_event_receiver_adds_and_removes_handlers(self):
        browser = controller.WebView2Controller(123)
        receiver = browser.get_dev_tools_protocol_event_receiver(
            "Page.loadEventFired")
        handler = mock.Mock(pointer=ctypes.c_void_p(0xBEEF))
        token = receiver.add_handler(handler)
        self.assertIsInstance(token, controller.EventRegistrationToken)
        receiver.remove_handler(token)
        receiver.close()

        indices = [index for index, _args in receiver._ptr.calls]
        self.assertIn(controller._RECEIVER_ADD_EVENT, indices)
        self.assertIn(controller._RECEIVER_REMOVE_EVENT, indices)
        self.assertTrue(receiver._ptr.released)

    def test_close_removes_event_handlers(self):
        browser = controller.WebView2Controller(
            123, on_load_event=lambda event: None)
        browser.install_events()
        core = browser.core
        browser.close()
        remove_indices = [index for index, _args in core.calls]
        self.assertIn(controller._CORE_REMOVE_CONTENT_LOADING, remove_indices)
        self.assertIn(
            controller._CORE_REMOVE_NAVIGATION_COMPLETED, remove_indices)


class CallbackTest(unittest.TestCase):
    def test_environment_error_is_forwarded(self):
        errors = []
        callback = controller.EnvironmentCompletedCallback(
            lambda environment: None, errors.append, None)
        callback.handle(com.E_FAIL, None)
        self.assertIsInstance(errors[0], com.ComError)

    def test_create_environment_passes_the_loader_arguments(self):
        class FakeLoader:
            def __init__(self):
                self.args = None

            def create_environment_with_options(self, *args):
                self.args = args
                return 0

        loader = FakeLoader()
        with mock.patch.object(
                controller, "env_browser_executable_folder",
                return_value=None):
            callback = controller.create_environment(
                "C:/data", lambda environment: None, lambda error: None,
                loader=loader)
        self.assertIsInstance(callback, controller.EnvironmentCompletedCallback)
        self.assertEqual(loader.args[0], None)
        self.assertEqual(loader.args[1], "C:/data")
        self.assertIsNone(loader.args[2])
        self.assertEqual(loader.args[3], callback.pointer)

    def test_create_environment_uses_an_external_runtime_folder(self):
        class FakeLoader:
            def __init__(self):
                self.args = None

            def create_environment_with_options(self, *args):
                self.args = args
                return 0

        loader = FakeLoader()
        with mock.patch.object(
                controller, "env_browser_executable_folder",
                return_value="C:/runtime"):
            controller.create_environment(
                "C:/data", lambda environment: None, lambda error: None,
                loader=loader)
        self.assertEqual(loader.args[0], "C:/runtime")


class _FakeController:
    def __init__(self):
        self.visible = False
        self.closed = False
        self.events_installed = False

    def set_visible(self, visible):
        self.visible = visible

    def install_events(self):
        self.events_installed = True

    def close(self):
        self.closed = True


class _FakeEnvironment:
    def __init__(self):
        self.hwnd = None
        self.closed = False
        self.on_ready = None
        self.on_error = None

    def create_controller(self, hwnd, on_ready, on_error,
                          on_title_changed=None, on_source_changed=None,
                          on_load_event=None, profile_name=None,
                          is_in_private_mode_enabled=False,
                          on_new_window=None, on_process_failed=None,
                          on_permission_requested=None):
        self.hwnd = hwnd
        self.on_ready = on_ready
        self.on_error = on_error
        self.profile_name = profile_name
        self.is_in_private_mode_enabled = is_in_private_mode_enabled
        self.callbacks = (on_title_changed, on_source_changed, on_load_event)
        self.webview2_callbacks = (
            on_new_window, on_process_failed, on_permission_requested)
        return object()

    def close(self):
        self.closed = True


class _FakeOptionsPtr:
    instances = []

    def __init__(self, pointer):
        self.pointer = ctypes.c_void_p(pointer)
        self.calls = []
        self.released = False
        _FakeOptionsPtr.instances.append(self)

    def invoke(self, index, _restype, _argtypes, args):
        self.calls.append((index, args))
        return 0

    def release(self):
        self.released = True


class _FakeEnvironment10:
    def __init__(self):
        self.calls = []
        self.released = False

    def invoke(self, index, _restype, _argtypes, args):
        self.calls.append((index, args))
        if index == controller._ENV10_CREATE_CONTROLLER_OPTIONS:
            args[0]._obj.value = 0xABC
        return 0

    def release(self):
        self.released = True


class _FakeEnvironmentPtr:
    def __init__(self, environment10):
        self.environment10 = environment10
        self.queried = []

    def query_interface(self, iid):
        self.queried.append(iid)
        return self.environment10

    def invoke(self, _index, _restype, _argtypes, _args):
        return 0

    def release(self):
        return 0


class ControllerOptionsTest(unittest.TestCase):
    def _environment(self):
        environment = controller.WebView2Environment(123)
        environment10 = _FakeEnvironment10()
        environment._ptr = _FakeEnvironmentPtr(environment10)
        _FakeOptionsPtr.instances = []
        return environment, environment10

    def test_profile_name_and_private_mode_use_environment10_options(self):
        environment, environment10 = self._environment()
        ready = []
        with mock.patch.object(controller, "ComPtr", _FakeOptionsPtr):
            callback = environment.create_controller(
                456, ready.append, lambda error: None,
                profile_name="Work", is_in_private_mode_enabled=True)
        self.assertIsInstance(callback, controller.ControllerCompletedCallback)
        self.assertEqual(
            [index for index, _args in environment10.calls], [20, 21])
        self.assertTrue(environment10.released)
        options = _FakeOptionsPtr.instances[0]
        self.assertEqual(options.pointer.value, 0xABC)
        self.assertEqual(
            [index for index, _args in options.calls], [4, 6])
        self.assertEqual(options.calls[0][1], ["Work"])
        self.assertEqual(options.calls[1][1], [1])
        self.assertFalse(options.released)
        environment.close()
        self.assertTrue(options.released)

    def test_default_controller_path_does_not_require_environment10(self):
        environment, environment10 = self._environment()
        with mock.patch.object(controller, "ComPtr", _FakeOptionsPtr):
            environment.create_controller(
                456, lambda _controller: None, lambda _error: None)
        self.assertEqual(environment10.calls, [])
        self.assertEqual(environment._ptr.queried, [])


class RequestTest(unittest.TestCase):
    def _request(self, profile_name="Work"):
        state = {}

        def fake_create_environment(
                user_data_folder, on_ready, on_error, loader=None):
            state["environment_ready"] = on_ready
            state["environment_error"] = on_error
            return object()

        ready = []
        errors = []
        with mock.patch.object(
                controller, "co_initialize", return_value=0), \
                mock.patch.object(
                    controller, "load_loader", return_value=object()), \
                mock.patch.object(
                    controller, "create_environment",
                    side_effect=fake_create_environment):
            request = controller.create_controller_async(
                123, profile_name, on_ready=ready.append,
                on_error=errors.append)
        return request, state, ready, errors

    def test_environment_and_controller_are_chained(self):
        request, state, ready, errors = self._request()
        environment = _FakeEnvironment()
        state["environment_ready"](environment)
        self.assertEqual(environment.hwnd, 123)
        self.assertEqual(environment.profile_name, "Work")
        self.assertFalse(environment.is_in_private_mode_enabled)

        browser = _FakeController()
        environment.on_ready(browser)
        self.assertTrue(browser.visible)
        self.assertTrue(browser.events_installed)
        self.assertEqual(ready, [browser])
        self.assertEqual(errors, [])

        request.cancel()
        self.assertTrue(browser.closed)
        self.assertTrue(environment.closed)

    def test_incognito_requests_private_mode_and_the_default_profile(self):
        _request, state, _ready, _errors = self._request("Incognito")
        environment = _FakeEnvironment()
        state["environment_ready"](environment)
        self.assertEqual(environment.profile_name, "Default")
        self.assertTrue(environment.is_in_private_mode_enabled)

    def test_default_profile_uses_the_base_controller_path(self):
        _request, state, _ready, _errors = self._request("Default")
        environment = _FakeEnvironment()
        state["environment_ready"](environment)
        self.assertEqual(environment.hwnd, 123)
        self.assertIsNone(environment.profile_name)
        self.assertFalse(environment.is_in_private_mode_enabled)

    def test_environment_error_is_forwarded(self):
        _request, state, _ready, errors = self._request()
        error = controller.WebView2ControllerError("boom")
        state["environment_error"](error)
        self.assertEqual(errors, [error])


if __name__ == "__main__":
    unittest.main()
