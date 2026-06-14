# -*- coding: utf-8 -*-
"""The run journal records nested actions without changing resume."""

import queue
import unittest

from tests.support import require_gtk
from webstudio.actions.registry import action, new_action
from webstudio.actions.runtime.execution.errors import ActionError
from webstudio.actions.runtime.execution.journal import RunJournal
from webstudio.actions.runtime.execution.report import RunReport
from webstudio.actions.runtime.interpreter import execute_actions
from webstudio.actions.spec import ActionSpec


def _fail(ctx):
    raise ActionError("nested boom", code="timeout", retryable=True)


action(ActionSpec("Test_JournalNestedFail", "Scripting", "Test helper.", ()),
       run=_fail)


class FakeWindow:
    def __init__(self):
        self.webdriver_config = {}
        self.default_webdriver_config = {"max_loop_iterations": 10000}
        self.ui_queue = queue.Queue()
        self.active_driver = None
        self.active_process = None
        self.stop_requested = False
        self.subflows = []

    def check_pause_and_stop(self):
        return self.stop_requested


def make(name, **settings):
    item = new_action(name)
    item.update(settings)
    return item


class JournalRegressionTest(unittest.TestCase):
    def setUp(self):
        self.window = FakeWindow()

    def journal(self, count=3):
        journal = RunJournal(
            "", "hash-1", "run-1", count, durable=False)
        journal.start({})
        return journal

    def test_journal_records_nested_actions_with_paths(self):
        journal = self.journal(count=2)
        actions = [
            make("Action_Group", children=[
                make("Set_Variable", assignment="a = 1"),
                make("Set_Variable", assignment="b = 2"),
            ]),
            make("Set_Variable", assignment="after = yes"),
        ]
        execute_actions(
            self.window, actions, {}, None, journal=journal)

        data = journal.view_snapshot()
        completed = {entry["path"]: entry for entry in data["completed"]}
        self.assertEqual(set(completed), {"0.0", "0.1", "0", "1"})
        self.assertEqual(completed["0"]["depth"], 0)
        self.assertEqual(completed["0.0"]["depth"], 1)
        self.assertEqual(completed["0.0"]["parent"], "0")
        self.assertEqual(
            [entry["path"] for entry in data["completed"]],
            ["0.0", "0.1", "0", "1"])
        # Durable resume still points at the next top-level action.
        self.assertEqual(journal.next_index, 2)

    def test_journal_records_the_nested_failure_path(self):
        journal = self.journal(count=2)
        actions = [
            make("If_Condition", condition="true", children=[
                make("Set_Variable", assignment="first = yes"),
                make("Test_JournalNestedFail"),
            ]),
            make("Set_Variable", assignment="after = yes"),
        ]
        with self.assertRaises(ActionError):
            execute_actions(
                self.window, actions, {}, None, journal=journal)

        data = journal.view_snapshot()
        self.assertEqual(data["status"], "failed")
        self.assertEqual(data["failed_index"], 0)
        self.assertEqual(data["failed_path"], "0.1")
        self.assertEqual(
            data["failed_action"]["name"], "Test_JournalNestedFail")
        self.assertEqual(data["failed_action"]["path"], "0.1")
        self.assertEqual(journal.next_index, 0)
        self.assertEqual(
            [entry["path"] for entry in data["completed"]], ["0.0"])

    def test_resume_report_ignores_nested_journal_rows(self):
        report = RunReport(
            "", "demo", "hash-1", "run-1", 2, durable=False)
        report.import_completed([
            {"index": 0, "path": "0.0", "name": "Child"},
            {"index": 0, "path": "0", "name": "Group"},
            {"index": 1, "path": "1", "name": "After"},
        ])
        paths = [entry["path"] for entry in report.data["actions"]]
        self.assertEqual(paths, ["0", "1"])

    def test_loop_journal_paths_stay_stable(self):
        journal = self.journal(count=1)
        actions = [
            make("Repeat_Loop", count="2", children=[
                make("Set_Variable", assignment="n = @n + 1"),
            ]),
        ]
        execute_actions(
            self.window, actions, {"n": 0}, None, journal=journal)

        data = journal.view_snapshot()
        nested = [entry for entry in data["completed"]
                  if entry["path"] == "0.0"]
        self.assertTrue(nested)
        self.assertEqual(journal.next_index, 1)

    @require_gtk
    def test_nested_journal_rows_are_indented(self):
        from webstudio.ui.shell.journal_view import JournalActionRow

        row = JournalActionRow()
        row.update({
            "index": 0, "path": "0", "depth": 0,
            "name": "Group", "state": "completed",
        })
        self.assertEqual(row.get_margin_start(), 0)
        row.update({
            "index": 1, "path": "0.1", "depth": 1,
            "name": "Child", "state": "completed",
        })
        self.assertEqual(row.get_margin_start(), 16)
        self.assertIn("journal-row-nested", row.get_css_classes())


if __name__ == "__main__":
    unittest.main()
