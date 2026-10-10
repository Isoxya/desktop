# -*- coding: utf-8 -*-
"""Tests for the AI test-run tool and its deferred result hand-off."""

import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from webstudio.ai.agent.tools.common import ToolError
from webstudio.ai.agent.tools.registry import execute_tool, prepare_tool
from webstudio.ai.agent.tools.run import _run_outcome
from webstudio.app.events import RunFailed, RunFinished


def _project():
    return SimpleNamespace(
        actions=[
            {"id": "a1", "name": "Open_URL", "url": "https://example.com"},
            {"id": "a2", "name": "Action_Group", "children": [
                {"id": "a3", "name": "Click_Element", "selector": "#go"},
            ]},
            {"id": "a4", "name": "Click_Element", "selector": "#done"},
        ],
        editor_context="project",
        active_subflow_id=None,
        is_running=False,
    )


class TestRunScopeTest(unittest.TestCase):
    def test_no_id_snapshots_the_whole_document(self):
        window = _project()
        prepared = prepare_tool(window, "test_run", {})
        self.assertEqual(prepared["kind"], "run")
        self.assertEqual([item["id"] for item in prepared["actions"]],
                         ["a1", "a2", "a4"])
        self.assertIn("whole project", prepared["summary"])
        # The snapshot is independent of later project edits.
        window.actions[0]["url"] = "changed"
        self.assertEqual(prepared["actions"][0]["url"], "https://example.com")

    def test_an_action_id_runs_just_that_action(self):
        prepared = prepare_tool(_project(), "test_run", {"id": "a4"})
        self.assertEqual([item["id"] for item in prepared["actions"]], ["a4"])
        self.assertIn("Click_Element (a4)", prepared["summary"])

    def test_a_block_id_runs_the_block_with_its_children(self):
        prepared = prepare_tool(_project(), "test_run", {"id": "a2"})
        self.assertEqual([item["id"] for item in prepared["actions"]], ["a2"])
        self.assertEqual(prepared["actions"][0]["children"][0]["id"], "a3")

    def test_a_nested_leaf_action_can_be_probed(self):
        prepared = prepare_tool(_project(), "test_run", {"id": "a3"})
        self.assertEqual([item["id"] for item in prepared["actions"]], ["a3"])

    def test_a_try_block_includes_its_handlers(self):
        window = _project()
        window.actions = [
            {"id": "a1", "name": "Try_Catch", "children": []},
            {"id": "a2", "name": "Catch_Block", "children": []},
            {"id": "a3", "name": "Finally_Block", "children": []},
            {"id": "a4", "name": "Click_Element", "selector": "#x"},
        ]
        prepared = prepare_tool(window, "test_run", {"id": "a1"})
        self.assertEqual([item["id"] for item in prepared["actions"]],
                         ["a1", "a2", "a3"])

    def test_a_handler_cannot_run_without_its_block(self):
        window = _project()
        window.actions = [
            {"id": "a1", "name": "Try_Catch", "children": []},
            {"id": "a2", "name": "Catch_Block", "children": []},
        ]
        with self.assertRaises(ToolError):
            prepare_tool(window, "test_run", {"id": "a2"})

    def test_an_else_cannot_run_alone(self):
        window = _project()
        window.actions = [
            {"id": "a1", "name": "If_Condition", "children": []},
            {"id": "a2", "name": "Else_Block", "children": []},
        ]
        with self.assertRaises(ToolError):
            prepare_tool(window, "test_run", {"id": "a2"})

    def test_a_running_project_is_refused(self):
        window = _project()
        window.is_running = True
        with self.assertRaises(ToolError):
            prepare_tool(window, "test_run", {})

    def test_an_unknown_id_is_reported(self):
        with self.assertRaises(ToolError):
            prepare_tool(_project(), "test_run", {"id": "a99"})

    def test_a_subflow_is_named_in_the_summary(self):
        window = _project()
        window.editor_context = "subflow"
        window.active_subflow_id = "Checkout"
        prepared = prepare_tool(window, "test_run", {})
        self.assertIn("subflow Checkout", prepared["summary"])


class TestRunOutcomeTest(unittest.TestCase):
    def test_a_finished_run_reports_success(self):
        outcome = _run_outcome(RunFinished(
            message="Automation workflow executed successfully!",
            status="success"))
        self.assertTrue(outcome["ok"])
        self.assertEqual(outcome["status"], "success")

    def test_a_stopped_run_is_not_success(self):
        outcome = _run_outcome(RunFinished(
            message="Automation stopped.", stopped=True))
        self.assertFalse(outcome["ok"])
        self.assertEqual(outcome["status"], "stopped")

    def test_a_failed_run_names_the_action(self):
        outcome = _run_outcome(RunFailed(
            message="Execution failed: selector not found",
            failed_action={"id": "a4", "name": "Click_Element"},
            error=RuntimeError("selector not found")))
        self.assertFalse(outcome["ok"])
        self.assertEqual(outcome["failed_action"], "Click_Element (a4)")
        self.assertIn("selector not found", outcome["error"])


class TestRunStartTest(unittest.TestCase):
    def test_execute_starts_the_run_and_returns_a_waiter(self):
        calls = {}

        def start(actions, label="", on_finish=None):
            calls["actions"] = actions
            calls["label"] = label
            on_finish(RunFinished(message="ok", status="success"))
            return True

        window = _project()
        window.start_test_run = start
        prepared = prepare_tool(window, "test_run", {"id": "a4"})
        outcome = execute_tool(window, prepared)
        self.assertTrue(outcome["ok"])
        waiter = outcome["await_run"]
        self.assertTrue(waiter.event.is_set())
        self.assertTrue(waiter.result["ok"])
        self.assertEqual([item["id"] for item in calls["actions"]], ["a4"])

    def test_a_window_without_test_runs_fails_cleanly(self):
        outcome = execute_tool(
            _project(), prepare_tool(_project(), "test_run", {}))
        self.assertFalse(outcome["ok"])
        self.assertIn("not available", outcome["content"])


class _WaitHost:
    def __init__(self):
        self.status = None
        self.content = ""
        self.stopped = False

    def _ai_call_main(self, callback):
        return callback()

    def _ai_set_tool_status(self, message, status, content=None):
        self.status = status
        if content is not None:
            self.content = content

    def _ai_start_model_wait_status(self, reset=False):
        pass

    def _ai_stop_test_run(self):
        self.stopped = True

    def _ai_set_tool_status_cancelled(self):
        pass


class DeferredWaitTest(unittest.TestCase):
    def _waiter(self, result, done=True):
        from webstudio.ai.agent.tools.run import TestRunWaiter

        waiter = TestRunWaiter()
        waiter.result = result
        if done:
            waiter.event.set()
        return waiter

    def _host(self):
        from webstudio.ai.ui.tool_runner import AIToolRunnerMixin

        class Host(_WaitHost, AIToolRunnerMixin):
            def _ai_call_main(self, callback):
                return callback()

        return Host()

    def test_a_finished_run_becomes_a_tool_result(self):
        host = self._host()
        waiter = self._waiter({
            "ok": True, "status": "success", "message": "It worked.",
            "failed_action": "", "error": "",
        })
        outcome = host._ai_wait_for_test_run({}, waiter, None, None)
        self.assertTrue(outcome["ok"])
        self.assertIn("succeeded", outcome["content"])
        self.assertEqual(host.status, "done")

    def test_a_failed_run_reports_the_failure(self):
        host = self._host()
        waiter = self._waiter({
            "ok": False, "status": "failed", "message": "It broke.",
            "failed_action": "Click_Element (a4)", "error": "not found",
        })
        outcome = host._ai_wait_for_test_run({}, waiter, None, None)
        self.assertFalse(outcome["ok"])
        self.assertIn("Click_Element (a4)", outcome["content"])
        self.assertEqual(host.status, "error")

    def test_cancelling_the_answer_stops_the_run(self):
        from webstudio.ai.agent import loop as agent_module

        host = self._host()
        waiter = self._waiter({}, done=False)
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(agent_module.AgentCancelled):
            host._ai_wait_for_test_run({}, waiter, None, cancel)
        self.assertTrue(host.stopped)


class RunnerScopeTest(unittest.TestCase):
    def _host(self):
        import queue

        from webstudio.ui.shell.runner import WindowRunnerMixin

        class Host(WindowRunnerMixin):
            def __init__(self):
                self.actions = [
                    {"id": "a1", "name": "Comment", "text": "first"},
                    {"id": "a2", "name": "Comment", "text": "second"},
                ]
                self.variables = {}
                self.runtime_variables = {}
                self.ui_queue = queue.Queue()
                self.active_driver = None
                self.active_process = None
                self.stop_requested = False
                self.run_id = "run"
                self.run_journal = None
                self.run_report = None
                self._last_notified_vars = None
                self.state_file_path = ""
                self.reports = []

            def check_pause_and_stop(self):
                return self.stop_requested

            def _force_stop_active_work(self):
                pass

            def _quit_driver_once(self, *args):
                pass

            def _finish_run_report(self, status, message, error=None):
                self.reports.append(status)

            def _capture_failure_artifacts(self, driver):
                pass

            def _run_report_fields(self):
                return "", 0.0, ""

        return Host()

    def _drain(self, host):
        events = []
        while True:
            try:
                events.append(host.ui_queue.get_nowait())
            except Exception:
                return events

    def test_the_worker_runs_only_the_overridden_actions(self):
        from webstudio.app.events import ActionStarted, RunStarted

        host = self._host()
        host.worker_thread_func(
            {}, actions_override=[host.actions[1]])
        events = self._drain(host)
        started = [event for event in events if isinstance(event, RunStarted)]
        self.assertEqual(len(started), 1)
        self.assertEqual(started[0].action_count, 1)
        ran = [event.action.get("id") for event in events
               if isinstance(event, ActionStarted)]
        self.assertEqual(ran, ["a2"])

    def test_a_failure_names_the_scoped_action(self):
        from webstudio.app.events import RunFailed

        host = self._host()
        bad = {"id": "b1", "name": "Set_Variable", "assignment": "broken"}
        host.worker_thread_func({}, actions_override=[bad])
        events = self._drain(host)
        failed = [event for event in events if isinstance(event, RunFailed)]
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0].failed_action.get("id"), "b1")

    def test_start_test_run_uses_the_scoped_path(self):
        host = self._host()
        with mock.patch.object(host, "_begin_new_run") as begin:
            self.assertTrue(host.start_test_run([host.actions[1]], "probe"))
        begin.assert_called_once()
        _args, kwargs = begin.call_args
        self.assertEqual(kwargs["test_scope"], [host.actions[1]])
        self.assertEqual(kwargs["test_label"], "probe")

    def test_start_test_run_refuses_a_running_bar(self):
        host = self._host()
        host.is_running = True
        self.assertFalse(host.start_test_run([host.actions[1]]))

    def test_stop_does_not_touch_a_run_it_no_longer_owns(self):
        host = self._host()
        host.is_running = True
        host._test_run_on_finish = None
        with mock.patch.object(host, "on_play_stop_clicked") as stop:
            self.assertFalse(host.stop_test_run())
        stop.assert_not_called()

    def test_a_finished_test_run_reports_and_returns_to_editing(self):
        from webstudio.app.events import RunFinished

        host = self._host()
        seen = []
        host._test_run_on_finish = seen.append
        exits = []
        host._exit_run_mode = exits.append
        host._notify_test_run_finished(
            RunFinished(message="done", status="success"))
        self.assertEqual(len(seen), 1)
        self.assertEqual(exits, ["Test run finished. Back to editing."])
        self.assertIsNone(host._test_run_on_finish)

    def test_a_stopped_test_run_does_not_exit_again(self):
        from webstudio.app.events import RunFinished

        host = self._host()
        seen = []
        host._test_run_on_finish = seen.append
        exits = []
        host._exit_run_mode = exits.append
        host._notify_test_run_finished(
            RunFinished(message="stopped", stopped=True))
        self.assertEqual(len(seen), 1)
        self.assertEqual(exits, [])


if __name__ == "__main__":
    unittest.main()
