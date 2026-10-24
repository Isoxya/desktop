# -*- coding: utf-8 -*-
"""In-house WebView2 environment and controller binding.

The environment is created asynchronously by ``WebView2Loader.dll``.  The
controller is then created for a Win32 ``HWND`` and exposes the small slice of
``ICoreWebView2`` the GTK host and UI need: bounds, visibility, focus,
navigation, history, source, title, and the raw CDP call/event-receiver entry
points.  The synchronous CDP facade lives in :mod:`webstudio.browser.chromium.cdp`.
"""

import ctypes

from webstudio.browser import profiles
from webstudio.browser.chromium.com import (
    ComCallback, ComError, ComEventHandler, ComPtr, EventRegistrationToken,
    HRESULT, IID_ICoreWebView2ContentLoadingEventHandler,
    IID_ICoreWebView2CreateCoreWebView2ControllerCompletedHandler,
    IID_ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler,
    IID_ICoreWebView2DocumentTitleChangedEventHandler,
    IID_ICoreWebView2Environment10,
    IID_ICoreWebView2NavigationCompletedEventHandler,
    IID_ICoreWebView2NewWindowRequestedEventHandler,
    IID_ICoreWebView2PermissionRequestedEventHandler,
    IID_ICoreWebView2ProcessFailedEventHandler,
    IID_ICoreWebView2SourceChangedEventHandler, RECT,
    check_hresult, co_initialize, co_task_mem_free, take_string,
)
from webstudio.browser.chromium.environment import (
    browser_executable_folder as env_browser_executable_folder,
    environment_options,
)
from webstudio.browser.chromium.events import LoadEvent
from webstudio.browser.chromium.loader import load_loader


_ENV_CREATE_CONTROLLER = 3
_ENV_GET_BROWSER_VERSION = 5
_ENV10_CREATE_CONTROLLER_OPTIONS = 20
_ENV10_CREATE_CONTROLLER_WITH_OPTIONS = 21

_OPTIONS_PUT_PROFILE_NAME = 4
_OPTIONS_PUT_IN_PRIVATE_MODE = 6

_CONTROLLER_GET_IS_VISIBLE = 3
_CONTROLLER_PUT_IS_VISIBLE = 4
_CONTROLLER_GET_BOUNDS = 5
_CONTROLLER_PUT_BOUNDS = 6
_CONTROLLER_MOVE_FOCUS = 12
_CONTROLLER_CLOSE = 24
_CONTROLLER_GET_CORE = 25

_CORE_GET_SOURCE = 4
_CORE_NAVIGATE = 5
_CORE_ADD_CONTENT_LOADING = 9
_SOURCE_GET_IS_NEW_DOCUMENT = 3
_CORE_REMOVE_CONTENT_LOADING = 10
_CORE_ADD_SOURCE_CHANGED = 11
_CORE_REMOVE_SOURCE_CHANGED = 12
_CORE_ADD_NAVIGATION_COMPLETED = 15
_CORE_REMOVE_NAVIGATION_COMPLETED = 16
_CORE_ADD_SCRIPT_DIALOG_OPENING = 21
_CORE_REMOVE_SCRIPT_DIALOG_OPENING = 22
_CORE_ADD_PERMISSION_REQUESTED = 23
_CORE_REMOVE_PERMISSION_REQUESTED = 24
_CORE_ADD_PROCESS_FAILED = 25
_CORE_REMOVE_PROCESS_FAILED = 26
_CORE_RELOAD = 31
_CORE_CALL_DEVTOOLS_PROTOCOL_METHOD = 36
_CORE_GET_CAN_GO_BACK = 38
_CORE_GET_CAN_GO_FORWARD = 39
_CORE_GO_BACK = 40
_CORE_GO_FORWARD = 41
_CORE_GET_DEVTOOLS_PROTOCOL_EVENT_RECEIVER = 42
_CORE_ADD_NEW_WINDOW_REQUESTED = 44
_CORE_REMOVE_NEW_WINDOW_REQUESTED = 45
_CORE_ADD_DOCUMENT_TITLE_CHANGED = 46
_CORE_REMOVE_DOCUMENT_TITLE_CHANGED = 47
_CORE_GET_DOCUMENT_TITLE = 48
_CORE_OPEN_DEVTOOLS_WINDOW = 51

_NEW_WINDOW_GET_URI = 3
_NEW_WINDOW_PUT_HANDLED = 6
_PROCESS_FAILED_GET_KIND = 3
_PERMISSION_GET_URI = 3
_PERMISSION_GET_KIND = 4
_PERMISSION_GET_USER_INITIATED = 5
_PERMISSION_GET_STATE = 6
_PERMISSION_PUT_STATE = 7

_PERMISSION_STATE_ALLOW = 1
_PERMISSION_STATE_DENY = 2

_MOVE_FOCUS_PROGRAMMATIC = 0

_RECEIVER_ADD_EVENT = 3
_RECEIVER_REMOVE_EVENT = 4


class WebView2ControllerError(RuntimeError):
    """The WebView2 environment or controller could not be created."""


class EnvironmentCompletedCallback(ComCallback):
    IID = IID_ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler

    def __init__(self, on_ready, on_error, loader):
        self._on_ready = on_ready
        self._on_error = on_error
        self._loader = loader
        super().__init__()

    def handle(self, result, pointer):
        if result < 0:
            self._on_error(ComError(
                result, "CreateCoreWebView2EnvironmentWithOptions"))
            return
        if not pointer:
            self._on_error(WebView2ControllerError(
                "WebView2 returned a null environment."))
            return
        environment = WebView2Environment(pointer, loader=self._loader)
        try:
            environment._ptr.add_ref()
        except Exception:
            pass
        self._on_ready(environment)


class ControllerCompletedCallback(ComCallback):
    IID = IID_ICoreWebView2CreateCoreWebView2ControllerCompletedHandler

    def __init__(self, on_ready, on_error, environment,
                 on_title_changed=None, on_source_changed=None,
                 on_load_event=None, on_new_window=None,
                 on_process_failed=None, on_permission_requested=None):
        self._on_ready = on_ready
        self._on_error = on_error
        self._environment = environment
        self._on_title_changed = on_title_changed
        self._on_source_changed = on_source_changed
        self._on_load_event = on_load_event
        self._on_new_window = on_new_window
        self._on_process_failed = on_process_failed
        self._on_permission_requested = on_permission_requested
        super().__init__()

    def handle(self, result, pointer):
        if result < 0:
            self._on_error(ComError(
                result, "CreateCoreWebView2Controller"))
            return
        if not pointer:
            self._on_error(WebView2ControllerError(
                "WebView2 returned a null controller."))
            return
        controller = WebView2Controller(
            pointer,
            environment=self._environment,
            on_title_changed=self._on_title_changed,
            on_source_changed=self._on_source_changed,
            on_load_event=self._on_load_event,
            on_new_window=self._on_new_window,
            on_process_failed=self._on_process_failed,
            on_permission_requested=self._on_permission_requested,
        )
        try:
            controller._ptr.add_ref()
        except Exception:
            pass
        self._on_ready(controller)


class _ContentLoadingHandler(ComEventHandler):
    IID = IID_ICoreWebView2ContentLoadingEventHandler

    def __init__(self, controller):
        self._controller = controller
        super().__init__()

    def handle(self, _sender, _args):
        self._controller._emit_load(LoadEvent.COMMITTED)


class _SourceChangedHandler(ComEventHandler):
    IID = IID_ICoreWebView2SourceChangedEventHandler

    def __init__(self, controller):
        self._controller = controller
        super().__init__()

    def handle(self, _sender, args_pointer):
        self._controller._emit_source(self._controller.get_source())
        if not args_pointer:
            return
        # A fragment/history navigation does not reload the document and does
        # not raise NavigationCompleted.  Finish the load here so automation
        # waiting for the page does not run into its timeout.
        try:
            is_new_document = _arg_bool(
                ComPtr(args_pointer), _SOURCE_GET_IS_NEW_DOCUMENT)
        except Exception:
            is_new_document = True
        if not is_new_document:
            self._controller._emit_load(LoadEvent.FINISHED)


class _NavigationCompletedHandler(ComEventHandler):
    IID = IID_ICoreWebView2NavigationCompletedEventHandler

    def __init__(self, controller):
        self._controller = controller
        super().__init__()

    def handle(self, _sender, _args):
        self._controller._emit_load(LoadEvent.FINISHED)


class _DocumentTitleChangedHandler(ComEventHandler):
    IID = IID_ICoreWebView2DocumentTitleChangedEventHandler

    def __init__(self, controller):
        self._controller = controller
        super().__init__()

    def handle(self, _sender, _args):
        self._controller._emit_title(self._controller.get_title())


def _arg_string(pointer, index):
    value = ctypes.c_wchar_p()
    check_hresult(pointer.invoke(
        index,
        HRESULT,
        [ctypes.POINTER(ctypes.c_wchar_p)],
        [ctypes.byref(value)],
    ), "WebView2 event argument string")
    return take_string(value)


def _arg_int(pointer, index):
    value = ctypes.c_int(0)
    check_hresult(pointer.invoke(
        index,
        HRESULT,
        [ctypes.POINTER(ctypes.c_int)],
        [ctypes.byref(value)],
    ), "WebView2 event argument int")
    return int(value.value)


def _arg_bool(pointer, index):
    return bool(_arg_int(pointer, index))


def _put_bool(pointer, index, value):
    return check_hresult(pointer.invoke(
        index,
        HRESULT,
        [ctypes.c_int],
        [1 if value else 0],
    ), "WebView2 event argument setter")


class _NewWindowRequestedHandler(ComEventHandler):
    IID = IID_ICoreWebView2NewWindowRequestedEventHandler

    def __init__(self, controller):
        self._controller = controller
        super().__init__()

    def handle(self, _sender, args_pointer):
        if not args_pointer:
            return
        args = ComPtr(args_pointer)
        uri = _arg_string(args, _NEW_WINDOW_GET_URI)
        # Suppress WebView2's separate popup window; the GTK tab view owns
        # browser windows in WebStudio.
        try:
            _put_bool(args, _NEW_WINDOW_PUT_HANDLED, True)
        except Exception:
            pass
        self._controller._emit_new_window(uri)


class _ProcessFailedHandler(ComEventHandler):
    IID = IID_ICoreWebView2ProcessFailedEventHandler

    def __init__(self, controller):
        self._controller = controller
        super().__init__()

    def handle(self, _sender, args_pointer):
        if not args_pointer:
            return
        args = ComPtr(args_pointer)
        try:
            kind = _arg_int(args, _PROCESS_FAILED_GET_KIND)
        except Exception:
            kind = -1
        self._controller._mark_failed()
        self._controller._emit_process_failed(kind)


class _PermissionRequestedHandler(ComEventHandler):
    IID = IID_ICoreWebView2PermissionRequestedEventHandler

    def __init__(self, controller):
        self._controller = controller
        super().__init__()

    def handle(self, _sender, args_pointer):
        if not args_pointer:
            return
        args = ComPtr(args_pointer)
        try:
            uri = _arg_string(args, _PERMISSION_GET_URI)
        except Exception:
            uri = ""
        try:
            kind = _arg_int(args, _PERMISSION_GET_KIND)
        except Exception:
            kind = 0
        # State remains DEFAULT, so WebView2 keeps its normal user prompt.
        self._controller._emit_permission_requested(uri, kind)


class WebView2DevToolsProtocolEventReceiver:
    """A ``ICoreWebView2DevToolsProtocolEventReceiver`` wrapper."""

    def __init__(self, pointer):
        self._ptr = ComPtr(pointer)

    def add_handler(self, handler):
        token = EventRegistrationToken()
        result = self._ptr.invoke(
            _RECEIVER_ADD_EVENT,
            HRESULT,
            [ctypes.c_void_p, ctypes.POINTER(EventRegistrationToken)],
            [handler.pointer, ctypes.byref(token)],
        )
        check_hresult(result, "add_DevToolsProtocolEventReceived")
        return token

    def remove_handler(self, token):
        result = self._ptr.invoke(
            _RECEIVER_REMOVE_EVENT,
            HRESULT,
            [EventRegistrationToken],
            [token],
        )
        check_hresult(result, "remove_DevToolsProtocolEventReceived")

    def close(self):
        self._ptr.release()


class WebView2Environment:
    """A ``ICoreWebView2Environment`` wrapper."""

    def __init__(self, pointer, loader=None):
        self._ptr = ComPtr(pointer)
        self._loader = loader
        self._callbacks = []
        self._controller_options = []

    def browser_version(self):
        value = ctypes.c_wchar_p()
        result = self._ptr.invoke(
            _ENV_GET_BROWSER_VERSION,
            HRESULT,
            [ctypes.POINTER(ctypes.c_wchar_p)],
            [ctypes.byref(value)],
        )
        check_hresult(result, "get_BrowserVersionString")
        text = value.value or ""
        co_task_mem_free(value)
        return text

    def create_controller(self, hwnd, on_ready, on_error,
                          on_title_changed=None, on_source_changed=None,
                          on_load_event=None, profile_name=None,
                          is_in_private_mode_enabled=False,
                          on_new_window=None, on_process_failed=None,
                          on_permission_requested=None):
        callback = ControllerCompletedCallback(
            on_ready, on_error, self,
            on_title_changed=on_title_changed,
            on_source_changed=on_source_changed,
            on_load_event=on_load_event,
            on_new_window=on_new_window,
            on_process_failed=on_process_failed,
            on_permission_requested=on_permission_requested,
        )
        self._callbacks.append(callback)
        if profile_name or is_in_private_mode_enabled:
            self._create_controller_with_options(
                hwnd, callback, profile_name, is_in_private_mode_enabled)
            return callback
        result = self._ptr.invoke(
            _ENV_CREATE_CONTROLLER,
            HRESULT,
            [ctypes.c_void_p, ctypes.c_void_p],
            [ctypes.c_void_p(hwnd), callback.pointer],
        )
        check_hresult(result, "CreateCoreWebView2Controller")
        return callback

    def _create_controller_with_options(
            self, hwnd, callback, profile_name, is_in_private_mode_enabled):
        try:
            environment10 = self._ptr.query_interface(
                IID_ICoreWebView2Environment10)
        except Exception as exc:
            raise WebView2ControllerError(
                "This WebView2 Runtime is too old for named profiles or "
                "private mode (ICoreWebView2Environment10 is unavailable)."
            ) from exc
        options = None
        try:
            pointer = ctypes.c_void_p()
            check_hresult(environment10.invoke(
                _ENV10_CREATE_CONTROLLER_OPTIONS,
                HRESULT,
                [ctypes.POINTER(ctypes.c_void_p)],
                [ctypes.byref(pointer)],
            ), "CreateCoreWebView2ControllerOptions")
            if not pointer.value:
                raise WebView2ControllerError(
                    "WebView2 returned null controller options.")
            options = ComPtr(pointer.value)
            if profile_name:
                check_hresult(options.invoke(
                    _OPTIONS_PUT_PROFILE_NAME,
                    HRESULT,
                    [ctypes.c_wchar_p],
                    [str(profile_name)],
                ), "put_ProfileName")
            if is_in_private_mode_enabled:
                check_hresult(options.invoke(
                    _OPTIONS_PUT_IN_PRIVATE_MODE,
                    HRESULT,
                    [ctypes.c_int],
                    [1],
                ), "put_IsInPrivateModeEnabled")
            check_hresult(environment10.invoke(
                _ENV10_CREATE_CONTROLLER_WITH_OPTIONS,
                HRESULT,
                [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p],
                [ctypes.c_void_p(hwnd), options.pointer, callback.pointer],
            ), "CreateCoreWebView2ControllerWithOptions")
            # Keep the options alive until the environment closes; the
            # controller creation call may hold it asynchronously.
            self._controller_options.append(options)
            options = None
        finally:
            if options is not None:
                options.release()
            environment10.release()

    def close(self):
        for options in self._controller_options:
            try:
                options.release()
            except Exception:
                pass
        self._controller_options = []
        self._ptr.release()


class WebView2Controller:
    """A ``ICoreWebView2Controller`` plus the base ``ICoreWebView2``."""

    def __init__(self, pointer, environment=None, on_title_changed=None,
                 on_source_changed=None, on_load_event=None,
                 on_new_window=None, on_process_failed=None,
                 on_permission_requested=None):
        self._ptr = ComPtr(pointer)
        self._environment = environment
        self._core = None
        self._on_title_changed = on_title_changed
        self._on_source_changed = on_source_changed
        self._on_load_event = on_load_event
        self._on_new_window = on_new_window
        self._on_process_failed = on_process_failed
        self._on_permission_requested = on_permission_requested
        self._events = []
        self._events_installed = False
        self._closed = False
        self._failed = False
        self.event_error = None

    @property
    def closed(self):
        """Whether :meth:`close` has already run for this controller."""
        return self._closed

    @property
    def failed(self):
        """Whether WebView2 reported that the browser process failed."""
        return self._failed

    def _ensure_open(self):
        if self._closed:
            raise WebView2ControllerError(
                "The WebView2 controller has been closed.")
        if self._failed:
            raise WebView2ControllerError(
                "The WebView2 browser process failed.")

    def _mark_failed(self):
        """Remember a browser-process failure so later calls do not touch COM."""
        self._failed = True

    # -- events ----------------------------------------------------------- #
    def install_events(self):
        """Register title, source, and load-state event handlers."""
        if self._events_installed:
            return
        self._events_installed = True
        try:
            if self._on_load_event is not None:
                self._add_event(
                    _CORE_ADD_CONTENT_LOADING,
                    _CORE_REMOVE_CONTENT_LOADING,
                    _ContentLoadingHandler(self),
                )
                self._add_event(
                    _CORE_ADD_NAVIGATION_COMPLETED,
                    _CORE_REMOVE_NAVIGATION_COMPLETED,
                    _NavigationCompletedHandler(self),
                )
            if self._on_source_changed is not None:
                self._add_event(
                    _CORE_ADD_SOURCE_CHANGED,
                    _CORE_REMOVE_SOURCE_CHANGED,
                    _SourceChangedHandler(self),
                )
            if self._on_title_changed is not None:
                self._add_event(
                    _CORE_ADD_DOCUMENT_TITLE_CHANGED,
                    _CORE_REMOVE_DOCUMENT_TITLE_CHANGED,
                    _DocumentTitleChangedHandler(self),
                )
            if self._on_new_window is not None:
                self._add_event(
                    _CORE_ADD_NEW_WINDOW_REQUESTED,
                    _CORE_REMOVE_NEW_WINDOW_REQUESTED,
                    _NewWindowRequestedHandler(self),
                )
            if self._on_process_failed is not None:
                self._add_event(
                    _CORE_ADD_PROCESS_FAILED,
                    _CORE_REMOVE_PROCESS_FAILED,
                    _ProcessFailedHandler(self),
                )
            if self._on_permission_requested is not None:
                self._add_event(
                    _CORE_ADD_PERMISSION_REQUESTED,
                    _CORE_REMOVE_PERMISSION_REQUESTED,
                    _PermissionRequestedHandler(self),
                )
        except Exception as exc:
            self.event_error = exc

    def _add_event(self, add_index, remove_index, handler):
        token = EventRegistrationToken()
        result = self.core.invoke(
            add_index,
            HRESULT,
            [ctypes.c_void_p, ctypes.POINTER(EventRegistrationToken)],
            [handler.pointer, ctypes.byref(token)],
        )
        check_hresult(result, "add WebView2 event handler")
        self._events.append((handler, remove_index, token))

    def _remove_events(self):
        events = self._events
        self._events = []
        if self._core is None:
            return
        for _handler, remove_index, token in events:
            try:
                self._core.invoke(
                    remove_index,
                    HRESULT,
                    [EventRegistrationToken],
                    [token],
                )
            except Exception:
                pass

    def _emit_load(self, event):
        if self._on_load_event is not None:
            self._on_load_event(event)

    def _emit_source(self, source):
        if self._on_source_changed is not None:
            self._on_source_changed(source)

    def _emit_title(self, title):
        if self._on_title_changed is not None:
            self._on_title_changed(title)

    def _emit_new_window(self, uri):
        if self._on_new_window is not None:
            self._on_new_window(uri)

    def _emit_process_failed(self, kind):
        if self._on_process_failed is not None:
            self._on_process_failed(kind)

    def _emit_permission_requested(self, uri, kind):
        if self._on_permission_requested is not None:
            self._on_permission_requested(uri, kind)

    @property
    def core(self):
        self._ensure_open()
        if self._core is None:
            value = ctypes.c_void_p()
            result = self._ptr.invoke(
                _CONTROLLER_GET_CORE,
                HRESULT,
                [ctypes.POINTER(ctypes.c_void_p)],
                [ctypes.byref(value)],
            )
            check_hresult(result, "get_CoreWebView2")
            if not value.value:
                raise WebView2ControllerError(
                    "WebView2 returned a null CoreWebView2.")
            self._core = ComPtr(value.value)
        return self._core

    def set_bounds(self, x, y, width, height, scale=1):
        self._ensure_open()
        scale = float(scale or 1)
        if scale <= 0:
            scale = 1.0
        left = int(round(x * scale))
        top = int(round(y * scale))
        right = left + int(round(width * scale))
        bottom = top + int(round(height * scale))
        result = self._ptr.invoke(
            _CONTROLLER_PUT_BOUNDS,
            HRESULT,
            [RECT],
            [RECT(left, top, right, bottom)],
        )
        check_hresult(result, "put_Bounds")

    def set_visible(self, visible):
        self._ensure_open()
        result = self._ptr.invoke(
            _CONTROLLER_PUT_IS_VISIBLE,
            HRESULT,
            [ctypes.c_int],
            [1 if visible else 0],
        )
        check_hresult(result, "put_IsVisible")

    def is_visible(self):
        self._ensure_open()
        value = ctypes.c_int(0)
        result = self._ptr.invoke(
            _CONTROLLER_GET_IS_VISIBLE,
            HRESULT,
            [ctypes.POINTER(ctypes.c_int)],
            [ctypes.byref(value)],
        )
        check_hresult(result, "get_IsVisible")
        return bool(value.value)

    def focus(self):
        self._ensure_open()
        result = self._ptr.invoke(
            _CONTROLLER_MOVE_FOCUS,
            HRESULT,
            [ctypes.c_int],
            [_MOVE_FOCUS_PROGRAMMATIC],
        )
        check_hresult(result, "MoveFocus")

    def navigate(self, uri):
        self._ensure_open()
        result = self.core.invoke(
            _CORE_NAVIGATE,
            HRESULT,
            [ctypes.c_wchar_p],
            [str(uri or "")],
        )
        check_hresult(result, "Navigate")
        self._emit_load(LoadEvent.STARTED)

    def get_source(self):
        self._ensure_open()
        value = ctypes.c_wchar_p()
        result = self.core.invoke(
            _CORE_GET_SOURCE,
            HRESULT,
            [ctypes.POINTER(ctypes.c_wchar_p)],
            [ctypes.byref(value)],
        )
        check_hresult(result, "get_Source")
        text = value.value or ""
        co_task_mem_free(value)
        return text

    def get_title(self):
        self._ensure_open()
        value = ctypes.c_wchar_p()
        result = self.core.invoke(
            _CORE_GET_DOCUMENT_TITLE,
            HRESULT,
            [ctypes.POINTER(ctypes.c_wchar_p)],
            [ctypes.byref(value)],
        )
        check_hresult(result, "get_DocumentTitle")
        text = value.value or ""
        co_task_mem_free(value)
        return text

    def can_go_back(self):
        self._ensure_open()
        value = ctypes.c_int(0)
        result = self.core.invoke(
            _CORE_GET_CAN_GO_BACK,
            HRESULT,
            [ctypes.POINTER(ctypes.c_int)],
            [ctypes.byref(value)],
        )
        check_hresult(result, "get_CanGoBack")
        return bool(value.value)

    def can_go_forward(self):
        self._ensure_open()
        value = ctypes.c_int(0)
        result = self.core.invoke(
            _CORE_GET_CAN_GO_FORWARD,
            HRESULT,
            [ctypes.POINTER(ctypes.c_int)],
            [ctypes.byref(value)],
        )
        check_hresult(result, "get_CanGoForward")
        return bool(value.value)

    def go_back(self):
        self._ensure_open()
        check_hresult(
            self.core.invoke(_CORE_GO_BACK, HRESULT, [], []),
            "GoBack",
        )

    def go_forward(self):
        self._ensure_open()
        check_hresult(
            self.core.invoke(_CORE_GO_FORWARD, HRESULT, [], []),
            "GoForward",
        )

    def reload(self):
        self._ensure_open()
        check_hresult(
            self.core.invoke(_CORE_RELOAD, HRESULT, [], []),
            "Reload",
        )

    def call_dev_tools_protocol_method(self, method, params_json, handler):
        """Start a CDP command and return the completion handler.

        The caller must keep ``handler`` alive until WebView2 invokes it.  The
        synchronous request/callback lifecycle is handled by
        :class:`webstudio.browser.chromium.cdp.CDPClient`.
        """
        self._ensure_open()
        result = self.core.invoke(
            _CORE_CALL_DEVTOOLS_PROTOCOL_METHOD,
            HRESULT,
            [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_void_p],
            [str(method), str(params_json), handler.pointer],
        )
        check_hresult(result, "CallDevToolsProtocolMethod")
        return handler

    def get_dev_tools_protocol_event_receiver(self, event_name):
        self._ensure_open()
        value = ctypes.c_void_p()
        result = self.core.invoke(
            _CORE_GET_DEVTOOLS_PROTOCOL_EVENT_RECEIVER,
            HRESULT,
            [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_void_p)],
            [str(event_name), ctypes.byref(value)],
        )
        check_hresult(result, "GetDevToolsProtocolEventReceiver")
        if not value.value:
            raise WebView2ControllerError(
                "WebView2 returned a null DevTools event receiver.")
        return WebView2DevToolsProtocolEventReceiver(value.value)

    def open_dev_tools_window(self):
        """Open the native WebView2 DevTools window for this controller."""
        self._ensure_open()
        result = self.core.invoke(
            _CORE_OPEN_DEVTOOLS_WINDOW, HRESULT, [], [])
        check_hresult(result, "OpenDevToolsWindow")

    def close(self):
        """Close the controller once and release its COM references."""
        if self._closed:
            return
        self._closed = True
        self._remove_events()
        # ``Close`` belongs to the controller and must run before the core
        # reference is dropped.  A failed browser process may leave a stale
        # controller pointer, so do not touch it in that case.
        if self._ptr.pointer and not self._failed:
            try:
                self._ptr.invoke(_CONTROLLER_CLOSE, HRESULT, [], [])
            except Exception:
                pass
        if self._core is not None:
            try:
                self._core.release()
            except Exception:
                pass
            self._core = None
        if self._ptr.pointer and not self._failed:
            try:
                self._ptr.release()
            except Exception:
                pass
        self._environment = None


class WebView2ControllerRequest:
    """Keeps the asynchronous environment/controller callbacks alive."""

    def __init__(self, hwnd, profile_name, on_ready, on_error, loader=None,
                 on_title_changed=None, on_source_changed=None,
                 on_load_event=None, on_new_window=None,
                 on_process_failed=None, on_permission_requested=None):
        self.hwnd = int(hwnd)
        self.profile_name = str(profile_name or "Default")
        self._on_ready = on_ready
        self._on_error = on_error
        self._loader = loader
        self._on_title_changed = on_title_changed
        self._on_source_changed = on_source_changed
        self._on_load_event = on_load_event
        self._on_new_window = on_new_window
        self._on_process_failed = on_process_failed
        self._on_permission_requested = on_permission_requested
        self._callbacks = []
        self._environment = None
        self._controller = None
        self._cancelled = False
        self._environment_options = None

    def start(self):
        try:
            co_initialize()
            loader = self._loader or load_loader()
            options = environment_options(self.profile_name)
            self._environment_options = options
            callback = create_environment(
                options.user_data_folder,
                self._on_environment,
                self._fail,
                loader=loader,
            )
            self._callbacks.append(callback)
        except Exception as exc:
            self._fail(exc)
        return self

    def _on_environment(self, environment):
        if self._cancelled:
            environment.close()
            return
        self._environment = environment
        options = self._environment_options
        profile_name = None
        private_mode = False
        if options is not None:
            private_mode = bool(options.is_in_private_mode_enabled)
            if (private_mode
                    or options.profile_name != profiles.DEFAULT_PROFILE):
                profile_name = options.profile_name
        try:
            callback = environment.create_controller(
                self.hwnd,
                self._on_controller,
                self._fail,
                on_title_changed=self._on_title_changed,
                on_source_changed=self._on_source_changed,
                on_load_event=self._on_load_event,
                profile_name=profile_name,
                is_in_private_mode_enabled=private_mode,
                on_new_window=self._on_new_window,
                on_process_failed=self._on_process_failed,
                on_permission_requested=self._on_permission_requested,
            )
            self._callbacks.append(callback)
        except Exception as exc:
            self._fail(exc)

    def _on_controller(self, controller):
        if self._cancelled:
            controller.close()
            return
        self._controller = controller
        try:
            controller.set_visible(True)
            controller.install_events()
            self._on_ready(controller)
        except Exception as exc:
            self._fail(exc)

    def _fail(self, error):
        if self._cancelled:
            return
        if not isinstance(error, Exception):
            error = WebView2ControllerError(str(error))
        self._on_error(error)

    def cancel(self):
        self._cancelled = True
        if self._controller is not None:
            self._controller.close()
            self._controller = None
        if self._environment is not None:
            self._environment.close()
            self._environment = None


def create_environment(user_data_folder, on_ready, on_error, loader=None,
                       browser_executable_folder=None):
    """Start asynchronous environment creation and return the callback."""
    loader = loader or load_loader()
    if browser_executable_folder is None:
        browser_executable_folder = env_browser_executable_folder()
    callback = EnvironmentCompletedCallback(on_ready, on_error, loader)
    result = loader.create_environment_with_options(
        browser_executable_folder, user_data_folder, None, callback.pointer)
    check_hresult(result, "CreateCoreWebView2EnvironmentWithOptions")
    return callback


def create_controller_async(
        hwnd, profile_name=None, on_ready=None, on_error=None, loader=None,
        on_title_changed=None, on_source_changed=None, on_load_event=None,
        on_new_window=None, on_process_failed=None,
        on_permission_requested=None):
    """Start environment + controller creation for an HWND."""
    on_ready = on_ready or (lambda controller: None)
    on_error = on_error or (lambda error: None)
    request = WebView2ControllerRequest(
        hwnd, profile_name, on_ready, on_error, loader=loader,
        on_title_changed=on_title_changed,
        on_source_changed=on_source_changed,
        on_load_event=on_load_event,
        on_new_window=on_new_window,
        on_process_failed=on_process_failed,
        on_permission_requested=on_permission_requested,
    )
    return request.start()


__all__ = [
    "ControllerCompletedCallback", "EnvironmentCompletedCallback",
    "WebView2Controller", "WebView2ControllerError",
    "WebView2ControllerRequest", "WebView2DevToolsProtocolEventReceiver",
    "WebView2Environment", "create_controller_async", "create_environment",
]
