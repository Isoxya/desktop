# -*- coding: utf-8 -*-
"""API_Call reports HTTP and connection failures as structured errors."""

import email.message
import io
import queue
import unittest
import urllib.error
from unittest import mock

from webstudio.actions.registry import new_action
from webstudio.actions.runtime.execution.errors import ActionError
from webstudio.actions.runtime.interpreter import execute_actions


class FakeWindow:
    def __init__(self):
        self.webdriver_config = {}
        self.ui_queue = queue.Queue()
        self.active_driver = None
        self.active_process = None
        self.stop_requested = False

    def check_pause_and_stop(self):
        return self.stop_requested

    def log_message(self, message):
        pass


class FakeResponse:
    def __init__(self, body=b'{"ok": true}'):
        self._body = body
        self.headers = email.message.EmailMessage()
        self.headers["Content-Type"] = "application/json; charset=utf-8"

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def request_headers(call):
    request = call.call_args.args[0]
    return {key.lower(): value for key, value in request.headers.items()}


def api_action(**settings):
    action = new_action("API_Call")
    action.update({
        "url": "https://example.test/data",
        "method": "GET",
        "save_to": "response",
    })
    action.update(settings)
    return action


class ApiCallErrorTest(unittest.TestCase):
    def setUp(self):
        self.window = FakeWindow()

    def run_api(self, action, run_id=""):
        return execute_actions(
            self.window, [action], {}, None, run_id=run_id)

    def test_retryable_server_error_keeps_its_status_code(self):
        error = urllib.error.HTTPError(
            "https://example.test/data", 503, "Service Unavailable",
            {}, io.BytesIO(b"try later"))
        self.addCleanup(error.close)
        with mock.patch("urllib.request.urlopen", side_effect=error) as call:
            with self.assertRaises(ActionError) as raised:
                self.run_api(api_action(
                    retry_attempts=1, retry_delay=0))
        self.assertEqual(raised.exception.code, "http_status")
        self.assertEqual(raised.exception.details["status"], 503)
        self.assertTrue(raised.exception.retryable)
        self.assertEqual(call.call_count, 2)

    def test_client_error_is_not_retried(self):
        error = urllib.error.HTTPError(
            "https://example.test/data", 404, "Not Found",
            {}, io.BytesIO(b"missing"))
        self.addCleanup(error.close)
        with mock.patch("urllib.request.urlopen", side_effect=error) as call:
            with self.assertRaises(ActionError) as raised:
                self.run_api(api_action(
                    retry_attempts=3, retry_delay=0))
        self.assertEqual(raised.exception.code, "http_status")
        self.assertEqual(raised.exception.details["status"], 404)
        self.assertFalse(raised.exception.retryable)
        self.assertEqual(call.call_count, 1)

    def test_connection_failure_is_retryable(self):
        error = urllib.error.URLError("no route to host")
        with mock.patch("urllib.request.urlopen", side_effect=error) as call:
            with self.assertRaises(ActionError) as raised:
                self.run_api(api_action(
                    retry_attempts=1, retry_delay=0))
        self.assertEqual(raised.exception.code, "connection_error")
        self.assertTrue(raised.exception.retryable)
        self.assertEqual(call.call_count, 2)

    def test_post_gets_a_stable_idempotency_key(self):
        with mock.patch(
                "urllib.request.urlopen",
                return_value=FakeResponse()) as call:
            self.run_api(
                api_action(method="POST", body="{}"), run_id="run-1")
        self.assertEqual(
            request_headers(call)["idempotency-key"], "run-1:0")

    def test_a_retry_reuses_the_idempotency_key(self):
        error = urllib.error.HTTPError(
            "https://example.test/data", 503, "Service Unavailable",
            {}, io.BytesIO(b"try later"))
        self.addCleanup(error.close)
        with mock.patch(
                "urllib.request.urlopen",
                side_effect=[error, FakeResponse()]) as call:
            self.run_api(
                api_action(method="POST", body="{}",
                           retry_attempts=1, retry_delay=0,
                           retry_unsafe=True),
                run_id="run-1")
        keys = [
            {key.lower(): value for key, value in item.args[0].headers.items()}
            ["idempotency-key"]
            for item in call.call_args_list
        ]
        self.assertEqual(keys, ["run-1:0", "run-1:0"])

    def test_get_does_not_get_an_automatic_key(self):
        with mock.patch(
                "urllib.request.urlopen",
                return_value=FakeResponse()) as call:
            self.run_api(api_action(method="GET"), run_id="run-1")
        self.assertNotIn("idempotency-key", request_headers(call))

    def test_a_user_key_is_used_as_written(self):
        with mock.patch(
                "urllib.request.urlopen",
                return_value=FakeResponse()) as call:
            self.run_api(
                api_action(method="POST", body="{}",
                           idempotency_key="order-42"),
                run_id="run-1")
        self.assertEqual(
            request_headers(call)["idempotency-key"], "order-42")

    def test_a_manual_header_is_not_overridden(self):
        with mock.patch(
                "urllib.request.urlopen",
                return_value=FakeResponse()) as call:
            self.run_api(
                api_action(method="POST", body="{}",
                           headers="Idempotency-Key: manual"),
                run_id="run-1")
        self.assertEqual(
            request_headers(call)["idempotency-key"], "manual")


if __name__ == "__main__":
    unittest.main()
