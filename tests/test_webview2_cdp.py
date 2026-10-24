# -*- coding: utf-8 -*-
"""Synchronous CDP commands and events over the WebView2 binding."""

import ctypes
import json
import queue
import threading
import time
import unittest
from unittest import mock

from webstudio.browser.chromium import cdp, com


class FakeReceiver:
    def __init__(self, event_name):
        self.event_name = event_name
        self.handlers = []
        self.removed = []
        self.closed = False

    def add_handler(self, handler):
        self.handlers.append(handler)
        return com.EventRegistrationToken(len(self.handlers))

    def remove_handler(self, token):
        self.removed.append(token)

    def close(self):
        self.closed = True


class FakeController:
    def __init__(self, response=None):
        self.response = response
        self.calls = []
        self.receivers = []
        self.handlers = []

    def call_dev_tools_protocol_method(self, method, params_json, handler):
        self.calls.append((method, params_json, handler))
        self.handlers.append(handler)
        if self.response is not None:
            self.complete(self.response)

    def get_dev_tools_protocol_event_receiver(self, event_name):
        receiver = FakeReceiver(event_name)
        self.receivers.append(receiver)
        return receiver

    def complete(self, text, index=-1):
        handler = self.handlers[index]
        pointer = ctypes.cast(
            ctypes.c_wchar_p(text), ctypes.c_void_p)
        handler.handle(com.S_OK, pointer)


class FakeArgsPointer:
    def __init__(self, payload):
        self.payload = payload

    def invoke(self, _index, _restype, _argtypes, args):
        args[0]._obj.value = self.payload
        return com.S_OK


class CDPClientTest(unittest.TestCase):
    def setUp(self):
        self.controller = FakeController()
        free = mock.patch.object(cdp, "co_task_mem_free")
        self.addCleanup(free.stop)
        self.free = free.start()
        take = mock.patch.object(
            cdp, "read_string",
            side_effect=lambda pointer: (
                ctypes.cast(pointer, ctypes.c_wchar_p).value or ""
                if pointer else ""))
        self.addCleanup(take.stop)
        take.start()

    def client(self, **kwargs):
        kwargs.setdefault("scheduler", lambda callback: callback())
        kwargs.setdefault("pump", lambda seconds: time.sleep(seconds))
        kwargs.setdefault("main_thread", lambda: True)
        return cdp.CDPClient(self.controller, **kwargs)

    def test_call_sends_compact_json_and_returns_the_result(self):
        client = self.client()
        self.controller.response = '{"frameId":"frame-1"}'
        result = client.call(
            "Page.navigate", {"url": "https://example.test/", "n": 1})
        self.assertEqual(result, {"frameId": "frame-1"})
        method, params_json, _handler = self.controller.calls[0]
        self.assertEqual(method, "Page.navigate")
        self.assertEqual(
            json.loads(params_json),
            {"url": "https://example.test/", "n": 1})
        self.assertNotIn(" ", params_json)

    def test_call_does_not_free_webview_owned_result_string(self):
        client = self.client()
        self.controller.response = '{"ok":true}'
        self.assertEqual(client.call("Runtime.evaluate"), {"ok": True})
        # The completed handler receives an [in] LPCWSTR; WebView2 keeps
        # ownership and frees it after Invoke returns.
        self.free.assert_not_called()

    def test_call_accepts_a_json_string_and_defaults_to_an_empty_object(self):
        client = self.client()
        self.controller.response = "{}"
        client.call("Page.reload", '{"ignoreCache":true}')
        self.assertEqual(
            json.loads(self.controller.calls[0][1]),
            {"ignoreCache": True})

        client.call("Page.reload")
        self.assertEqual(self.controller.calls[1][1], "{}")

    def test_call_rejects_non_object_params(self):
        client = self.client()
        with self.assertRaises(ValueError):
            client.call("Page.navigate", ["not", "an", "object"])
        with self.assertRaises(ValueError):
            client.call("Page.navigate", "{bad json")

    def test_command_error_is_typed(self):
        client = self.client()
        self.controller.response = (
            '{"error":{"code":-32601,"message":"Method not found"}}')
        with self.assertRaises(cdp.CDPCommandError) as caught:
            client.call("Unknown.method")
        self.assertEqual(caught.exception.method, "Unknown.method")
        self.assertEqual(caught.exception.code, -32601)
        self.assertIn("Method not found", str(caught.exception))

    def test_malformed_result_is_a_protocol_error(self):
        client = self.client()
        self.controller.response = "{not json"
        with self.assertRaises(cdp.CDPProtocolError):
            client.call("Page.navigate")

    def test_com_failure_is_propagated(self):
        handler = cdp._CallCompletedHandler(cdp._CDPRequest("Page.navigate"))
        handler.handle(com.E_FAIL, None)
        self.assertIsInstance(handler._request._error, com.ComError)

    def test_call_timeout_and_cancellation(self):
        client = self.client(timeout=0.01)
        with self.assertRaises(cdp.CDPTimeoutError):
            client.call("Page.navigate")
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(cdp.CDPCancelledError):
            client.call("Page.navigate", cancel_event=cancel)

    def test_late_completion_after_timeout_releases_the_request(self):
        client = self.client(timeout=0.01)
        with self.assertRaises(cdp.CDPTimeoutError):
            client.call("Page.navigate")
        request = next(iter(client._pending))
        self.assertIsNotNone(request.handler)
        self.controller.complete("{}")
        self.assertIsNone(request.handler)
        self.assertNotIn(request, client._pending)

    def test_closed_client_rejects_calls(self):
        client = self.client()
        client.close()
        with self.assertRaises(cdp.CDPClosedError):
            client.call("Page.navigate")

    def test_worker_thread_waits_for_the_main_loop_callback(self):
        scheduled = queue.Queue()
        client = cdp.CDPClient(
            self.controller,
            scheduler=scheduled.put,
            pump=lambda seconds: time.sleep(seconds),
            main_thread=lambda: False,
        )
        result = {}

        def worker():
            result["value"] = client.call("Runtime.evaluate")

        thread = threading.Thread(target=worker)
        thread.start()
        start = scheduled.get(timeout=1)
        start()
        self.controller.complete('{"result":{"value":42}}')
        thread.join(timeout=1)
        self.assertFalse(thread.is_alive())
        self.assertEqual(result["value"], {"result": {"value": 42}})

    def test_subscription_dispatches_payload_and_unsubscribes(self):
        client = self.client()
        seen = []
        subscription = client.subscribe("Page.loadEventFired", seen.append)
        receiver = self.controller.receivers[0]
        self.assertEqual(receiver.event_name, "Page.loadEventFired")
        self.assertEqual(len(receiver.handlers), 1)

        with mock.patch.object(
                cdp, "ComPtr",
                return_value=FakeArgsPointer('{"timestamp":12.5}')):
            receiver.handlers[0].handle(None, 0x1234)
        self.assertEqual(seen, [{"timestamp": 12.5}])

        subscription.close()
        self.assertEqual(len(receiver.removed), 1)
        self.assertTrue(receiver.closed)
        self.assertEqual(client._subscriptions, [])

    def test_event_callback_errors_are_recorded(self):
        client = self.client()

        def broken(_payload):
            raise RuntimeError("callback failed")

        subscription = client.subscribe("Page.loadEventFired", broken)
        receiver = self.controller.receivers[0]
        with mock.patch.object(
                cdp, "ComPtr",
                return_value=FakeArgsPointer("{}")):
            receiver.handlers[0].handle(None, 0x1234)
        self.assertEqual(len(client.event_errors), 1)
        self.assertIsInstance(client.event_errors[0][1], RuntimeError)
        subscription.close()

    def test_malformed_event_payload_is_recorded(self):
        client = self.client()
        subscription = client.subscribe("Page.loadEventFired", lambda _p: None)
        receiver = self.controller.receivers[0]
        with mock.patch.object(
                cdp, "ComPtr",
                return_value=FakeArgsPointer("{bad")):
            receiver.handlers[0].handle(None, 0x1234)
        self.assertIsInstance(
            client.event_errors[0][1], cdp.CDPProtocolError)
        subscription.close()

    def test_client_close_removes_subscriptions(self):
        client = self.client()
        client.subscribe("Page.loadEventFired", lambda _p: None)
        receiver = self.controller.receivers[0]
        client.close()
        self.assertTrue(receiver.closed)
        self.assertEqual(len(receiver.removed), 1)
        self.assertEqual(client._subscriptions, [])


if __name__ == "__main__":
    unittest.main()
