# -*- coding: utf-8 -*-
"""A failed run stays recoverable instead of dropping to edit mode."""

import queue
import threading
import unittest

from webstudio.actions.registry import new_action
from webstudio.actions.runtime.execution.errors import ActionError
from webstudio.app.events import RunFailed, RunFinished, VariablesUpdated
try:
    from webstudio.ui.shell.report import WindowReportMixin
    from webstudio.ui.shell.runner import WindowRunnerMixin
except Exception as exc:  # pragma: no cover - depends on the GTK install
    raise unittest.SkipTest(f"GTK is unavailable: {exc}") from exc


def make(name, **settings):
    action = new_action(name)
    action.update(settings)
    return action


class FakeRunner(WindowRunnerMixin, WindowReportMixin):
    def __init__(self, actions, variables):
        self.actions = actions
        self.variables = dict(variables)
        self.runtime_variables = {}
        self.project_inputs = []
        self.ui_queue = queue.Queue()
        self.active_driver = None
        self.active_process = None
        self.stop_requested = False
        self.is_paused = False
        self.pause_cond = threading.Condition()
        self.skipped_count = 0
        self.quit_drivers = []
        self.run_failed_pending = False
        self.failed_run_index = None
        self.failed_run_action = None
        self.failed_run_snapshot = None
        self.failed_run_error = None


    def _quit_driver_once(self, driver=None):
        self.quit_drivers.append(driver)


class QueueOnlyRunner(FakeRunner):
    """Minimal runner for exercising the UI event drain."""

    def __init__(self):
        super().__init__([], {})
        self.rebuilt_vars = 0

    def _finish_run_success(self, message):
        self.is_running = False

    def rebuild_var_list(self):
        self.rebuilt_vars += 1


def drain(queue_):
    events = []
    while True:
        try:
            events.append(queue_.get_nowait())
        except queue.Empty:
            return events


class RunRecoveryTest(unittest.TestCase):
    def test_finishing_a_run_keeps_a_pending_variable_rebuild(self):
        runner = QueueOnlyRunner()
        runner.ui_queue.put(VariablesUpdated({"last": "value"}))
        runner.ui_queue.put(RunFinished("done"))

        runner.process_ui_queue()

        self.assertEqual(runner.runtime_snapshot, {"last": "value"})
        self.assertEqual(runner.rebuilt_vars, 1)

    def test_success_publishes_the_final_snapshot_before_finishing(self):
        actions = [make("Set_Variable", assignment="last = value")]
        runner = FakeRunner(actions, {})
        runner.worker_thread_func({})

        events = drain(runner.ui_queue)
        updates = [i for i, event in enumerate(events)
                   if isinstance(event, VariablesUpdated)]
        finished = [i for i, event in enumerate(events)
                    if isinstance(event, RunFinished)]
        self.assertEqual(len(finished), 1)
        self.assertEqual(events[updates[-1]].snapshot, {"last": "value"})
        self.assertLess(updates[-1], finished[0])

    def test_a_failure_reports_the_action_and_the_snapshot_before_it(self):
        actions = [
            make("Set_Variable", assignment="step = one"),
            make("Assert_Value", expression="false", message="boom"),
            make("Set_Variable", assignment="after = yes"),
        ]
        runner = FakeRunner(actions, {"n": 1})
        runner.worker_thread_func({"n": 1})

        events = drain(runner.ui_queue)
        failures = [event for event in events if isinstance(event, RunFailed)]
        self.assertEqual(len(failures), 1)
        failure = failures[0]
        self.assertEqual(failure.failed_index, 1)
        self.assertIs(failure.failed_action, actions[1])
        self.assertEqual(failure.snapshot, {"n": 1, "step": "one"})
        self.assertIsInstance(failure.error, ActionError)
        self.assertIn("Execution failed", failure.message)
        self.assertFalse(any(isinstance(event, RunFinished) for event in events))
        self.assertEqual(runner.runtime_variables["step"], "one")
        self.assertNotIn("after", runner.runtime_variables)

    def test_skipping_runs_the_finally_and_the_remaining_actions(self):
        actions = [
            make("Try_Catch", children=[
                make("Set_Variable", assignment="body = yes"),
            ]),
            make("Catch_Block", children=[
                make("Set_Variable", assignment="caught = yes"),
            ]),
            make("Finally_Block", children=[
                make("Set_Variable", assignment="finished = yes"),
            ]),
            make("Set_Variable", assignment="after = yes"),
        ]
        runner = FakeRunner(actions, {})
        runner.skipped_count = 1
        runner.worker_thread_func(
            {}, start_index=1, apply_defaults=False,
            skip_index=0, skip_error=ActionError("boom"))

        events = drain(runner.ui_queue)
        finished = [event for event in events if isinstance(event, RunFinished)]
        self.assertEqual(len(finished), 1)
        self.assertIn("1 action skipped", finished[0].message)
        self.assertEqual(runner.runtime_variables["finished"], "yes")
        self.assertEqual(runner.runtime_variables["after"], "yes")
        self.assertNotIn("body", runner.runtime_variables)
        self.assertNotIn("caught", runner.runtime_variables)

    def test_stopping_a_failed_run_asks_the_window_to_leave_run_mode(self):
        runner = FakeRunner([], {})
        runner.runtime_variables = {"partial": "yes"}
        runner.stop_requested = False
        runner._stop_failed_run()

        events = drain(runner.ui_queue)
        finished = [event for event in events if isinstance(event, RunFinished)]
        self.assertEqual(len(finished), 1)
        self.assertTrue(finished[0].stopped)
        self.assertIn("Runtime state reset", finished[0].message)
        self.assertFalse(runner.run_failed_pending)
        self.assertTrue(runner.stop_requested)

    def test_a_retry_resumes_at_the_failed_action(self):
        actions = [
            make("Set_Variable", assignment="first = yes"),
            make("Set_Variable", assignment="second = yes"),
        ]
        runner = FakeRunner(actions, {})
        runner.worker_thread_func(
            {}, start_index=1, apply_defaults=False, reuse_driver=True)
        events = drain(runner.ui_queue)
        finished = [event for event in events if isinstance(event, RunFinished)]
        self.assertEqual(len(finished), 1)
        self.assertEqual(runner.runtime_variables, {"second": "yes"})
        self.assertNotIn("first", runner.runtime_variables)


if __name__ == "__main__":
    unittest.main()
