# -*- coding: utf-8 -*-
"""Durable run journals and their interpreter hook, without a browser."""

import json
import os
import queue
import tempfile
import unittest
from unittest import mock

from isoxya.actions.registry import new_action
from isoxya.actions.runtime.execution import journal as journal_module
from isoxya.actions.runtime.execution.errors import ActionError
from isoxya.actions.runtime.execution.journal import (
    RunJournal, canonical_project_hash, discard_journal, load_journal,
)
from isoxya.actions.runtime.interpreter import (
    execute_actions, next_index_after_skip,
)
from isoxya.app.events import RunFinished
try:
    from isoxya.ui.shell.journal import WindowJournalMixin
    from isoxya.ui.shell.journal_view import WindowJournalViewMixin
except Exception as exc:  # pragma: no cover - depends on the GTK install
    raise unittest.SkipTest(f"GTK is unavailable: {exc}") from exc


class FakeWindow:
    def __init__(self):
        self.webdriver_config = {}
        self.ui_queue = queue.Queue()
        self.active_driver = None
        self.active_process = None
        self.stop_requested = False

    def check_pause_and_stop(self):
        return self.stop_requested



def make(name, **settings):
    action = new_action(name)
    action.update(settings)
    return action


class JournalTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.project = os.path.join(self.temp.name, "demo.isy")
        patcher = mock.patch.object(
            journal_module, "JOURNAL_DIR", self.temp.name)
        patcher.start()
        self.addCleanup(patcher.stop)

    def new_journal(self, action_count=3):
        return RunJournal(self.project, "hash-1", "run-1", action_count)

    def read(self, journal):
        with open(journal.path, "r", encoding="utf-8") as handle:
            return json.load(handle)

    def test_start_writes_initial_state(self):
        journal = self.new_journal()
        self.assertTrue(journal.start({"n": 1}))
        data = self.read(journal)
        self.assertEqual(data["version"], 1)
        self.assertEqual(data["status"], "running")
        self.assertEqual(data["run_id"], "run-1")
        self.assertEqual(data["next_index"], 0)
        self.assertEqual(data["variables"], {"n": 1})

    def test_record_action_advances_and_reloads(self):
        journal = self.new_journal()
        journal.start({"n": 1})
        self.assertTrue(journal.record_action(
            0, {"id": "a1", "name": "Set_Variable"}, {"n": 2}, attempt=2))
        loaded = load_journal(self.project)
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.next_index, 1)
        self.assertEqual(loaded.variables, {"n": 2})
        self.assertEqual(loaded.data["completed"][0]["id"], "a1")
        self.assertEqual(loaded.data["completed"][0]["attempt"], 2)

    def test_record_failure_keeps_the_pre_action_snapshot(self):
        journal = self.new_journal()
        journal.start({"n": 1})
        error = ActionError("boom", code="http_status", details={"status": 500},
                            retryable=True)
        journal.record_failure(
            1, {"id": "a2", "name": "API_Call"}, error, {"n": 1}, {"n": 2})
        loaded = load_journal(self.project)
        self.assertEqual(loaded.status, "failed")
        self.assertEqual(loaded.failed_index, 1)
        self.assertEqual(loaded.pre_snapshot, {"n": 1})
        self.assertEqual(loaded.variables, {"n": 2})
        self.assertEqual(loaded.error().code, "http_status")
        self.assertTrue(loaded.error().retryable)
        self.assertTrue(loaded.is_resumable())

    def test_prepare_retry_clears_the_failure(self):
        journal = self.new_journal()
        journal.start({})
        journal.record_failure(
            1, {"id": "a2", "name": "API_Call"},
            ActionError("boom", code="timeout", retryable=True),
            {"n": 1}, {"n": 2})
        journal.prepare_retry(1, {"n": 1}, {"n": 1})
        loaded = load_journal(self.project)
        self.assertEqual(loaded.status, "running")
        self.assertEqual(loaded.next_index, 1)
        self.assertIsNone(loaded.failed_index)
        self.assertIsNone(loaded.error())
        self.assertEqual(loaded.variables, {"n": 1})

    def test_prepare_skip_advances_and_counts(self):
        journal = self.new_journal()
        journal.start({})
        journal.record_failure(
            1, {"id": "a2", "name": "Try_Catch"},
            ActionError("boom", code="timeout", retryable=True),
            {"n": 1}, {"n": 2})
        journal.prepare_skip(
            1, {"id": "a2", "name": "Try_Catch"}, {"n": 1}, {"n": 1})
        loaded = load_journal(self.project)
        self.assertEqual(loaded.status, "running")
        self.assertEqual(loaded.next_index, 2)
        self.assertEqual(loaded.skipped_count, 1)
        self.assertTrue(loaded.data["completed"][-1]["skipped"])

    def test_record_variables_updates_the_snapshot(self):
        journal = self.new_journal()
        journal.start({"n": 1})
        journal.record_variables({"n": 2})
        loaded = load_journal(self.project)
        self.assertEqual(loaded.variables, {"n": 2})
        self.assertEqual(loaded.status, "running")

    def test_a_group_records_the_index_after_its_handlers(self):
        journal = self.new_journal()
        journal.start({})
        journal.record_action(
            1, {"id": "try", "name": "Try_Catch"}, {}, next_index=5)
        loaded = load_journal(self.project)
        self.assertEqual(loaded.next_index, 5)

    def test_a_skipped_group_records_the_index_after_its_handlers(self):
        journal = self.new_journal()
        journal.start({})
        journal.prepare_skip(
            1, {"id": "try", "name": "Try_Catch"}, {}, {}, next_index=5)
        loaded = load_journal(self.project)
        self.assertEqual(loaded.next_index, 5)

    def test_finish_removes_the_journal(self):
        journal = self.new_journal()
        journal.start({})
        journal.finish("success")
        self.assertFalse(os.path.exists(journal.path))
        self.assertIsNone(load_journal(self.project))

    def test_discard_removes_the_journal(self):
        journal = self.new_journal()
        journal.start({})
        discard_journal(self.project)
        self.assertFalse(os.path.exists(journal.path))

    def test_a_terminal_journal_is_not_resumable(self):
        journal = self.new_journal()
        journal.start({})
        journal.data["status"] = "stopped"
        journal._write_locked()
        loaded = load_journal(self.project)
        self.assertFalse(loaded.is_resumable())

    def test_a_changed_project_hash_does_not_match(self):
        journal = self.new_journal()
        self.assertTrue(journal.matches("hash-1"))
        self.assertFalse(journal.matches("hash-2"))


class FakeJournalWindow(WindowJournalMixin):
    def __init__(self, project, config, actions=None, variables=None):
        self.state_file_path = project
        self.webdriver_config = {}
        self.default_webdriver_config = config
        self.actions = actions or []
        self.variables = variables or {}
        self.project_inputs = []
        self.project_outputs = []
        self.subflows = []
        self.run_id = "run-1"



class JournalOptInTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.project = os.path.join(self.temp.name, "demo.isy")
        patcher = mock.patch.object(
            journal_module, "JOURNAL_DIR", self.temp.name)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_new_journal_is_in_memory_unless_opted_in(self):
        off = FakeJournalWindow(self.project, {})
        journal = off._new_journal()
        self.assertIsNotNone(journal)
        self.assertFalse(journal.durable)
        self.assertIsNone(journal.path)
        on = FakeJournalWindow(self.project, {"run_journal": True})
        journal = on._new_journal()
        self.assertIsNotNone(journal)
        self.assertTrue(journal.durable)
        self.assertIsNotNone(journal.path)

    def test_a_scoped_probe_gets_an_in_memory_journal(self):
        window = FakeJournalWindow(
            self.project, {"run_journal": True},
            actions=[{"name": "One"}, {"name": "Two"}])
        journal = window._new_journal(action_count=1, durable=False)
        self.assertIsNotNone(journal)
        self.assertFalse(journal.durable)
        self.assertIsNone(journal.path)
        self.assertEqual(journal.action_count, 1)

    def test_a_disabled_journal_is_not_offered_and_is_discarded(self):
        journal = RunJournal(self.project, "hash-1", "run-1", 2)
        journal.start({})
        window = FakeJournalWindow(self.project, {})
        self.assertIsNone(window._resumable_journal())
        self.assertFalse(os.path.exists(journal.path))

    def test_an_enabled_journal_is_offered(self):
        journal = RunJournal(self.project, "hash-1", "run-1", 2)
        journal.start({})
        window = FakeJournalWindow(self.project, {"run_journal": True})
        loaded = window._resumable_journal()
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.run_id, "run-1")


class JournalViewTest(unittest.TestCase):
    def test_view_snapshot_omits_variable_snapshots(self):
        journal = RunJournal("", "hash-1", "run-1", 2, durable=False)
        journal.start({"secret": "x"})
        journal.record_action(
            0, {"id": "a1", "name": "Wait"}, {"secret": "y"})
        snapshot = journal.view_snapshot()
        self.assertEqual(snapshot["run_id"], "run-1")
        self.assertEqual(snapshot["action_count"], 2)
        self.assertEqual(snapshot["status"], "running")
        self.assertEqual(snapshot["completed"][0]["name"], "Wait")
        self.assertIn("started_at", snapshot)
        self.assertIn("updated_at", snapshot)
        self.assertNotIn("variables", snapshot)
        self.assertNotIn("pre_snapshot", snapshot)

    def test_entries_show_completed_skipped_running_and_failed(self):
        class FakeView(WindowJournalViewMixin):
            def __init__(self):
                self.actions = [
                    {"name": "One"}, {"name": "Two"},
                    {"name": "Three"}, {"name": "Four"},
                ]
                self.current_running_action = self.actions[2]

        view = FakeView()
        entries = view._journal_entries({
            "completed": [
                {"index": 0, "name": "One", "skipped": False},
                {"index": 1, "name": "Two", "skipped": True},
            ],
            "failed_index": 3,
            "failed_action": {"name": "Four"},
            "error": {"message": "boom"},
        })
        self.assertEqual(
            [entry["state"] for entry in entries],
            ["completed", "skipped", "running", "failed"])
        self.assertEqual(entries[-1]["error"], "boom")

    def test_a_failed_action_is_not_also_shown_as_running(self):
        class FakeView(WindowJournalViewMixin):
            def __init__(self):
                self.actions = [{"name": "One"}, {"name": "Two"}]
                self.current_running_action = self.actions[1]

        view = FakeView()
        entries = view._journal_entries({
            "completed": [],
            "failed_index": 1,
            "failed_action": {"name": "Two"},
            "error": {"message": "boom"},
        })
        self.assertEqual([entry["state"] for entry in entries], ["failed"])


class FakeMessageDialog:
    instances = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.responses = []
        self.appearances = {}
        self.default_response = None
        self.close_response = None
        self.handlers = []
        self.presented = False
        self.destroyed = False
        FakeMessageDialog.instances.append(self)

    def add_response(self, response, label):
        self.responses.append((response, label))

    def set_response_appearance(self, response, appearance):
        self.appearances[response] = appearance

    def set_default_response(self, response):
        self.default_response = response

    def set_close_response(self, response):
        self.close_response = response

    def connect(self, signal, handler):
        self.handlers.append((signal, handler))

    def present(self):
        self.presented = True

    def destroy(self):
        self.destroyed = True

    def respond(self, response):
        for signal, handler in self.handlers:
            if signal == "response":
                handler(self, response)


class ResumeWindow(FakeJournalWindow):
    def __init__(self, project, project_hash):
        super().__init__(project, {"run_journal": True})
        self.project_hash = project_hash
        self.resumed = None
        self.started = None
        self.resumed_callback = None
        self._resume_dialog_open = False

    def _project_hash(self):
        return self.project_hash

    def _resume_journal(self, journal, on_finish=None):
        self.resumed = journal
        self.resumed_callback = on_finish

    def _begin_new_run(self, discard_existing=True, on_finish=None):
        self.started = discard_existing
        self.started_callback = on_finish


class ResumeDialogTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.project = os.path.join(self.temp.name, "demo.isy")
        patcher = mock.patch.object(
            journal_module, "JOURNAL_DIR", self.temp.name)
        patcher.start()
        self.addCleanup(patcher.stop)
        FakeMessageDialog.instances = []
        dialog_patcher = mock.patch(
            "isoxya.ui.shell.journal.Adw.MessageDialog",
            FakeMessageDialog)
        dialog_patcher.start()
        self.addCleanup(dialog_patcher.stop)

    def journal(self, status="running"):
        journal = RunJournal(self.project, "hash-1", "run-1", 3)
        journal.start({"n": 1})
        if status != "running":
            journal.data["status"] = status
            journal._write_locked()
        return journal

    def test_a_matching_journal_offers_resume_and_warns(self):
        journal = self.journal()
        window = ResumeWindow(self.project, "hash-1")
        window._present_resume_dialog(journal)
        dialog = FakeMessageDialog.instances[-1]
        self.assertTrue(dialog.presented)
        self.assertEqual(dialog.kwargs["heading"], "Resume Unfinished Run?")
        self.assertIn("side effects", dialog.kwargs["body"])
        self.assertEqual(
            [response for response, _ in dialog.responses],
            ["cancel", "start_over", "resume"])
        self.assertEqual(dialog.default_response, "resume")
        dialog.respond("resume")
        self.assertIs(window.resumed, journal)
        self.assertTrue(dialog.destroyed)

    def test_a_changed_project_disables_resume(self):
        journal = self.journal()
        window = ResumeWindow(self.project, "hash-2")
        window._present_resume_dialog(journal)
        dialog = FakeMessageDialog.instances[-1]
        self.assertIn("changed", dialog.kwargs["body"])
        self.assertEqual(
            [response for response, _ in dialog.responses],
            ["cancel", "start_over"])
        self.assertEqual(dialog.default_response, "start_over")
        dialog.respond("start_over")
        self.assertIsNone(window.resumed)
        self.assertFalse(window.started)
        self.assertTrue(dialog.destroyed)

    def test_cancel_leaves_the_journal_alone(self):
        journal = self.journal()
        window = ResumeWindow(self.project, "hash-1")
        window._present_resume_dialog(journal)
        dialog = FakeMessageDialog.instances[-1]
        dialog.respond("cancel")
        self.assertIsNone(window.resumed)
        self.assertIsNone(window.started)
        self.assertTrue(os.path.exists(journal.path))

    def test_the_dialog_does_not_open_twice(self):
        journal = self.journal()
        window = ResumeWindow(self.project, "hash-1")
        window._resume_dialog_open = True
        self.assertFalse(window._present_resume_dialog(journal))
        self.assertEqual(FakeMessageDialog.instances, [])

    def test_resume_forwards_the_ai_waiting_callback(self):
        journal = self.journal()
        window = ResumeWindow(self.project, "hash-1")

        def callback(_event):
            pass

        window._present_resume_dialog(journal, on_finish=callback)
        FakeMessageDialog.instances[-1].respond("resume")
        self.assertIs(window.resumed, journal)
        self.assertIs(window.resumed_callback, callback)

    def test_start_over_forwards_the_ai_waiting_callback(self):
        journal = self.journal()
        window = ResumeWindow(self.project, "hash-2")

        def callback(_event):
            pass

        window._present_resume_dialog(journal, on_finish=callback)
        FakeMessageDialog.instances[-1].respond("start_over")
        self.assertFalse(window.started)
        self.assertIs(window.started_callback, callback)

    def test_cancelling_a_resume_answers_the_waiting_ai(self):
        journal = self.journal()
        window = ResumeWindow(self.project, "hash-1")
        events = []
        window._present_resume_dialog(journal, on_finish=events.append)
        FakeMessageDialog.instances[-1].respond("cancel")
        self.assertEqual(len(events), 1)
        self.assertIsInstance(events[0], RunFinished)
        self.assertTrue(events[0].stopped)


class SkipIndexTest(unittest.TestCase):
    def test_a_skipped_try_group_consumes_its_handlers(self):
        actions = [
            {"name": "Try_Catch"},
            {"name": "Catch_Block"},
            {"name": "Finally_Block"},
            {"name": "Set_Variable"},
        ]
        self.assertEqual(next_index_after_skip(actions, 0), 3)
        self.assertEqual(next_index_after_skip(actions, 3), 4)

    def test_a_plain_action_advances_by_one(self):
        self.assertEqual(next_index_after_skip([{"name": "Wait"}], 0), 1)


class ProjectHashTest(unittest.TestCase):
    def test_the_hash_is_stable_and_order_independent(self):
        first = canonical_project_hash(
            [{"name": "Set_Variable", "id": "a1"}], {"n": 1},
            {"browser": "Chrome", "profile": "Work"},
            [{"name": "x"}], ["y"], [])
        second = canonical_project_hash(
            [{"id": "a1", "name": "Set_Variable"}], {"n": 1},
            {"profile": "Work", "browser": "Chrome"},
            [{"name": "x"}], ["y"], [])
        self.assertEqual(first, second)

    def test_journal_settings_are_ignored(self):
        base = canonical_project_hash(
            [], {}, {"browser": "Chrome"}, [], [], [])
        noisy = canonical_project_hash(
            [], {}, {"browser": "Chrome", "run_journal": True}, [], [], [])
        self.assertEqual(base, noisy)

    def test_collapsing_rows_does_not_change_the_hash(self):
        expanded = [{
            "name": "Action_Group", "collapsed": False,
            "children": [{"name": "Wait", "collapsed": False}],
        }]
        collapsed = [{
            "name": "Action_Group", "collapsed": True,
            "children": [{"name": "Wait", "collapsed": True}],
        }]
        self.assertEqual(
            canonical_project_hash(expanded, {}, {}, [], [], []),
            canonical_project_hash(collapsed, {}, {}, [], [], []))

    def test_actions_and_inputs_change_the_hash(self):
        base = canonical_project_hash([{"name": "Wait"}], {}, {}, [], [], [])
        changed_action = canonical_project_hash(
            [{"name": "Wait", "seconds": 2}], {}, {}, [], [], [])
        changed_input = canonical_project_hash(
            [{"name": "Wait"}], {}, {}, [{"name": "target"}], [], [])
        self.assertNotEqual(base, changed_action)
        self.assertNotEqual(base, changed_input)


class InterpreterJournalTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.project = os.path.join(self.temp.name, "demo.isy")
        patcher = mock.patch.object(
            journal_module, "JOURNAL_DIR", self.temp.name)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.window = FakeWindow()
        self.journal = RunJournal(
            self.project, "hash-1", "run-1", 2)
        self.journal.start({})

    def read(self):
        with open(self.journal.path, "r", encoding="utf-8") as handle:
            return json.load(handle)

    def test_completed_top_level_actions_are_recorded(self):
        execute_actions(
            self.window,
            [make("Set_Variable", assignment="n = 2")],
            {"n": 1}, None, journal=self.journal)
        data = self.read()
        self.assertEqual(data["next_index"], 1)
        self.assertEqual(data["completed"][0]["name"], "Set_Variable")
        self.assertEqual(data["variables"]["n"], 2)

    def test_a_failed_action_is_not_recorded_as_completed(self):
        from isoxya.actions.registry import action, _REGISTERED
        from isoxya.actions.spec import ActionSpec

        def _fail(ctx):
            raise ActionError("boom", code="timeout", retryable=False)

        action(ActionSpec("Test_JournalFail", "Test", "fail"), run=_fail)
        self.addCleanup(
            lambda: _REGISTERED.pop("Test_JournalFail", None))
        with self.assertRaises(ActionError):
            execute_actions(
                self.window,
                [make("Test_JournalFail")],
                {}, None, journal=self.journal)
        data = self.read()
        self.assertEqual(data["next_index"], 0)
        self.assertEqual(data["completed"], [])


if __name__ == "__main__":
    unittest.main()
