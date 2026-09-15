# -*- coding: utf-8 -*-
"""The AI tool that reads the last finished run's execution journal."""

import json
import unittest
from types import SimpleNamespace

from webstudio.ai.agent.tools.registry import execute_tool, prepare_tool


class FakeJournal:
    def __init__(self, data):
        self.data = data

    def view_snapshot(self):
        return dict(self.data)


def window(journal=None, snapshot=None):
    return SimpleNamespace(
        run_journal=journal,
        _journal_view_snapshot=snapshot or {},
    )


def call_tool(host, arguments=None):
    prepared = prepare_tool(
        host, "get_execution_journal", arguments or {})
    result = execute_tool(host, prepared)
    try:
        payload = json.loads(result["content"])
    except json.JSONDecodeError:
        payload = None
    return result, payload


class ExecutionJournalToolTest(unittest.TestCase):
    def failed_journal(self):
        return {
            "run_id": "run-123",
            "project_path": "/projects/demo.webstudio",
            "action_count": 3,
            "next_index": 2,
            "status": "failed",
            "started_at": 1000.0,
            "updated_at": 1030.0,
            "completed": [
                {"index": 0, "path": "0", "depth": 0, "parent": "",
                 "name": "Open_URL", "attempt": 1},
                {"index": 1, "path": "1.0", "depth": 1, "parent": "1",
                 "name": "Set_Variable", "attempt": 1},
                {"index": 1, "path": "1", "depth": 0, "parent": "",
                 "name": "If_Condition", "attempt": 1, "skipped": True},
            ],
            "failed_index": 2,
            "failed_path": "2",
            "failed_action": {
                "index": 2, "path": "2", "depth": 0, "parent": "",
                "name": "Press_Element", "attempt": 1,
            },
            "error": {
                "code": "runtime_error",
                "message": "The element was not found.",
                "path": "2",
                "retryable": True,
                "details": {"selector": "#submit"},
            },
            "skipped_count": 1,
        }

    def test_failed_run_returns_the_timeline_and_error(self):
        host = window(FakeJournal(self.failed_journal()))
        result, payload = call_tool(host)

        self.assertTrue(result["ok"])
        self.assertEqual(payload["run_id"], "run-123")
        self.assertEqual(payload["status"], "failed")
        self.assertEqual(payload["action_count"], 3)
        self.assertEqual(payload["next_index"], 2)
        self.assertEqual(payload["duration_seconds"], 30.0)
        self.assertEqual(payload["skipped_count"], 1)
        self.assertEqual(payload["total_entries"], 4)
        self.assertEqual(
            [entry["path"] for entry in payload["entries"]],
            ["0", "1", "1.0", "2"])
        self.assertEqual(
            [entry["state"] for entry in payload["entries"]],
            ["completed", "skipped", "completed", "failed"])
        failure = payload["failure"]
        self.assertEqual(failure["path"], "2")
        self.assertEqual(failure["name"], "Press_Element")
        self.assertEqual(
            failure["error"]["message"], "The element was not found.")
        self.assertTrue(failure["error"]["retryable"])
        self.assertEqual(
            failure["error"]["details"]["selector"], "#submit")

    def test_restored_document_snapshot_is_used_without_a_live_journal(self):
        data = self.failed_journal()
        host = window(snapshot=data)
        result, payload = call_tool(host)

        self.assertTrue(result["ok"])
        self.assertEqual(payload["status"], "failed")
        self.assertEqual(payload["failure"]["path"], "2")

    def test_long_journals_can_be_paged(self):
        data = {
            "status": "success",
            "completed": [
                {"index": index, "path": str(index), "depth": 0,
                 "name": f"Action {index}"}
                for index in range(5)
            ],
            "skipped_count": 0,
            "action_count": 5,
            "next_index": 5,
        }
        host = window(FakeJournal(data))
        result, payload = call_tool(host, {"offset": 1, "limit": 2})

        self.assertTrue(result["ok"])
        self.assertEqual(payload["total_entries"], 5)
        self.assertEqual(payload["returned_entries"], 2)
        self.assertEqual(payload["offset"], 1)
        self.assertEqual(payload["next_offset"], 3)
        self.assertTrue(payload["truncated"])
        self.assertEqual(
            [entry["path"] for entry in payload["entries"]], ["1", "2"])

    def test_no_run_and_running_run_are_explained(self):
        result, payload = call_tool(window())
        self.assertFalse(result["ok"])
        self.assertIn("Run the project first", result["content"])

        result, payload = call_tool(
            window(FakeJournal({"status": "running"})))
        self.assertFalse(result["ok"])
        self.assertIn("still running", result["content"])


if __name__ == "__main__":
    unittest.main()
