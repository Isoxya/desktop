# -*- coding: utf-8 -*-
"""The Windows single-instance guard does not start a second editor."""

import json
import time
import unittest
import uuid
from unittest import mock

from webstudio.icon_names import APP_ID
from webstudio.platform import single_instance


class SingleInstanceTest(unittest.TestCase):
    def test_default_name_is_local_and_app_specific(self):
        self.assertTrue(single_instance.DEFAULT_NAME.startswith("Local\\"))
        self.assertIn(APP_ID, single_instance.DEFAULT_NAME)

    def test_non_windows_is_a_no_op(self):
        with mock.patch.object(single_instance, "IS_WINDOWS", False), \
                mock.patch.object(
                    single_instance, "_create_mutex") as create:
            lock = single_instance.SingleInstance("test")
            self.assertTrue(lock.acquire())
            self.assertTrue(lock.acquire())
            lock.release()
            create.assert_not_called()

    def test_an_existing_mutex_is_closed_and_rejected(self):
        with mock.patch.object(single_instance, "IS_WINDOWS", True), \
                mock.patch.object(
                    single_instance, "_create_mutex",
                    return_value=(123, single_instance.ERROR_ALREADY_EXISTS)
                ), mock.patch.object(
                    single_instance, "_close_handle") as close:
            lock = single_instance.SingleInstance("test")
            self.assertFalse(lock.acquire())
            close.assert_called_once_with(123)

    def test_a_mutex_failure_still_lets_the_app_start(self):
        with mock.patch.object(single_instance, "IS_WINDOWS", True), \
                mock.patch.object(
                    single_instance, "_create_mutex",
                    side_effect=OSError("mutex unavailable")):
            lock = single_instance.SingleInstance("test")
            self.assertTrue(lock.acquire())
            lock.release()

    def test_release_closes_the_handle_once(self):
        with mock.patch.object(single_instance, "IS_WINDOWS", True), \
                mock.patch.object(
                    single_instance, "_create_mutex",
                    return_value=(55, 0)), \
                mock.patch.object(
                    single_instance, "_close_handle") as close:
            lock = single_instance.SingleInstance("test")
            self.assertTrue(lock.acquire())
            lock.release()
            lock.release()
            close.assert_called_once_with(55)

    def test_forward_sends_the_paths_as_json(self):
        class Connection:
            def __init__(self):
                self.payload = None
                self.closed = False

            def send_bytes(self, payload):
                self.payload = payload

            def close(self):
                self.closed = True

        connection = Connection()
        lock = single_instance.SingleInstance("test", r"\\.\pipe\test")
        with mock.patch.object(single_instance, "IS_WINDOWS", True), \
                mock.patch.object(
                    single_instance, "_pipe_client",
                    return_value=connection):
            self.assertTrue(lock.forward(["/tmp/one.webstudio"]))
        self.assertEqual(
            json.loads(connection.payload.decode("utf-8")),
            {"paths": ["/tmp/one.webstudio"]})
        self.assertTrue(connection.closed)

    def test_an_empty_forward_still_activates_the_running_instance(self):
        connection = mock.Mock()
        lock = single_instance.SingleInstance("test", r"\\.\pipe\test")
        with mock.patch.object(single_instance, "IS_WINDOWS", True), \
                mock.patch.object(
                    single_instance, "_pipe_client",
                    return_value=connection):
            self.assertTrue(lock.forward([]))
        self.assertEqual(
            json.loads(connection.send_bytes.call_args.args[0].decode("utf-8")),
            {"paths": []})

    def test_a_dispatched_request_reaches_the_open_handler(self):
        lock = single_instance.SingleInstance("test")
        opened = []
        lock._on_open = opened.append
        with mock.patch.object(single_instance, "_schedule") as schedule:
            lock._dispatch(
                json.dumps({"paths": ["/tmp/two.webstudio"]}).encode("utf-8"))
        schedule.assert_called_once_with(opened.append,
                                         ["/tmp/two.webstudio"])

    def test_a_supplied_scheduler_gets_the_open_callback(self):
        lock = single_instance.SingleInstance("test")
        opened = []
        scheduler = mock.Mock()
        lock._on_open = opened.append
        lock._scheduler = scheduler
        lock._dispatch(
            json.dumps({"paths": ["/tmp/two.webstudio"]}).encode("utf-8"))
        scheduler.assert_called_once_with(
            opened.append, ["/tmp/two.webstudio"])
        self.assertEqual(opened, [])

    def test_a_malformed_request_is_ignored(self):
        lock = single_instance.SingleInstance("test")
        lock._on_open = lambda _paths: None
        with mock.patch.object(single_instance, "_schedule") as schedule:
            lock._dispatch(b"not json")
        schedule.assert_not_called()

    @unittest.skipUnless(single_instance.IS_WINDOWS, "Windows named mutex")
    def test_a_named_mutex_is_exclusive_and_reusable(self):
        name = "Local\\WebStudio-test-" + uuid.uuid4().hex
        first = single_instance.SingleInstance(name)
        second = single_instance.SingleInstance(name)
        try:
            self.assertTrue(first.acquire())
            self.assertFalse(second.acquire())
        finally:
            first.release()
            second.release()
        third = single_instance.SingleInstance(name)
        try:
            self.assertTrue(third.acquire())
        finally:
            third.release()

    @unittest.skipUnless(single_instance.IS_WINDOWS, "Windows named pipe")
    def test_a_second_launch_forwards_its_file_to_the_first(self):
        from gi.repository import GLib

        suffix = uuid.uuid4().hex
        first = single_instance.SingleInstance(
            "Local\\WebStudio-test-" + suffix,
            r"\\.\pipe\WebStudio-test-" + suffix)
        second = single_instance.SingleInstance(
            first.name, first.pipe_name)
        opened = []

        def on_open(paths):
            opened.extend(paths)

        try:
            self.assertTrue(first.acquire())
            self.assertTrue(first.listen(on_open))
            self.assertTrue(second.forward([r"C:\tmp\one.webstudio"]))
            self.assertTrue(second.forward([r"C:\tmp\two.webstudio"]))
            context = GLib.MainContext.default()
            deadline = time.monotonic() + 5.0
            while len(opened) < 2 and time.monotonic() < deadline:
                while context.pending():
                    context.iteration(False)
                time.sleep(0.01)
        finally:
            first.release()
            second.release()
        self.assertEqual(
            opened, [r"C:\tmp\one.webstudio", r"C:\tmp\two.webstudio"])


if __name__ == "__main__":
    unittest.main()
