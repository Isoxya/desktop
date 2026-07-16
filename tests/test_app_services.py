# -*- coding: utf-8 -*-
"""The small application services stay headless."""

import threading
import time
import unittest

from webstudio.app.timestamps import command_timestamp, log_timestamp
from webstudio.app.shortcuts import edit_command_for_key
from webstudio.app.workers import start_daemon_thread


class AppServiceTest(unittest.TestCase):
    def test_log_timestamps_have_the_expected_shape(self):
        clock = time.strftime("%H:%M:%S")
        self.assertEqual(command_timestamp(), clock)
        self.assertEqual(log_timestamp(), f"[{clock}] ")

    def test_shortcuts_only_fire_with_control(self):
        self.assertEqual(edit_command_for_key(ord("z"), True), "edit\\undo")
        self.assertEqual(edit_command_for_key(ord("Y"), True), "edit\\redo")
        self.assertEqual(edit_command_for_key(ord("s"), True), "edit\\save")
        self.assertIsNone(edit_command_for_key(ord("z"), False))
        self.assertIsNone(edit_command_for_key(ord("a"), True))

    def test_worker_helper_runs_a_daemon_thread(self):
        seen = []
        done = threading.Event()

        def work(value):
            seen.append((value, threading.current_thread().daemon))
            done.set()

        start_daemon_thread(work, 7)
        self.assertTrue(done.wait(2))
        self.assertEqual(seen, [(7, True)])


if __name__ == "__main__":
    unittest.main()
