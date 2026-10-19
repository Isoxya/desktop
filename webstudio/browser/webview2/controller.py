# -*- coding: utf-8 -*-
"""In-house WebView2 environment and controller binding.

The environment is created asynchronously by ``WebView2Loader.dll``.  The
controller is then created for a Win32 ``HWND`` and exposes the small slice of
``ICoreWebView2`` the GTK host and UI need: bounds, visibility, focus,
navigation, history, source, title, and the raw CDP call/event-receiver entry
points.  The synchronous CDP facade lives in :mod:`webstudio.browser.webview2.cdp`.
"""

import ctypes

from webstudio.browser.webview2.com import (
    ComCallback, ComError, ComEventHandler, ComPtr, EventRegistrationToken,
    HRESULT, IID_ICoreWebView2ContentLoadingEventHandler,
    IID_ICoreWebView2CreateCoreWebView2ControllerCompletedHandler,
    IID_ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler,
    IID_ICoreWebView2DocumentTitleChangedEventHandler,
    IID_ICoreWebView2NavigationCompletedEventHandler,
    IID_ICoreWebView2SourceChangedEventHandler, RECT,
    check_hresult, co_initialize, co_task_mem_free,
)
from webstudio.browser.webview2.environment import environment_options
from webstudio.browser.webview2.events import LoadEvent
from webstudio.browser.webview2.loader import load_loader


_ENV_CREATE_CONTROLLER = 3
_ENV_GET_BROWSER_VERSION = 5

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
_CORE_REMOVE_CONTENT_LOADING = 10
_CORE_ADD_SOURCE_CHANGED = 11
_CORE_REMOVE_SOURCE_CHANGED = 12
_CORE_ADD_NAVIGATION_COMPLETED = 15
_CORE_REMOVE_NAVIGATION_COMPLETED = 16
_CORE_RELOAD = 31
_CORE_CALL_DEVTOOLS_PROTOCOL_METHOD = 36
_CORE_GET_CAN_GO_BACK = 38
_CORE_GET_CAN_GO_FORWARD = 39
_CORE_GO_BACK = 40
_CORE_GO_FORWARD = 41
_CORE_GET_DEVTOOLS_PROTOCOL_EVENT_RECEIVER = 42
_CORE_ADD_DOCUMENT_TITLE_CHANGED = 46
_CORE_REMOVE_DOCUMENT_TITLE_CHANGED = 47
_CORE_GET_DOCUMENT_TITLE = 48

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
        self._on_ready(WebView2Environment(pointer, loader=self._loader))


class ControllerCompletedCallback(ComCallback):
    IID = IID_ICoreWebView2CreateCoreWebView2ControllerCompletedHandler

    def __init__(self, on_ready, on_error, environment,
                 on_title_changed=None, on_source_changed=None,
                 on_load_event=None):
        self._on_ready = on_ready
        self._on_error = on_error
        self._environment = environment
        self._on_title_changed = on_title_changed
        self._on_source_changed = on_source_changed
        self._on_load_event = on_load_event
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
        self._on_ready(WebView2Controller(
            pointer,
            environment=self._environment,
            on_title_changed=self._on_title_changed,
            on_source_changed=self._on_source_changed,
            on_load_event=self._on_load_event,
        ))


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

    def handle(self, _sender, _args):
        self._controller._emit_source(self._controller.get_source())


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
                          on_load_event=None):
        callback = ControllerCompletedCallback(
            on_ready, on_error, self,
            on_title_changed=on_title_changed,
            on_source_changed=on_source_changed,
            on_load_event=on_load_event,
        )
        self._callbacks.append(callback)
        result = self._ptr.invoke(
            _ENV_CREATE_CONTROLLER,
            HRESULT,
            [ctypes.c_void_p, ctypes.c_void_p],
            [ctypes.c_void_p(hwnd), callback.pointer],
        )
        check_hresult(result, "CreateCoreWebView2Controller")
        return callback

    def close(self):
        self._ptr.release()


class WebView2Controller:
    """A ``ICoreWebView2Controller`` plus the base ``ICoreWebView2``."""

    def __init__(self, pointer, environment=None, on_title_changed=None,
                 on_source_changed=None, on_load_event=None):
        self._ptr = ComPtr(pointer)
        self._environment = environment
        self._core = None
        self._on_title_changed = on_title_changed
        self._on_source_changed = on_source_changed
        self._on_load_event = on_load_event
        self._events = []
        self._events_installed = False
        self.event_error = None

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

    @property
    def core(self):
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
        result = self._ptr.invoke(
            _CONTROLLER_PUT_IS_VISIBLE,
            HRESULT,
            [ctypes.c_int],
            [1 if visible else 0],
        )
        check_hresult(result, "put_IsVisible")

    def is_visible(self):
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
        result = self._ptr.invoke(
            _CONTROLLER_MOVE_FOCUS,
            HRESULT,
            [ctypes.c_int],
            [_MOVE_FOCUS_PROGRAMMATIC],
        )
        check_hresult(result, "MoveFocus")

    def navigate(self, uri):
        result = self.core.invoke(
            _CORE_NAVIGATE,
            HRESULT,
            [ctypes.c_wchar_p],
            [str(uri or "")],
        )
        check_hresult(result, "Navigate")
        self._emit_load(LoadEvent.STARTED)

    def get_source(self):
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
        check_hresult(
            self.core.invoke(_CORE_GO_BACK, HRESULT, [], []),
            "GoBack",
        )

    def go_forward(self):
        check_hresult(
            self.core.invoke(_CORE_GO_FORWARD, HRESULT, [], []),
            "GoForward",
        )

    def reload(self):
        check_hresult(
            self.core.invoke(_CORE_RELOAD, HRESULT, [], []),
            "Reload",
        )

    def call_dev_tools_protocol_method(self, method, params_json, handler):
        """Start a CDP command and return the completion handler.

        The caller must keep ``handler`` alive until WebView2 invokes it.  The
        synchronous request/callback lifecycle is handled by
        :class:`webstudio.browser.webview2.cdp.CDPClient`.
        """
        result = self.core.invoke(
            _CORE_CALL_DEVTOOLS_PROTOCOL_METHOD,
            HRESULT,
            [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_void_p],
            [str(method), str(params_json), handler.pointer],
        )
        check_hresult(result, "CallDevToolsProtocolMethod")
        return handler

    def get_dev_tools_protocol_event_receiver(self, event_name):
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

    def close(self):
        self._remove_events()
        if self._core is not None:
            self._core.release()
            self._core = None
        if self._ptr.pointer:
            try:
                self._ptr.invoke(_CONTROLLER_CLOSE, HRESULT, [], [])
            finally:
                self._ptr.release()
        self._environment = None


class WebView2ControllerRequest:
    """Keeps the asynchronous environment/controller callbacks alive."""

    def __init__(self, hwnd, profile_name, on_ready, on_error, loader=None,
                 on_title_changed=None, on_source_changed=None,
                 on_load_event=None):
        self.hwnd = int(hwnd)
        self.profile_name = str(profile_name or "Default")
        self._on_ready = on_ready
        self._on_error = on_error
        self._loader = loader
        self._on_title_changed = on_title_changed
        self._on_source_changed = on_source_changed
        self._on_load_event = on_load_event
        self._callbacks = []
        self._environment = None
        self._controller = None
        self._cancelled = False

    def start(self):
        try:
            co_initialize()
            loader = self._loader or load_loader()
            options = environment_options(self.profile_name)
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
        try:
            callback = environment.create_controller(
                self.hwnd,
                self._on_controller,
                self._fail,
                on_title_changed=self._on_title_changed,
                on_source_changed=self._on_source_changed,
                on_load_event=self._on_load_event,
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


def create_environment(user_data_folder, on_ready, on_error, loader=None):
    """Start asynchronous environment creation and return the callback."""
    loader = loader or load_loader()
    callback = EnvironmentCompletedCallback(on_ready, on_error, loader)
    result = loader.create_environment_with_options(
        None, user_data_folder, None, callback.pointer)
    check_hresult(result, "CreateCoreWebView2EnvironmentWithOptions")
    return callback


def create_controller_async(
        hwnd, profile_name=None, on_ready=None, on_error=None, loader=None,
        on_title_changed=None, on_source_changed=None, on_load_event=None):
    """Start environment + controller creation for an HWND."""
    on_ready = on_ready or (lambda controller: None)
    on_error = on_error or (lambda error: None)
    request = WebView2ControllerRequest(
        hwnd, profile_name, on_ready, on_error, loader=loader,
        on_title_changed=on_title_changed,
        on_source_changed=on_source_changed,
        on_load_event=on_load_event,
    )
    return request.start()


__all__ = [
    "ControllerCompletedCallback", "EnvironmentCompletedCallback",
    "WebView2Controller", "WebView2ControllerError",
    "WebView2ControllerRequest", "WebView2DevToolsProtocolEventReceiver",
    "WebView2Environment", "create_controller_async", "create_environment",
]
