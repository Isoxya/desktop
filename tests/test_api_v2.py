# -*- coding: utf-8 -*-
"""API_Call v2: response metadata and downloads into the run."""

import email.message
import os
import queue
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from webstudio.actions.registry import new_action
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


class FakeResponse:
    def __init__(self, body=b'{"ok": true}'):
        self._body = body
        self.status = 201
        self.url = "https://example.test/final"
        self.headers = email.message.EmailMessage()
        self.headers["Content-Type"] = "application/json; charset=utf-8"
        self.headers["X-Test"] = "yes"
        self.headers["Set-Cookie"] = "session=abc; Path=/"

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def make(**settings):
    action = new_action("API_Call")
    action.update({
        "url": "https://example.test/data",
        "method": "GET",
    })
    action.update(settings)
    return action


class ApiV2Test(unittest.TestCase):
    def setUp(self):
        self.window = FakeWindow()

    def test_full_response_metadata_and_cookies_are_saved(self):
        variables = {}
        with mock.patch(
                "urllib.request.urlopen", return_value=FakeResponse()):
            execute_actions(self.window, [make(
                save_to="body",
                save_status_to="@status",
                save_headers_to="@headers",
                save_cookies_to="@cookies",
                save_response_to="@full",
            )], variables, None)
        self.assertEqual(variables["body"], {"ok": True})
        self.assertEqual(variables["status"], 201)
        self.assertEqual(variables["headers"]["X-Test"], "yes")
        self.assertEqual(variables["cookies"], {"session": "abc"})
        self.assertEqual(variables["full"]["status"], 201)
        self.assertEqual(variables["full"]["body"], {"ok": True})

    def test_a_download_is_written_into_the_run_and_can_be_exported(self):
        with tempfile.TemporaryDirectory(dir=os.path.expanduser("~")) as home:
            relative = os.path.relpath(home, os.path.expanduser("~"))
            destination = "/" + relative + "/download.bin"
            variables = {}
            with mock.patch(
                    "urllib.request.urlopen",
                    return_value=FakeResponse(body=b"payload")):
                execute_actions(self.window, [
                    make(save_to="download_path",
                         download_to="media/download.bin"),
                    new_action("Save_to_Disk") | {
                        "variable": "@download_path",
                        "path": destination,
                    },
                ], variables, None)
            self.assertEqual(
                variables["download_path"].read_bytes(), b"payload")
            self.assertEqual(
                Path(os.path.join(home, "download.bin")).read_bytes(),
                b"payload")


if __name__ == "__main__":
    unittest.main()
