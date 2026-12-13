# -*- coding: utf-8 -*-
"""Tests for the AI test-run tool and its deferred result hand-off."""

import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from isoxya.ai.agent.tools.commands import _missing_required_note
from isoxya.ai.agent.tools.common import ToolError
from isoxya.ai.agent.tools.registry import execute_tool, prepare_tool
from isoxya.ai.agent.tools.run import _run_outcome
from isoxya.app.events import RunFailed, RunFinished
from tests.support import REPO_ROOT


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


def _run_request(prepared):
    return prepared["commands"][0]["run_request"]


class TestRunScopeTest(unittest.TestCase):
    def test_no_id_snapshots_the_whole_document(self):
        window = _project()
        prepared = prepare_tool(
            window, "run_command", {"commands": ["run\\document"]})
        self.assertEqual(prepared["kind"], "do")
        request = _run_request(prepared)
        self.assertEqual([item["id"] for item in request["actions"]],
                         ["a1", "a2", "a4"])
        self.assertIn("whole project", request["summary"])
        # The snapshot is independent of later project edits.
        window.actions[0]["url"] = "changed"
        self.assertEqual(request["actions"][0]["url"],
                         "https://example.com")

    def test_an_action_id_runs_just_that_action(self):
        prepared = prepare_tool(
            _project(), "run_command",
            {"commands": ["run\\action\\a4"]})
        request = _run_request(prepared)
        self.assertEqual([item["id"] for item in request["actions"]], ["a4"])
        self.assertIn("Click_Element (a4)", request["summary"])

    def test_a_transient_action_keeps_its_canonical_selector(self):
        prepared = prepare_tool(
            _project(), "run_command",
            {"commands": [
                r"actions\execute\Press_Element\locator_value=#submit"]})
        self.assertEqual(prepared["commands"][0]["selector"], "#submit")

    def test_a_block_id_runs_the_block_with_its_children(self):
        prepared = prepare_tool(
            _project(), "run_command",
            {"commands": ["run\\action\\a2"]})
        request = _run_request(prepared)
        self.assertEqual([item["id"] for item in request["actions"]], ["a2"])
        self.assertEqual(request["actions"][0]["children"][0]["id"], "a3")

    def test_a_nested_leaf_action_can_be_probed(self):
        prepared = prepare_tool(
            _project(), "run_command",
            {"commands": ["run\\action\\a3"]})
        request = _run_request(prepared)
        self.assertEqual([item["id"] for item in request["actions"]], ["a3"])

    def test_a_try_block_includes_its_handlers(self):
        window = _project()
        window.actions = [
            {"id": "a1", "name": "Try_Catch", "children": []},
            {"id": "a2", "name": "Catch_Block", "children": []},
            {"id": "a3", "name": "Finally_Block", "children": []},
            {"id": "a4", "name": "Click_Element", "selector": "#x"},
        ]
        prepared = prepare_tool(
            window, "run_command",
            {"commands": ["run\\action\\a1"]})
        request = _run_request(prepared)
        self.assertEqual([item["id"] for item in request["actions"]],
                         ["a1", "a2", "a3"])

    def test_a_handler_cannot_run_without_its_block(self):
        window = _project()
        window.actions = [
            {"id": "a1", "name": "Try_Catch", "children": []},
            {"id": "a2", "name": "Catch_Block", "children": []},
        ]
        with self.assertRaises(ToolError):
            prepare_tool(
                window, "run_command",
                {"commands": ["run\\action\\a2"]})

    def test_an_else_cannot_run_alone(self):
        window = _project()
        window.actions = [
            {"id": "a1", "name": "If_Condition", "children": []},
            {"id": "a2", "name": "Else_Block", "children": []},
        ]
        with self.assertRaises(ToolError):
            prepare_tool(
                window, "run_command",
                {"commands": ["run\\action\\a2"]})

    def test_a_running_project_is_refused(self):
        window = _project()
        window.is_running = True
        with self.assertRaises(ToolError):
            prepare_tool(
                window, "run_command", {"commands": ["run\\document"]})

    def test_an_unknown_id_is_reported(self):
        with self.assertRaises(ToolError):
            prepare_tool(
                _project(), "run_command",
                {"commands": ["run\\action\\a99"]})

    def test_a_subflow_is_named_in_the_summary(self):
        window = _project()
        window.editor_context = "subflow"
        window.active_subflow_id = "Checkout"
        prepared = prepare_tool(
            window, "run_command", {"commands": ["run\\document"]})
        self.assertIn("subflow Checkout", _run_request(prepared)["summary"])

    def test_a_shell_action_is_denied_by_default(self):
        window = _project()
        window.actions = [
            {"id": "s1", "name": "Run_Shell_Command_Script",
             "command": "echo hello"},
        ]
        with self.assertRaises(ToolError) as raised:
            prepare_tool(
                window, "run_command", {"commands": ["run\\document"]})
        self.assertIn("shell", str(raised.exception))
        self.assertIn("ai_allow_shell", str(raised.exception))

    def test_enabling_shell_allows_the_run_to_continue(self):
        window = _project()
        window.ai_config = {"ai_allow_shell": True}
        window.actions = [
            {"id": "s1", "name": "Run_Shell_Command_Script",
             "command": "echo hello"},
        ]
        prepared = prepare_tool(
            window, "run_command", {"commands": ["run\\document"]})
        self.assertEqual(prepared["kind"], "do")

    def test_a_dangerous_nested_child_denies_the_whole_run(self):
        window = _project()
        window.actions = [
            {"id": "g1", "name": "Action_Group", "children": [
                {"id": "s1", "name": "Run_Python_Code",
                 "code": "print('hello')"},
            ]},
        ]
        with self.assertRaises(ToolError) as raised:
            prepare_tool(
                window, "run_command", {"commands": ["run\\document"]})
        self.assertIn("code", str(raised.exception))

    def test_a_subflow_body_is_checked_before_the_run_starts(self):
        window = _project()
        window.subflows = [{
            "id": "sub1",
            "name": "Dangerous helper",
            "actions": [
                {"id": "s1", "name": "Run_Shell_Command_Script",
                 "command": "echo hello"},
            ],
        }]
        window.actions = [
            {"id": "c1", "name": "Call_Subflow", "subflow": "sub1"},
        ]
        with self.assertRaises(ToolError) as raised:
            prepare_tool(
                window, "run_command", {"commands": ["run\\document"]})
        self.assertIn("shell", str(raised.exception))


class TestCapabilityPolicyIntegrationTest(unittest.TestCase):
    """The prepare path enforces capabilities for both saved and transient runs."""

    def _window(self, config=None):
        window = _project()
        if config is not None:
            window.ai_config = config
        return window

    def _prepare(self, window, line):
        return prepare_tool(
            window, "run_command", {"commands": [line]})

    def test_an_unfinished_card_is_allowed_and_gets_a_note(self):
        window = _project()
        prepared = prepare_tool(
            window, "run_command",
            {"commands": [r"actions\add\API_Call"]})
        self.assertEqual(prepared["kind"], "write")
        note = _missing_required_note(
            window, "actions/add", ["API_Call"])
        self.assertIn("missing required setting(s): url", note)
        self.assertIn('id="actions\\edit"', note)

    def test_agent_mode_rejects_writes_and_allows_runs(self):
        write = prepare_tool(
            self._window(), "run_command",
            {"commands": [r"actions\add\Open_URL\url=https://example.test"]})
        self.assertEqual(write["kind"], "write")
        self.assertFalse(write.get("agent_allowed", False))
        run = prepare_tool(
            self._window(), "run_command",
            {"commands": [r"run\action\a4"]})
        self.assertEqual(run["kind"], "do")
        self.assertTrue(run["agent_allowed"])
        mixed = prepare_tool(
            self._window(), "run_command", {"commands": [
                r"actions\add\Open_URL\url=https://example.test",
                r"run\action\a4",
            ]})
        self.assertEqual(mixed["kind"], "do")
        self.assertFalse(mixed.get("agent_allowed", False))

    def test_agent_mode_denial_covers_every_dangerous_capability(self):
        cases = (
            ("shell", r"actions\execute\Run_Shell_Command_Script"
                      r"\command=echo hello"),
            ("code", r"actions\execute\Run_Python_Code"
                     r"\code=print(1)"),
            ("network", r"actions\execute\API_Call"
                        r"\url=https://example.test"),
            ("filesystem_write", r"actions\execute\Write_Text_File"
                                 r"\path=/tmp/x\content=hello"),
            ("javascript", r"actions\execute\Execute_JavaScript"
                           r"\script=return 1"),
        )
        for capability, line in cases:
            with self.subTest(capability=capability):
                with self.assertRaises(ToolError) as raised:
                    self._prepare(self._window(), line)
                self.assertIn(capability, str(raised.exception))
                self.assertIn("AI Settings", str(raised.exception))

    def test_credentials_are_denied_separately_from_network(self):
        window = self._window({"ai_allow_api": True})
        with self.assertRaises(ToolError) as raised:
            self._prepare(
                window,
                r"actions\execute\API_Call\url=https://example.test"
                r"\token=@session_token")
        message = str(raised.exception)
        self.assertIn("credentials", message)
        self.assertNotIn("network", message)
        self.assertIn("ai_allow_credentials", message)

    def test_a_shell_child_inside_a_block_denies_the_run(self):
        window = self._window()
        window.actions = [{
            "id": "g1", "name": "Action_Group", "children": [
                {"id": "s1", "name": "Run_Shell_Command_Script",
                 "command": "echo hello"},
            ],
        }]
        with self.assertRaises(ToolError) as raised:
            self._prepare(window, r"run\document")
        self.assertIn("shell", str(raised.exception))

    def test_a_subflow_with_an_api_call_denies_the_run(self):
        window = self._window()
        window.subflows = [{
            "id": "sub1", "name": "Fetch", "actions": [
                {"id": "n1", "name": "API_Call",
                 "url": "https://example.test"},
            ],
        }]
        window.actions = [{
            "id": "c1", "name": "Call_Subflow", "subflow": "sub1",
        }]
        with self.assertRaises(ToolError) as raised:
            self._prepare(window, r"run\document")
        self.assertIn("network", str(raised.exception))

    def test_a_transient_javascript_action_is_denied(self):
        with self.assertRaises(ToolError) as raised:
            self._prepare(
                self._window(),
                r"actions\execute\Execute_JavaScript\script=return 1")
        self.assertIn("javascript", str(raised.exception))
        self.assertIn("ai_allow_javascript", str(raised.exception))

    def test_a_document_with_python_code_is_denied(self):
        window = self._window()
        window.actions = [{
            "id": "p1", "name": "Run_Python_Code", "code": "print(1)",
        }]
        with self.assertRaises(ToolError) as raised:
            self._prepare(window, r"run\document")
        self.assertIn("code", str(raised.exception))
        self.assertIn("ai_allow_python", str(raised.exception))


class TestCommandErrorsTest(unittest.TestCase):
    def test_an_unknown_command_names_the_nearest_command_and_help(self):
        with self.assertRaises(ToolError) as raised:
            prepare_tool(
                _project(), "run_command",
                {"commands": [r"actions\ad\Open_URL"]})
        message = str(raised.exception)
        self.assertIn(r'Did you mean "actions\add"', message)
        self.assertIn("Call help", message)

    def test_missing_required_values_show_the_ordered_steps(self):
        with self.assertRaises(ToolError) as raised:
            prepare_tool(
                _project(), "run_command",
                {"commands": [r"actions\delete"]})
        message = str(raised.exception)
        self.assertIn("Steps:", message)
        self.assertIn("1. Action id to delete (required)", message)
        self.assertIn("Next: Call help", message)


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
            error=RuntimeError("selector not found"), run_id="run-7"))
        self.assertFalse(outcome["ok"])
        self.assertEqual(outcome["failed_action"], "Click_Element (a4)")
        self.assertIn("selector not found", outcome["error"])
        self.assertEqual(outcome["run_id"], "run-7")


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
        prepared = prepare_tool(
            window, "run_command", {"commands": ["run\\action\\a4"]})
        outcome = execute_tool(window, prepared)
        self.assertTrue(outcome["ok"])
        waiter = outcome["await_run"]
        self.assertTrue(waiter.event.is_set())
        self.assertTrue(waiter.result["ok"])
        self.assertEqual([item["id"] for item in calls["actions"]], ["a4"])

    def test_execute_prefers_the_shared_editor_run_entry_point(self):
        calls = {}

        def start(request, on_finish=None):
            calls["request"] = request
            on_finish(RunFinished(message="ok", status="success"))
            return True

        window = _project()
        window.start_run_request = start
        prepared = prepare_tool(
            window, "run_command", {"commands": ["run\\document"]})
        outcome = execute_tool(window, prepared)
        self.assertTrue(outcome["ok"])
        self.assertEqual(calls["request"]["scope"], "document")
        self.assertTrue(outcome["await_run"].result["ok"])

    def test_a_window_without_test_runs_fails_cleanly(self):
        window = _project()
        prepared = prepare_tool(
            window, "run_command", {"commands": ["run\\document"]})
        outcome = execute_tool(window, prepared)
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
        from isoxya.ai.agent.tools.run import TestRunWaiter

        waiter = TestRunWaiter()
        waiter.result = result
        if done:
            waiter.event.set()
        return waiter

    def _host(self):
        from isoxya.ui.ai.tool_runner import AIToolRunnerMixin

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
        self.assertIn("run_log", outcome["content"])
        self.assertEqual(host.status, "error")

    def test_cancelling_the_answer_stops_the_run(self):
        from isoxya.ai.agent import loop as agent_module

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

        try:
            from isoxya.ui.shell.runner import WindowRunnerMixin
        except Exception as exc:  # GTK is not available in a headless run
            self.skipTest(f"GTK UI unavailable: {exc}")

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
        from isoxya.app.events import ActionStarted, RunStarted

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
        from isoxya.app.events import RunFailed

        host = self._host()
        bad = {"id": "b1", "name": "Set_Variable", "assignment": "broken"}
        host.worker_thread_func({}, actions_override=[bad])
        events = self._drain(host)
        failed = [event for event in events if isinstance(event, RunFailed)]
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0].failed_action.get("id"), "b1")

    def _request_host(self, journal=None):
        try:
            from isoxya.ui.shell.runner import WindowRunnerMixin
        except Exception as exc:  # GTK is not available in a headless run
            self.skipTest(f"GTK UI unavailable: {exc}")

        host = SimpleNamespace(
            is_running=False,
            has_unsaved_changes=False,
            toast_overlay=SimpleNamespace(add_toast=lambda _toast: None),
            _run_problems=lambda _actions: [],
            _begin_new_run=mock.Mock(),
            _present_resume_dialog=mock.Mock(),
            _resumable_journal=lambda: journal,
            save_app_state=lambda: True,
        )
        host.start_run_request = lambda request, on_finish=None: (
            WindowRunnerMixin.start_run_request(
                host, request, on_finish=on_finish))
        return host

    def test_a_scoped_request_enters_run_mode_with_a_journal(self):
        host = self._request_host()
        callback = object()
        actions = [{"id": "a4", "name": "Comment", "text": "note"}]
        self.assertTrue(host.start_run_request(
            {"actions": actions, "scope": "saved", "summary": "a4"},
            on_finish=callback))
        _args, kwargs = host._begin_new_run.call_args
        self.assertEqual(kwargs["test_scope"], actions)
        self.assertEqual(kwargs["test_label"], "a4")
        self.assertTrue(kwargs["scoped"])
        self.assertFalse(kwargs["durable_journal"])
        self.assertTrue(kwargs["reuse_driver"])
        self.assertIs(kwargs["on_finish"], callback)

    def test_a_document_request_takes_the_run_button_path(self):
        host = self._request_host()
        actions = [{"id": "a1", "name": "Comment", "text": "first"}]
        self.assertTrue(host.start_run_request(
            {"actions": actions, "scope": "document", "summary": "project"}))
        _args, kwargs = host._begin_new_run.call_args
        self.assertFalse(kwargs["scoped"])
        self.assertTrue(kwargs["durable_journal"])
        self.assertFalse(kwargs["reuse_driver"])

    def test_a_second_resume_prompt_does_not_leave_the_ai_waiting(self):
        host = self._request_host(journal=object())
        host._present_resume_dialog = mock.Mock(return_value=False)
        actions = [{"id": "a1", "name": "Comment", "text": "first"}]
        self.assertFalse(host.start_run_request(
            {"actions": actions, "scope": "document"}))
        host._begin_new_run.assert_not_called()

    def test_a_document_request_offers_the_resume_dialog(self):
        journal = object()
        host = self._request_host(journal=journal)
        callback = object()
        actions = [{"id": "a1", "name": "Comment", "text": "first"}]
        self.assertTrue(host.start_run_request(
            {"actions": actions, "scope": "document"},
            on_finish=callback))
        host._present_resume_dialog.assert_called_once_with(
            journal, on_finish=callback)
        host._begin_new_run.assert_not_called()

    def test_the_run_button_uses_the_run_document_command(self):
        from isoxya.command_engine.outcomes import CommandOutcome
        try:
            from isoxya.ui.shell.runner import WindowRunnerMixin
        except Exception as exc:  # GTK is not available in a headless run
            self.skipTest(f"GTK UI unavailable: {exc}")

        host = SimpleNamespace(
            run_complete=False,
            start_run_request=mock.Mock(return_value=True),
        )
        request = {"actions": [{"id": "a1"}], "scope": "document"}
        with mock.patch(
                "isoxya.app.session.command_target",
                return_value=object()), mock.patch(
                "isoxya.command_engine.engine.carry_out",
                return_value=CommandOutcome("run", request)) as carry:
            self.assertTrue(
                WindowRunnerMixin._start_run(host))
        carry.assert_called_once()
        self.assertEqual(carry.call_args.args[1], "run\\document")
        host.start_run_request.assert_called_once_with(request)

    def test_a_scoped_run_reuses_the_attached_browser(self):
        source = (REPO_ROOT / "isoxya" / "ui" / "shell" /
                  "runner.py").read_text(encoding="utf-8")
        self.assertIn("reuse_driver=bool(reuse_driver)", source)
        self.assertIn("if not keep_browser:", source)

    def test_an_automatic_restart_keeps_a_scoped_run_scoped(self):
        try:
            from isoxya.ui.shell.run_success import WindowSuccessMixin
        except Exception as exc:  # GTK is not available in a headless run
            self.skipTest(f"GTK UI unavailable: {exc}")
        host = self._host()
        host._begin_new_run = mock.Mock()
        host._run_scoped = True
        host._run_scope_actions = [host.actions[1]]
        host._test_run_label = "a2"
        self.assertTrue(WindowSuccessMixin._restart_run(
            host, keep_restart_budget=True))
        kwargs = host._begin_new_run.call_args.kwargs
        self.assertEqual(kwargs["test_scope"], [host.actions[1]])
        self.assertEqual(kwargs["test_label"], "a2")
        self.assertTrue(kwargs["scoped"])
        self.assertFalse(kwargs["durable_journal"])
        self.assertTrue(kwargs["reuse_driver"])

    def test_an_automatic_restart_runs_the_document_again(self):
        try:
            from isoxya.ui.shell.run_success import WindowSuccessMixin
        except Exception as exc:  # GTK is not available in a headless run
            self.skipTest(f"GTK UI unavailable: {exc}")
        host = self._host()
        host._begin_new_run = mock.Mock()
        host._run_scoped = False
        host._run_scope_actions = list(host.actions)
        self.assertTrue(WindowSuccessMixin._restart_run(host))
        kwargs = host._begin_new_run.call_args.kwargs
        self.assertNotIn("test_scope", kwargs)
        self.assertNotIn("scoped", kwargs)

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

    def test_the_command_stop_entry_point_stops_a_user_run_too(self):
        host = self._host()
        host.is_running = True
        host.on_play_stop_clicked = mock.Mock()
        self.assertTrue(host.stop_run_from_command())
        host.on_play_stop_clicked.assert_called_once_with(None)

    def test_stop_does_not_touch_a_run_it_no_longer_owns(self):
        host = self._host()
        host.is_running = True
        host._test_run_on_finish = None
        with mock.patch.object(host, "on_play_stop_clicked") as stop:
            self.assertFalse(host.stop_test_run())
        stop.assert_not_called()

    def test_a_finished_test_run_reports_and_returns_to_editing(self):
        from isoxya.app.events import RunFinished

        host = self._host()
        seen = []
        host._test_run_on_finish = seen.append
        exits = []
        host._exit_run_mode = lambda message, **kwargs: exits.append(
            (message, kwargs))
        host._notify_test_run_finished(
            RunFinished(message="done", status="success"))
        self.assertEqual(len(seen), 1)
        self.assertEqual(exits, [(
            "Test run finished. Back to editing.",
            {"keep_browser": True, "preserve_journal": True})])
        self.assertIsNone(host._test_run_on_finish)

    def test_the_bar_returns_to_editing_before_the_assistant_wakes(self):
        from isoxya.app.events import RunFinished

        host = self._host()
        order = []
        host._exit_run_mode = lambda *_args, **_kwargs: order.append("exit")
        host._test_run_on_finish = lambda _event: order.append("assistant")
        host._notify_test_run_finished(
            RunFinished(message="done", status="success"))
        self.assertEqual(order, ["exit", "assistant"])

    def test_a_stopped_test_run_does_not_exit_again(self):
        from isoxya.app.events import RunFinished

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
