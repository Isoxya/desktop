# -*- coding: utf-8 -*-
"""Scale checks for a large run and a long undo history."""

import queue
import time
import unittest

from webstudio.actions.registry import new_action
from webstudio.actions.runtime.execution.report import RunReport
from webstudio.actions.runtime.interpreter import execute_actions
from webstudio.app.command_history import (
    MAX_UNDO_BYTES, MAX_UNDO_STATES, UNDO_SIZE_KEY, estimate_state_size,
    trim_undo_stack,
)


class FakeWindow:
    def __init__(self):
        self.webdriver_config = {}
        self.ui_queue = queue.Queue()
        self.active_driver = None
        self.active_process = None
        self.stop_requested = False

    def check_pause_and_stop(self):
        return self.stop_requested


class ScaleTest(unittest.TestCase):
    def test_five_thousand_actions_complete(self):
        actions = [new_action("Comment") for _ in range(5000)]
        report = RunReport(
            "", "demo", "hash-1", "scale-run", len(actions), durable=False)
        report.start({})
        started = time.monotonic()
        execute_actions(FakeWindow(), actions, {}, run_report=report)
        elapsed = time.monotonic() - started
        report.finish("success")
        self.assertEqual(report.data["completed_count"], 5000)
        # A quadratic report or recovery path takes minutes here; the linear
        # path is a couple of seconds on a normal desktop.
        self.assertLess(elapsed, 30.0)

    def test_a_thousand_edits_keep_the_undo_stack_bounded(self):
        shared = [
            {"id": str(index), "name": "Comment"} for index in range(1000)
        ]
        states = []
        started = time.monotonic()
        for index in range(1000):
            state = {"actions": shared, "variables": {"counter": index}}
            state[UNDO_SIZE_KEY] = estimate_state_size(state)
            states.append(state)
            trim_undo_stack(states)
        elapsed = time.monotonic() - started
        self.assertLessEqual(len(states), MAX_UNDO_STATES)
        self.assertLessEqual(
            sum(state[UNDO_SIZE_KEY] for state in states), MAX_UNDO_BYTES)
        self.assertLess(elapsed, 30.0)


if __name__ == "__main__":
    unittest.main()
