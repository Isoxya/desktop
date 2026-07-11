# -*- coding: utf-8 -*-
"""The worker-to-window messages are explicit records, not magic tuples."""

import unittest

from webstudio.app.events import (
    Highlight, JournalMessage, RunFailed, RunFinished, StatusUpdate,
    UserPrompt, VariablesUpdated,
)


class EventTest(unittest.TestCase):
    def test_events_carry_only_the_data_the_window_needs(self):
        action = {"id": "a1", "name": "Wait"}
        highlight = Highlight(action)
        self.assertIs(highlight.action, action)

        self.assertEqual(StatusUpdate("Ready").text, "Ready")
        self.assertEqual(JournalMessage("line").text, "line")
        self.assertEqual(VariablesUpdated({"n": 1}).snapshot, {"n": 1})
        finished = RunFinished("done")
        self.assertEqual(finished.message, "done")
        self.assertFalse(finished.stopped)
        self.assertTrue(RunFinished("done", stopped=True).stopped)
        failed = RunFailed(
            "failed", failed_index=2, failed_action=action,
            snapshot={"n": 1})
        self.assertEqual(failed.failed_index, 2)
        self.assertIs(failed.failed_action, action)
        self.assertEqual(failed.snapshot, {"n": 1})

        def callback(answer):
            return None
        prompt = UserPrompt("Question", "Type a value", callback)
        self.assertEqual((prompt.title, prompt.message), ("Question", "Type a value"))
        self.assertIs(prompt.callback, callback)

    def test_events_are_immutable(self):
        with self.assertRaises(Exception):
            StatusUpdate("Ready").text = "Changed"


if __name__ == "__main__":
    unittest.main()
