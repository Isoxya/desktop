# -*- coding: utf-8 -*-
"""Synchronous CDP facade over CEF's DevTools message observer.

CEF does not require a remote-debugging WebSocket for an embedded browser.
``SendDevToolsMessage``/``OnDevToolsMessage`` give each tab its own protocol
connection, which avoids target discovery and keeps profile tabs independent.
"""

import json
import threading
import time

from webstudio.browser.chromium.cdp import (
    CDPCancelledError, CDPClosedError, CDPCommandError, CDPError,
    CDPProtocolError, CDPTimeoutError,
)


DEFAULT_TIMEOUT = 30.0
_POLL_INTERVAL = 0.002


def _is_main_thread():
    return threading.current_thread() is threading.main_thread()


def _encode_params(params):
    if params is None:
        return {}
    if isinstance(params, str):
        if not params.strip():
            return {}
        try:
            value = json.loads(params)
        except (TypeError, ValueError) as exc:
            raise ValueError("CDP params are not valid JSON: %s" % (exc,)) from exc
    else:
        value = params
    if not isinstance(value, dict):
        raise ValueError("CDP params must be a JSON object.")
    return value


def _decode_message(data, label="CEF DevTools"):
    if isinstance(data, bytes):
        text = data.decode("utf-8", "replace")
    else:
        text = str(data or "")
    if not text.strip():
        return {}
    try:
        value = json.loads(text)
    except (TypeError, ValueError) as exc:
        raise CDPProtocolError(
            "%s returned malformed JSON: %s" % (label, exc)) from exc
    if not isinstance(value, dict):
        raise CDPProtocolError("%s returned a non-object JSON value." % label)
    return value


class CDPEventSubscription:
    """One callback registered for a CDP event name."""

    def __init__(self, client, event_name, callback):
        self.client = client
        self.event_name = str(event_name)
        self.callback = callback
        self._closed = False

    def close(self):
        if self._closed:
            return
        self._closed = True
        self.client._unregister(self)

    @property
    def closed(self):
        return self._closed

    def dispatch(self, payload):
        if self._closed:
            return
        try:
            self.callback(payload)
        except Exception as exc:
            self.client._record_event_error(self.event_name, exc)


class CDPClient:
    """Blocking CDP commands and subscriptions for one cef2gtk host."""

    def __init__(self, host, timeout=DEFAULT_TIMEOUT, pump=None):
        if host is None:
            raise ValueError("CDPClient needs a cef2gtk host.")
        self._host = host
        self.timeout = float(timeout)
        self._pump = pump or self._pump_once
        self._lock = threading.RLock()
        self._pending = {}
        self._subscriptions = []
        self._event_errors = []
        self._next_id = 1
        self._closed = False

    @property
    def closed(self):
        return self._closed

    @property
    def event_errors(self):
        with self._lock:
            return list(self._event_errors)

    def _ensure_open(self):
        if self._closed:
            raise CDPClosedError("The CDP client is closed.")

    def _timeout(self, timeout):
        if timeout is None:
            return self.timeout
        return max(0.0, float(timeout))

    def _pump_once(self):
        native = getattr(self._host, "_native", None)
        if native is not None:
            native.pump()

    def _on_message(self, data):
        """Called by the GTK host for every CEF DevTools message."""
        try:
            message = _decode_message(data)
        except CDPProtocolError as exc:
            with self._lock:
                self._event_errors.append(("protocol", exc))
            return
        if not message:
            return

        request_id = message.get("id")
        if isinstance(request_id, int):
            with self._lock:
                request = self._pending.pop(request_id, None)
            if request is not None:
                error = message.get("error")
                if error:
                    request["error"] = error
                else:
                    result = message.get("result")
                    request["result"] = result if isinstance(result, dict) else {}
                request["event"].set()
                return

        event_name = message.get("method") or message.get("function")
        if not event_name:
            return
        payload = message.get("params")
        if not isinstance(payload, dict):
            payload = {}
        with self._lock:
            subscriptions = [
                item for item in self._subscriptions
                if item.event_name == event_name and not item._closed
            ]
        for subscription in subscriptions:
            subscription.dispatch(payload)

    def _record_event_error(self, event_name, error):
        with self._lock:
            self._event_errors.append((event_name, error))

    def _register(self, subscription):
        with self._lock:
            if self._closed:
                return False
            self._subscriptions.append(subscription)
            return True

    def _unregister(self, subscription):
        with self._lock:
            try:
                self._subscriptions.remove(subscription)
            except ValueError:
                pass

    def call(self, method, params=None, timeout=None, cancel_event=None):
        """Call a CDP method and return its decoded result dictionary."""
        self._ensure_open()
        if not isinstance(method, str) or not method.strip():
            raise ValueError("CDP method must be a non-empty string.")
        params = _encode_params(params)
        timeout = self._timeout(timeout)
        if not _is_main_thread():
            return self._run_on_main(
                lambda: self._call_on_main(
                    method, params, timeout, cancel_event),
                timeout=timeout + 1.0,
                label="CDP command %s" % method,
            )
        return self._call_on_main(method, params, timeout, cancel_event)

    def _call_on_main(self, method, params, timeout, cancel_event):
        self._ensure_open()
        with self._lock:
            request_id = self._next_id
            self._next_id += 1
            request = {
                "event": threading.Event(),
                "result": None,
                "error": None,
            }
            self._pending[request_id] = request
        # CEF's DevTools observer accepts the normal Chrome DevTools shape
        # (id/method/params).  It rejects CEF's older "function" spelling.
        message = json.dumps(
            {"id": request_id, "method": method, "params": params},
            ensure_ascii=False, separators=(",", ":"),
        ).encode("utf-8")
        try:
            ok = self._host._send_devtools(message)
        except BaseException:
            with self._lock:
                self._pending.pop(request_id, None)
            raise
        if not ok:
            with self._lock:
                self._pending.pop(request_id, None)
            raise CDPError("CEF rejected the DevTools message for %s." % method)

        deadline = time.monotonic() + timeout
        try:
            while not request["event"].is_set():
                if cancel_event is not None and cancel_event.is_set():
                    raise CDPCancelledError(
                        "CDP command %s was cancelled." % method)
                if time.monotonic() >= deadline:
                    raise CDPTimeoutError(
                        "CDP command %s timed out." % method)
                self._pump()
                request["event"].wait(_POLL_INTERVAL)
        finally:
            with self._lock:
                self._pending.pop(request_id, None)

        error = request.get("error")
        if error:
            raise CDPCommandError(method, error)
        result = request.get("result")
        return result if isinstance(result, dict) else {}

    def subscribe(self, event_name, callback, timeout=None):
        """Register ``callback(payload)`` for a CDP event."""
        self._ensure_open()
        if not isinstance(event_name, str) or not event_name.strip():
            raise ValueError("CDP event name must be a non-empty string.")
        if not callable(callback):
            raise TypeError("CDP event callback must be callable.")
        subscription = CDPEventSubscription(self, event_name, callback)
        if not _is_main_thread():
            def install():
                if self._register(subscription):
                    return subscription
                raise CDPClosedError("The CDP client is closed.")
            return self._run_on_main(
                install, timeout=timeout,
                label="subscribe %s" % event_name)
        if not self._register(subscription):
            raise CDPClosedError("The CDP client is closed.")
        return subscription

    def unsubscribe(self, subscription):
        if subscription is not None:
            subscription.close()

    def _run_on_main(self, fn, timeout=None, label="CDP operation"):
        try:
            from gi.repository import GLib
        except Exception as exc:
            raise CDPError(
                "The GTK main loop is required to call CEF CDP.") from exc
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

        GLib.idle_add(run)
        deadline = time.monotonic() + self._timeout(timeout)
        while not done.wait(0.01):
            if time.monotonic() >= deadline:
                raise CDPTimeoutError("%s timed out." % label)
        if "error" in box:
            raise box["error"]
        return box.get("value")

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            subscriptions = list(self._subscriptions)
            self._subscriptions = []
            self._pending.clear()
        for subscription in subscriptions:
            subscription._closed = True


_dispatch_lock = threading.Lock()


def dispatch_client_message(client, data):
    """Small helper used by the host callback."""
    with _dispatch_lock:
        client._on_message(data)


__all__ = [
    "CDPClient", "CDPEventSubscription", "CDPCancelledError",
    "CDPClosedError", "CDPCommandError", "CDPError", "CDPProtocolError",
    "CDPTimeoutError", "DEFAULT_TIMEOUT", "dispatch_client_message",
]
