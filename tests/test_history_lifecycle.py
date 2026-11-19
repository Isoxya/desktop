# -*- coding: utf-8 -*-
"""Command history, undo state and the journal view follow their document."""

import os
import unittest

from tests.support import require_gtk
from isoxya.app.document_sessions import (
    DocumentSessions, same_document, switch_plan,
)


class FakeJournal:
    def __init__(self, data):
        self.data = data

    def view_snapshot(self):
        return dict(self.data)


class DocumentSessionsTest(unittest.TestCase):
    def setUp(self):
        self.store = DocumentSessions()

    def test_each_document_keeps_its_own_state(self):
        self.store.save("/projects/one.isy", "/projects/one.isy",
                        {"command_history": [{"id": 1}]})
        self.store.save("/library/helpers.isy",
                        "/projects/one.isy",
                        {"command_history": [{"id": 2}]})

        self.assertEqual(
            self.store.restore("/projects/one.isy"),
            {"command_history": [{"id": 1}]})
        self.assertEqual(
            self.store.restore("/library/helpers.isy"),
            {"command_history": [{"id": 2}]})
        self.assertIsNone(self.store.restore("/projects/two.isy"))

    def test_discarding_a_main_project_removes_its_subflow_session(self):
        self.store.save("/projects/one.isy", "/projects/one.isy",
                        {"command_history": [{"id": 1}]})
        self.store.save("/library/helpers.isy",
                        "/projects/one.isy",
                        {"command_history": [{"id": 2}]})
        self.store.save("/projects/two.isy", "/projects/two.isy",
                        {"command_history": [{"id": 3}]})

        removed = self.store.discard_main("/projects/one.isy")

        self.assertEqual(len(removed), 2)
        self.assertIsNone(self.store.restore("/projects/one.isy"))
        self.assertIsNone(self.store.restore("/library/helpers.isy"))
        self.assertEqual(
            self.store.restore("/projects/two.isy"),
            {"command_history": [{"id": 3}]})

    def test_switch_plan_preserves_a_subflow_round_trip(self):
        plan = switch_plan(
            "/projects/one.isy", "/projects/one.isy",
            "/library/helpers.isy", "/projects/one.isy")
        self.assertEqual(plan.save_document, "/projects/one.isy")
        self.assertEqual(plan.restore_document,
                         "/library/helpers.isy")
        self.assertEqual(plan.discard_main, "")

    def test_switch_plan_flushes_a_different_main_project(self):
        plan = switch_plan(
            "/library/helpers.isy", "/projects/one.isy",
            "/projects/two.isy", "/projects/two.isy")
        self.assertEqual(plan.save_document, "")
        self.assertEqual(plan.restore_document, "")
        self.assertEqual(
            plan.discard_main, os.path.abspath("/projects/one.isy"))

    def test_switch_plan_starts_clean_without_a_previous_project(self):
        plan = switch_plan(None, None, "/projects/one.isy",
                           "/projects/one.isy")
        self.assertEqual(tuple(plan), ("", "", ""))

    def test_same_document_compares_normalised_paths(self):
        self.assertTrue(same_document(
            "/projects/one.isy", "/projects/./one.isy"))
        self.assertFalse(same_document("/projects/one.isy", None))


@require_gtk
class HistoryLifecycleTest(unittest.TestCase):
    def window(self):
        from isoxya.ui.shell.history import WindowHistoryMixin
        from isoxya.ui.shell.journal_view import WindowJournalViewMixin

        class FakeWindow(WindowHistoryMixin, WindowJournalViewMixin):
            pass

        window = FakeWindow()
        window.state_file_path = "/projects/one.isy"
        window._main_project_path = "/projects/one.isy"
        window.command_history = []
        window._command_history_seq = 0
        window.undo_stack = []
        window.redo_stack = []
        window.run_journal = None
        window._journal_view_snapshot = {}
        return window

    def test_switching_subflow_and_back_restores_histories(self):
        window = self.window()
        window.command_history = [{"id": 1, "text": "edit\\add"}]
        window._command_history_seq = 1
        window.undo_stack = [{"actions": [], "variables": {}}]
        window.run_journal = FakeJournal({
            "status": "success",
            "completed": [{"index": 0, "path": "0", "name": "Wait"}],
        })
        window._save_document_history()

        # Entering the subflow has its own, clean document.
        window._reset_document_history()
        self.assertEqual(window.command_history, [])
        self.assertEqual(window.undo_stack, [])

        window.state_file_path = "/projects/one.isy"
        window._main_project_path = "/projects/one.isy"
        window._restore_document_history("/projects/one.isy")

        self.assertEqual(window.command_history, [{"id": 1, "text": "edit\\add"}])
        self.assertEqual(window.undo_stack, [{"actions": [], "variables": {}}])
        self.assertEqual(window._journal_view_snapshot["completed"][0]["name"],
                         "Wait")

    def test_forgetting_the_main_project_drops_every_saved_document(self):
        window = self.window()
        window.command_history = [{"id": 1}]
        window._save_document_history()
        window.state_file_path = "/library/helpers.isy"
        window._save_document_history()

        window._forget_main_project("/projects/one.isy")

        self.assertEqual(len(window._document_sessions_store()), 0)
        self.assertIsNone(
            window._document_sessions_store().restore(
                "/projects/one.isy"))

    def test_undo_after_restore_cannot_reach_another_document(self):
        window = self.window()
        window.undo_stack = [{"actions": [{"name": "One"}], "variables": {}}]
        window._save_document_history()

        window.state_file_path = "/library/helpers.isy"
        window._main_project_path = "/projects/one.isy"
        window.command_history = [{"id": 9}]
        window.undo_stack = [{"actions": [{"name": "Sub"}], "variables": {}}]
        window._save_document_history()

        window.state_file_path = "/projects/one.isy"
        window._main_project_path = "/projects/one.isy"
        window._restore_document_history("/projects/one.isy")

        self.assertEqual(window.undo_stack, [
            {"actions": [{"name": "One"}], "variables": {}}])
        self.assertEqual(window.command_history, [{"id": 1}])


if __name__ == "__main__":
    unittest.main()
