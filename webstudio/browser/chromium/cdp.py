# -*- coding: utf-8 -*-
"""Synchronous Chrome DevTools Protocol facade over WebView2.

WebView2 exposes CDP without a WebSocket: commands go through
``ICoreWebView2.CallDevToolsProtocolMethod`` and events through
``ICoreWebView2.GetDevToolsProtocolEventReceiver``.  This module turns those
asynchronous COM callbacks into blocking calls for the action runtime while
keeping all COM work on the GTK/Win32 main thread.

The client is deliberately independent of the browser driver.  The driver
layer uses :meth:`CDPClient.call` for commands and :meth:`CDPClient.subscribe`
for events, and can pass a cancellation event to stop a long-running command.
"""

import ctypes
import json
import threading
import time

from webstudio.browser.chromium.com import (
    ComCallback, ComError, ComEventHandler, ComPtr, HRESULT,
    IID_ICoreWebView2CallDevToolsProtocolMethodCompletedHandler,
    IID_ICoreWebView2DevToolsProtocolEventReceivedEventHandler,
    check_hresult, co_task_mem_free, read_string,
)


DEFAULT_TIMEOUT = 30.0
_POLL_INTERVAL = 0.02
_RETIRED_CALLBACKS = []


def _release_retired_callbacks():
    """Drop callbacks only after WebView2 has returned from ``Invoke``."""
    _RETIRED_CALLBACKS.clear()
    return False


def _retire_callback(callback):
    """Keep a completed callback alive until the native call unwinds.

    A timed-out request holds its handler in the pending set.  When the late
    completion finally arrives, ``finish`` clears that reference from inside
    ``Invoke``; without a short-lived strong reference the ctypes vtable could
    be collected before WebView2 calls ``Release`` on it.
    """
    if callback is None:
        return
    _RETIRED_CALLBACKS.append(callback)
    try:
        from gi.repository import GLib
    except Exception:
        # Keep a bounded history for non-GTK callers; the native call cannot
        # still be in flight once a later callback is scheduled.
        del _RETIRED_CALLBACKS[:-64]
        return
    GLib.idle_add(_release_retired_callbacks)
_GET_PARAMETER_OBJECT_AS_JSON = 3


class CDPError(RuntimeError):
    """Base class for CDP client failures."""


class CDPClosedError(CDPError):
    """The client was closed before the operation started."""


class CDPTimeoutError(CDPError):
    """A CDP command or subscription operation timed out."""


class CDPCancelledError(CDPError):
    """A CDP command was cancelled by the caller."""


class CDPProtocolError(CDPError):
    """WebView2 returned malformed or unexpected CDP JSON."""


class CDPCommandError(CDPError):
    """The browser returned a CDP protocol error for a command."""

    def __init__(self, method, error):
        self.method = str(method)
        if isinstance(error, dict):
            self.error = dict(error)
            self.code = error.get("code")
            self.message = str(error.get("message") or "CDP command failed")
            self.data = error.get("data")
        else:
            self.error = {"message": str(error)}
            self.code = None
            self.message = str(error) or "CDP command failed"
            self.data = None
        suffix = f" (code {self.code})" if self.code is not None else ""
        super().__init__(f"{self.method}: {self.message}{suffix}")


def _decode_json_object(text, label):
    text = text or ""
    if not text.strip():
        return {}
    try:
        value = json.loads(text)
    except (TypeError, ValueError) as exc:
        raise CDPProtocolError(f"{label} returned malformed JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise CDPProtocolError(f"{label} returned a non-object JSON value.")
    return value


def _encode_params(params):
    if params is None:
        return "{}"
    if isinstance(params, str):
        if not params.strip():
            return "{}"
        try:
            value = json.loads(params)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"CDP params are not valid JSON: {exc}") from exc
    else:
        value = params
    if not isinstance(value, dict):
        raise ValueError("CDP params must be a JSON object.")
    try:
        return json.dumps(
            value, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"CDP params cannot be encoded as JSON: {exc}") from exc


def _check_method(method):
    if not isinstance(method, str) or not method.strip():
        raise ValueError("CDP method must be a non-empty string.")
    return method


def _check_event_name(event_name):
    if not isinstance(event_name, str) or not event_name.strip():
        raise ValueError("CDP event name must be a non-empty string.")
    return event_name


def _is_main_thread():
    return threading.current_thread() is threading.main_thread()


def _schedule_on_main_loop(callback):
    """Queue ``callback`` on the GTK main loop, which owns WebView2 COM."""
    try:
        from gi.repository import GLib
    except Exception as exc:  # pragma: no cover - exercised on Windows
        raise CDPError(
            "The GTK main loop is required to call WebView2 CDP.") from exc
    GLib.idle_add(callback)


def _pump_main_loop(seconds):
    """Run pending GTK/Win32 messages for up to ``seconds``."""
    try:
        from gi.repository import GLib
    except Exception as exc:  # pragma: no cover - exercised on Windows
        raise CDPError(
            "The GTK main loop is required to call WebView2 CDP.") from exc
    context = GLib.MainContext.default()
    deadline = time.monotonic() + max(0.0, float(seconds))
    while True:
        while context.pending():
            context.iteration(False)
            if time.monotonic() >= deadline:
                return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(0.002, remaining))


class _CallCompletedHandler(ComCallback):
    IID = IID_ICoreWebView2CallDevToolsProtocolMethodCompletedHandler

    def __init__(self, request):
        self._request = request
        super().__init__()

    def handle(self, result, pointer):
        # ``resultObjectAsJson`` is an [in] LPCWSTR parameter owned by
        # WebView2 for the duration of this call.  Freeing it here corrupts
        # the caller's heap (the browser then frees it after Invoke returns).
        try:
            text = read_string(pointer)
            if result < 0:
                self._request.fail(ComError(
                    result, "CallDevToolsProtocolMethod"))
            else:
                self._request.complete(text)
        finally:
            self._request.finish()


class _EventReceivedHandler(ComEventHandler):
    IID = IID_ICoreWebView2DevToolsProtocolEventReceivedEventHandler

    def __init__(self, subscription):
        self._subscription = subscription
        super().__init__()

    def handle(self, _sender, args):
        if not args:
            self._subscription.record_error(
                CDPProtocolError("CDP event had null event arguments."))
            return
        try:
            value = ctypes.c_wchar_p()
            result = ComPtr(args).invoke(
                _GET_PARAMETER_OBJECT_AS_JSON,
                HRESULT,
                [ctypes.POINTER(ctypes.c_wchar_p)],
                [ctypes.byref(value)],
            )
            check_hresult(result, "get_ParameterObjectAsJson")
            text = value.value or ""
            co_task_mem_free(value)
            self._subscription.dispatch(text)
        except Exception as exc:
            self._subscription.record_error(exc)


class _CDPRequest:
    """One in-flight command and the callback that keeps it alive."""

    def __init__(self, method, on_finished=None):
        self.method = method
        self.done = threading.Event()
        self._lock = threading.Lock()
        self._result = None
        self._error = None
        self._abandoned = False
        self._finished = False
        self._on_finished = on_finished
        self.handler = None

    def complete(self, text):
        with self._lock:
            if self._abandoned or self.done.is_set():
                return
            try:
                payload = _decode_json_object(
                    text, f"CDP command {self.method}")
                error = payload.get("error")
                if error:
                    raise CDPCommandError(self.method, error)
            except Exception as exc:
                self._error = exc
            else:
                self._result = payload
            self.done.set()

    def fail(self, error):
        with self._lock:
            if self._abandoned or self.done.is_set():
                return
            self._error = error
            self.done.set()

    def abandon(self):
        with self._lock:
            self._abandoned = True

    def finish(self):
        """Release the callback and remove the request from the pending set."""
        with self._lock:
            if self._finished:
                return
            self._finished = True
            handler = self.handler
            self.handler = None
            callback = self._on_finished
            self._on_finished = None
        # WebView2 may still call Release on the handler after Invoke returns.
        # Keep a strong reference until the current main-loop iteration ends.
        _retire_callback(handler)
        if callback is not None:
            callback(self)

    def wait(self, timeout, cancel_event=None, pump=None):
        deadline = time.monotonic() + max(0.0, float(timeout))
        while not self.done.is_set():
            if cancel_event is not None and cancel_event.is_set():
                self.abandon()
                raise CDPCancelledError(
                    f"CDP command {self.method} was cancelled.")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self.abandon()
                raise CDPTimeoutError(
                    f"CDP command {self.method} timed out.")
            if pump is not None:
                pump(min(_POLL_INTERVAL, remaining))
            else:
                self.done.wait(min(_POLL_INTERVAL, remaining))
        with self._lock:
            if self._error is not None:
                raise self._error
            return self._result


class CDPEventSubscription:
    """A callback registered for one WebView2 CDP event name."""

    def __init__(self, client, event_name, callback):
        self.client = client
        self.event_name = event_name
        self.callback = callback
        self._receiver = None
        self._handler = None
        self._token = None
        self._closed = False
        self._lock = threading.Lock()

    def _install(self):
        with self._lock:
            if self._closed:
                return self
        receiver = self.client._controller.get_dev_tools_protocol_event_receiver(
            self.event_name)
        handler = _EventReceivedHandler(self)
        try:
            token = receiver.add_handler(handler)
        except Exception:
            receiver.close()
            raise
        with self._lock:
            if self._closed:
                try:
                    receiver.remove_handler(token)
                finally:
                    receiver.close()
                return self
            self._receiver = receiver
            self._handler = handler
            self._token = token
        if not self.client._register_subscription(self):
            self._remove()
        return self

    def _remove(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            receiver = self._receiver
            token = self._token
            self._receiver = None
            self._handler = None
            self._token = None
        try:
            if receiver is not None:
                try:
                    if token is not None:
                        receiver.remove_handler(token)
                finally:
                    receiver.close()
        finally:
            self.client._unregister_subscription(self)

    def close(self):
        """Remove the event handler and release the receiver."""
        if self._closed:
            return
        self.client._run_on_main(
            self._remove, label=f"unsubscribe {self.event_name}")

    def dispatch(self, text):
        payload = _decode_json_object(
            text, f"CDP event {self.event_name}")
        try:
            self.callback(payload)
        except Exception as exc:
            self.record_error(exc)

    def record_error(self, error):
        self.client._record_event_error(self.event_name, error)


class CDPClient:
    """Blocking CDP commands and event subscriptions for one WebView2 core.

    ``scheduler`` and ``pump`` are injectable for tests.  In production they
    default to ``GLib.idle_add`` and a short GTK main-context iteration loop.
    """

    def __init__(self, controller, timeout=DEFAULT_TIMEOUT, scheduler=None,
                 pump=None, main_thread=None):
        if controller is None:
            raise ValueError("CDPClient needs a WebView2 controller.")
        self._controller = controller
        self.timeout = float(timeout)
        self._scheduler = scheduler or _schedule_on_main_loop
        self._pump = pump or _pump_main_loop
        self._is_main_thread = main_thread or _is_main_thread
        self._lock = threading.RLock()
        self._pending = set()
        self._subscriptions = []
        self._event_errors = []
        self._closed = False

    @property
    def closed(self):
        return self._closed

    @property
    def event_errors(self):
        """Errors raised by event callbacks, in arrival order."""
        with self._lock:
            return list(self._event_errors)

    def _ensure_open(self):
        if self._closed:
            raise CDPClosedError("The CDP client is closed.")

    def _timeout(self, timeout):
        if timeout is None:
            return self.timeout
        return max(0.0, float(timeout))

    def call(self, method, params=None, timeout=None, cancel_event=None):
        """Call a CDP method and return its decoded result object.

        The call is queued on the main loop.  A caller already on the main
        thread pumps that loop while waiting; a worker thread waits for the
        main loop to deliver the completion callback.
        """
        self._ensure_open()
        method = _check_method(method)
        params_json = _encode_params(params)
        request = _CDPRequest(method, on_finished=self._request_finished)
        handler = _CallCompletedHandler(request)
        request.handler = handler
        timeout = self._timeout(timeout)

        def start():
            with self._lock:
                if self._closed:
                    request.fail(CDPClosedError("The CDP client is closed."))
                    return
                self._pending.add(request)
            try:
                self._controller.call_dev_tools_protocol_method(
                    method, params_json, handler)
            except BaseException as exc:
                with self._lock:
                    self._pending.discard(request)
                request.fail(exc)

        try:
            self._scheduler(start)
        except BaseException:
            request.fail(CDPError("Could not schedule the CDP command."))
            raise
        try:
            return request.wait(
                timeout,
                cancel_event=cancel_event,
                pump=self._pump if self._is_main_thread() else None,
            )
        finally:
            # Timeouts and cancellations leave the request in ``_pending``
            # until WebView2 invokes the completion callback.  That keeps the
            # Python callback object alive for the native COM call.
            if request.done.is_set():
                self._request_finished(request)

    def _request_finished(self, request):
        with self._lock:
            self._pending.discard(request)

    def subscribe(self, event_name, callback, timeout=None):
        """Register ``callback(payload)`` for a CDP event."""
        self._ensure_open()
        event_name = _check_event_name(event_name)
        if not callable(callback):
            raise TypeError("CDP event callback must be callable.")
        subscription = CDPEventSubscription(self, event_name, callback)
        self._run_on_main(
            subscription._install,
            timeout=timeout,
            label=f"subscribe {event_name}",
        )
        return subscription

    def unsubscribe(self, subscription):
        """Close an event subscription returned by :meth:`subscribe`."""
        if subscription is None:
            return
        subscription.close()

    def _run_on_main(self, fn, timeout=None, label="CDP operation"):
        if self._is_main_thread():
            return fn()
        box = {}
        done = threading.Event()

        def run():
            try:
                box["value"] = fn()
            except BaseException as exc:
                box["error"] = exc
            finally:
                done.set()
            return False

        try:
            self._scheduler(run)
        except BaseException as exc:
            raise CDPError(
                f"Could not schedule {label} on the main loop.") from exc
        deadline = time.monotonic() + self._timeout(timeout)
        while not done.wait(_POLL_INTERVAL):
            if time.monotonic() >= deadline:
                raise CDPTimeoutError(f"{label} timed out.")
        if "error" in box:
            raise box["error"]
        return box.get("value")

    def _register_subscription(self, subscription):
        with self._lock:
            if self._closed:
                return False
            self._subscriptions.append(subscription)
            return True

    def _unregister_subscription(self, subscription):
        with self._lock:
            try:
                self._subscriptions.remove(subscription)
            except ValueError:
                pass

    def _record_event_error(self, event_name, error):
        with self._lock:
            self._event_errors.append((event_name, error))

    def close(self):
        """Unsubscribe every event handler.  Does not close the controller."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            subscriptions = list(self._subscriptions)
        for subscription in subscriptions:
            try:
                subscription.close()
            except Exception:
                pass
        with self._lock:
            self._subscriptions = []


__all__ = [
    "CDPClient", "CDPCancelledError", "CDPClosedError", "CDPCommandError",
    "CDPError", "CDPEventSubscription", "CDPProtocolError", "CDPTimeoutError",
    "DEFAULT_TIMEOUT",
]
