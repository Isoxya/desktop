# -*- coding: utf-8 -*-
"""Durable journals coalesce writes without losing forced transitions."""

import os
import tempfile
import unittest
from unittest import mock

from webstudio.actions.runtime.execution import journal as journal_module
from webstudio.actions.runtime.execution.journal import (
    JOURNAL_MAX_COMPLETED, RunJournal,
)


class JournalWriteTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = os.path.join(self.temp.name, "run.json")

    def journal(self):
        return RunJournal(
            os.path.join(self.temp.name, "demo.webstudio"),
            "hash-1", "run-1", 5, path=self.path)

    def test_actions_are_coalesced_but_flush_forces_a_write(self):
        with mock.patch.object(
                journal_module, "atomic_write_text",
                wraps=journal_module.atomic_write_text) as write:
            journal = self.journal()
            journal.start({})
            write.reset_mock()

            journal.record_action(0, {"name": "One"}, {"n": 1})
            journal.record_action(1, {"name": "Two"}, {"n": 2})
            journal.record_action(2, {"name": "Three"}, {"n": 3})
            self.assertEqual(write.call_count, 1)

            journal.flush()
            self.assertEqual(write.call_count, 2)

    def test_finish_always_writes_the_terminal_state(self):
        with mock.patch.object(
                journal_module, "atomic_write_text",
                wraps=journal_module.atomic_write_text) as write:
            journal = self.journal()
            journal.start({})
            journal.record_action(0, {"name": "One"}, {})
            write.reset_mock()

            journal.record_action(1, {"name": "Two"}, {})
            self.assertEqual(write.call_count, 0)
            journal.finish("success")
            self.assertEqual(write.call_count, 1)

    def test_completed_timeline_is_bounded(self):
        journal = RunJournal(
            "", "hash-1", "run-1", JOURNAL_MAX_COMPLETED + 2, durable=False)
        for index in range(JOURNAL_MAX_COMPLETED + 2):
            journal.record_action(index, {"name": f"Action {index}"}, {})
        completed = journal.data["completed"]
        self.assertEqual(len(completed), JOURNAL_MAX_COMPLETED)
        self.assertEqual(completed[0]["index"], 2)
        self.assertEqual(
            completed[-1]["index"], JOURNAL_MAX_COMPLETED + 1)


if __name__ == "__main__":
    unittest.main()
