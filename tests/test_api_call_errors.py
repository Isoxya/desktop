# -*- coding: utf-8 -*-
"""API_Call reports HTTP and connection failures as structured errors."""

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

    def run_api(self, action):
        return execute_actions(
            self.window, [action], {}, None)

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


if __name__ == "__main__":
    unittest.main()
