# -*- coding: utf-8 -*-
"""Headless run reports and their interpreter hooks."""

import json
import os
import queue
import tempfile
import time
import unittest
from unittest import mock

from webstudio.actions.registry import _REGISTERED, action, new_action
from webstudio.actions.runtime.execution import report as report_module
from webstudio.actions.runtime.execution.errors import ActionError
from webstudio.actions.runtime.execution.report import (
    RunReport, format_duration, load_latest_report, prune_reports,
)
from webstudio.actions.runtime.interpreter import execute_actions
from webstudio.actions.spec import ActionSpec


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
    item = new_action(name)
    item.update(settings)
    return item


class RunReportTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        patcher = mock.patch.object(
            report_module, "REPORTS_DIR", self.temp.name)
        patcher.start()
        self.addCleanup(patcher.stop)

    def new_report(self, run_id="run-1", variables=None, path=None):
        return RunReport(
            "/tmp/demo.webstudio", "demo", "hash-1", run_id, 3,
            variables=variables, path=path)

    def read(self, report):
        with open(report.path, "r", encoding="utf-8") as handle:
            return json.load(handle)

    def test_start_and_finish_writes_the_report(self):
        report = self.new_report()
        self.assertTrue(report.start({"n": 1}))
        report.action_started(0, {"id": "a1", "name": "Open_URL"})
        report.action_finished(0)
        self.assertTrue(report.finish(
            "success", message="done", variables={"n": 2}))

        data = self.read(report)
        self.assertEqual(data["version"], 1)
        self.assertEqual(data["status"], "success")
        self.assertEqual(data["message"], "done")
        self.assertEqual(data["completed_count"], 1)
        self.assertEqual(data["variables"], {"n": 1})
        self.assertEqual(data["final_variables"], {"n": 2})
        action_data = data["actions"][0]
        self.assertEqual(action_data["name"], "Open_URL")
        self.assertEqual(action_data["status"], "success")
        self.assertGreaterEqual(action_data["duration"], 0.0)
        self.assertIsNotNone(data["finished_at"])

    def test_view_snapshot_can_page_the_action_list(self):
        report = self.new_report()
        report.start({})
        for index in range(5):
            report.action_started(
                index, {"id": f"a{index}", "name": "Open_URL"})
            report.action_finished(index)

        first = report.view_snapshot(0, 2)
        self.assertEqual(len(first["actions"]), 2)
        self.assertEqual(first["action_total"], 5)
        self.assertEqual([entry["index"] for entry in first["actions"]],
                         [0, 1])

        second = report.view_snapshot(2, 2)
        self.assertEqual([entry["index"] for entry in second["actions"]],
                         [2, 3])

        last = report.view_snapshot(4, 2)
        self.assertEqual([entry["index"] for entry in last["actions"]], [4])

        full = report.view_snapshot()
        self.assertEqual(len(full["actions"]), 5)
        self.assertEqual(full["action_total"], 5)
        self.assertIsNot(full["actions"][0], report.data["actions"][0])

    def test_retries_are_recorded_without_losing_the_final_attempt(self):
        report = self.new_report()
        report.start({})
        error = ActionError("temporary", code="timeout", retryable=True)
        report.action_started(0, {"id": "a1", "name": "API_Call"})
        report.record_retry(0, 1, error, delay=0.5)
        report.record_retry(0, 2, error, delay=1.0)
        report.action_finished(0, attempt=3)
        report.finish("success")

        data = self.read(report)
        action_data = data["actions"][0]
        self.assertEqual(action_data["attempt"], 3)
        self.assertEqual(len(action_data["retries"]), 2)
        self.assertEqual(data["retry_count"], 2)
        self.assertEqual(action_data["retries"][0]["attempt"], 1)

    def test_a_successful_retry_clears_the_previous_failure(self):
        report = self.new_report()
        report.start({})
        error = ActionError("temporary", code="timeout", retryable=True)
        report.action_started(0, {"id": "a1", "name": "API_Call"})
        report.action_failed(0, error)
        report.finish("failed", error=error)
        report.action_started(0, {"id": "a1", "name": "API_Call"},
                              attempt=2)
        report.action_finished(0, attempt=2)
        report.finish("success")

        data = self.read(report)
        self.assertEqual(data["status"], "success")
        self.assertIsNone(data["failure"])
        self.assertEqual(data["actions"][0]["status"], "success")
        self.assertEqual(len(data["actions"][0]["retries"]), 1)

    def test_secret_values_are_redacted_in_snapshots_and_errors(self):
        report = self.new_report(variables={
            "api_key": "abc",
            "nested": {"password": "hunter2", "safe": 1},
            "items": [{"token": "xyz"}],
        })
        report.start({
            "api_key": "abc",
            "nested": {"password": "hunter2", "safe": 1},
            "items": [{"token": "xyz"}],
        })
        error = ActionError(
            "boom", code="http_status",
            details={"token": "xyz", "status": 500})
        report.action_started(0, {"id": "a1", "name": "API_Call"})
        report.action_failed(0, error)
        report.finish("failed", error=error)

        data = self.read(report)
        self.assertEqual(data["variables"]["api_key"], "***")
        self.assertEqual(data["variables"]["nested"]["password"], "***")
        self.assertEqual(data["variables"]["nested"]["safe"], 1)
        self.assertEqual(data["variables"]["items"][0]["token"], "***")
        self.assertEqual(
            data["failure"]["error"]["details"]["token"], "***")
        self.assertEqual(
            data["failure"]["error"]["details"]["status"], 500)
        self.assertEqual(data["actions"][0]["status"], "failed")

    def test_pruning_keeps_only_the_newest_reports(self):
        for index in range(25):
            path = os.path.join(self.temp.name, f"run-{index}.json")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("{}")
            os.utime(path, (1000 + index, 1000 + index))
        screenshot = os.path.join(self.temp.name, "run-0.failure.png")
        with open(screenshot, "w", encoding="utf-8") as handle:
            handle.write("png")

        prune_reports(20)

        remaining = sorted(os.listdir(self.temp.name))
        self.assertEqual(len(remaining), 20)
        self.assertNotIn("run-0.json", remaining)
        self.assertNotIn("run-0.failure.png", remaining)
        self.assertNotIn("run-4.json", remaining)
        self.assertIn("run-5.json", remaining)
        self.assertIn("run-24.json", remaining)

    def test_disabling_a_report_stops_future_writes(self):
        report = self.new_report()
        report.start({})
        path = report.path
        report.disable()
        report.action_started(0, {"id": "a1", "name": "Open_URL"})
        report.action_finished(0)
        self.assertTrue(report.finish("success"))

        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual(data["status"], "running")
        self.assertEqual(data["actions"], [])
        self.assertIsNone(report.path)

    def test_failure_artifacts_are_written_beside_the_report(self):
        class FakeDriver:
            page_source = "<html><body>failed page</body></html>"

            def save_screenshot(self, path):
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write("png")
                return True

        report = self.new_report()
        report.start({})
        report.action_started(0, {"id": "a1", "name": "Open_URL"})
        report.action_failed(0, ActionError("boom", code="element_timeout"))
        artifacts = report.capture_failure(FakeDriver())
        report.finish("failed", error=ActionError("boom"))

        self.assertTrue(os.path.exists(artifacts["screenshot"]))
        self.assertTrue(os.path.exists(artifacts["dom"]))
        with open(artifacts["dom"], encoding="utf-8") as handle:
            self.assertIn("failed page", handle.read())
        data = self.read(report)
        self.assertEqual(data["artifacts"], artifacts)

    def test_latest_report_prefers_the_newest_matching_project(self):
        older = self.new_report(run_id="older")
        older.start({})
        older.finish("success")
        newer = self.new_report(run_id="newer")
        newer.start({})
        newer.finish("success")
        os.utime(older.path, (1000, 1000))
        os.utime(newer.path, (2000, 2000))

        latest = load_latest_report("/tmp/demo.webstudio")
        self.assertIsNotNone(latest)
        self.assertEqual(latest.run_id, "newer")
        self.assertIsNone(load_latest_report("/tmp/other.webstudio"))

    def test_format_duration_is_compact(self):
        self.assertEqual(format_duration(0.25), "250 ms")
        self.assertEqual(format_duration(2.5), "2.50s")
        self.assertEqual(format_duration(65), "1m 5.0s")


class ReportInterpreterTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        patcher = mock.patch.object(
            report_module, "REPORTS_DIR", self.temp.name)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.window = FakeWindow()

    def new_report(self, run_id="run-int"):
        report = RunReport(
            "/tmp/demo.webstudio", "demo", "hash-1", run_id, 3)
        report.start({})
        return report

    def test_a_successful_action_records_its_timing(self):
        report = self.new_report()
        execute_actions(
            self.window,
            [make("Set_Variable", assignment="n = 2")],
            {}, None, run_report=report)
        report.finish("success")

        with open(report.path, encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual(data["actions"][0]["name"], "Set_Variable")
        self.assertEqual(data["actions"][0]["status"], "success")
        self.assertGreaterEqual(data["actions"][0]["duration"], 0.0)
        self.assertEqual(data["completed_count"], 1)

    def test_a_failure_records_the_structured_error(self):
        report = self.new_report()
        with self.assertRaises(ActionError) as raised:
            execute_actions(
                self.window,
                [make("Assert_Value", expression="false", message="boom")],
                {}, None, run_report=report)
        report.finish("failed", error=raised.exception)

        with open(report.path, encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual(data["actions"][0]["status"], "failed")
        self.assertEqual(
            data["failure"]["error"]["message"], "boom")
        self.assertEqual(
            data["actions"][0]["error"]["message"], "boom")

    def test_nested_actions_and_loop_iterations_are_reported(self):
        report = self.new_report()
        loop = make(
            "Repeat_Loop", count="2", id="loop",
            children=[make("Set_Variable", assignment="n = @n + 1",
                           id="child")])
        execute_actions(self.window, [loop], {"n": 0}, None,
                        run_report=report)
        report.finish("success")

        with open(report.path, encoding="utf-8") as handle:
            data = json.load(handle)
        entries = data["actions"]
        self.assertEqual(len(entries), 3)
        self.assertEqual(entries[0]["path"], "0")
        self.assertEqual(entries[0]["name"], "Repeat_Loop")
        child_entries = [entry for entry in entries
                         if entry["name"] == "Set_Variable"]
        self.assertEqual(len(child_entries), 2)
        self.assertEqual({entry["path"] for entry in child_entries}, {"0.0"})
        self.assertTrue(all(entry["status"] == "success"
                            for entry in child_entries))
        self.assertEqual(data["completed_count"], 3)

    def test_automatic_retries_appear_in_the_report(self):
        def flaky(ctx):
            attempts = ctx.runtime_vars.get("_report_attempts", 0) + 1
            ctx.runtime_vars["_report_attempts"] = attempts
            if attempts < 3:
                raise ActionError(
                    "temporary", code="timeout", retryable=True)

        action(
            ActionSpec("Test_Report_Flaky", "Test", "Retry report action",
                       idempotent=True),
            run=flaky,
        )
        self.addCleanup(lambda: _REGISTERED.pop("Test_Report_Flaky", None))

        report = self.new_report()
        execute_actions(
            self.window,
            [make("Test_Report_Flaky", retry_attempts=2, retry_delay=0)],
            {}, None, run_report=report)
        report.finish("success")

        with open(report.path, encoding="utf-8") as handle:
            data = json.load(handle)
        action_data = data["actions"][0]
        self.assertEqual(action_data["status"], "success")
        self.assertEqual(action_data["attempt"], 3)
        self.assertEqual(len(action_data["retries"]), 2)
        self.assertEqual(data["retry_count"], 2)


if __name__ == "__main__":
    unittest.main()
