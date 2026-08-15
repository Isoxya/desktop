# -*- coding: utf-8 -*-
"""Runtime variable notifications are coalesced for fast loops."""

import queue
import time
import unittest

from webstudio.actions.runtime.support import notify_vars
from webstudio.app.events import VariableChanged, VariablesUpdated


class RuntimeVars(dict):
    def __init__(self, values):
        super().__init__(values)
        self.snapshot_calls = 0

    def snapshot(self):
        self.snapshot_calls += 1
        return dict(self)


class FakeWindow:
    def __init__(self):
        self.ui_queue = queue.Queue()
        self._last_notified_vars = None


def drain(window):
    events = []
    while True:
        try:
            events.append(window.ui_queue.get_nowait())
        except queue.Empty:
            return events


class RuntimeNotificationTests(unittest.TestCase):
    def test_fast_updates_take_one_snapshot_per_interval(self):
        window = FakeWindow()
        runtime = RuntimeVars({"count": 1})

        notify_vars(window, runtime)
        runtime["count"] = 2
        window._last_notify_time = time.monotonic()
        notify_vars(window, runtime)

        self.assertEqual(runtime.snapshot_calls, 1)
        self.assertTrue(window._vars_notify_pending)

        window._last_notify_time = 0.0
        notify_vars(window, runtime)

        self.assertEqual(runtime.snapshot_calls, 2)
        self.assertFalse(window._vars_notify_pending)

        snapshots = [
            event.snapshot for event in drain(window)
            if isinstance(event, VariablesUpdated)
        ]
        self.assertEqual(snapshots, [{"count": 1}, {"count": 2}])

    def test_changed_keys_are_reported_only_with_a_queued_snapshot(self):
        window = FakeWindow()
        runtime = RuntimeVars({"count": 1})
        notify_vars(window, runtime)
        runtime["count"] = 2
        window._last_notify_time = time.monotonic()
        notify_vars(window, runtime)
        window._last_notify_time = 0.0
        notify_vars(window, runtime)

        changed = [
            (event.name, event.old, event.new)
            for event in drain(window)
            if isinstance(event, VariableChanged)
        ]
        self.assertEqual(changed, [("count", 1, 2)])


if __name__ == "__main__":
    unittest.main()
