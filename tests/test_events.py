# -*- coding: utf-8 -*-
"""The worker-to-window messages are explicit records, not magic tuples."""

import unittest

from webstudio.app.events import (
    Highlight, LogAppend, RunFinished, StatusUpdate, UserPrompt,
    VariablesUpdated,
)


class EventTest(unittest.TestCase):
    def test_events_carry_only_the_data_the_window_needs(self):
        action = {"id": "a1", "name": "Wait"}
        highlight = Highlight(action)
        self.assertIs(highlight.action, action)

        self.assertEqual(StatusUpdate("Ready").text, "Ready")
        self.assertEqual(LogAppend("line").text, "line")
        self.assertEqual(VariablesUpdated({"n": 1}).snapshot, {"n": 1})
        self.assertEqual(RunFinished("done").message, "done")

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
