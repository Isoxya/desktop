# -*- coding: utf-8 -*-
"""One headless run, without a window or a browser."""

import queue
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from isoxya.app.events import (
    ActionFailed, ActionFinished, ActionStarted, RunFailed, RunFinished,
    RunStarted, StatusUpdate,
)
from isoxya.app.run_outcome import FAILED, STOPPED, SUCCESS
from isoxya.runs import launch, session as session_module
from isoxya.runs.retry import RetryBudget
from isoxya.runs.session import (
    AFTER_FAILURE_ASK, AFTER_FAILURE_END, AFTER_FAILURE_RETRY,
    AFTER_FAILURE_SKIP, PHASE_NEEDS_ATTENTION, PHASE_PAUSED, PHASE_RUNNING,
    PHASE_STARTING, PHASE_STOPPING, RunSession,
)


class FakeHeadless:
    def __init__(self):
        self.ui_queue = queue.Queue()
        self.pause_cond = threading.Condition()
        self.is_paused = False
        self.is_running = False
        self.stop_requested = False
        self.active_driver = None
        self.started = False
        self.stopped = 0
        self.incognito_resets = 0

    def start(self):
        self.started = True

    def stop(self):
        self.stopped += 1

    def reset_incognito_session(self):
        self.incognito_resets += 1

    def enqueue_event(self, event):
        self.ui_queue.put(event)

    def drain_events(self):
        events = []
        while True:
            try:
                events.append(self.ui_queue.get_nowait())
            except queue.Empty:
                return events


def make(actions=None, config=None, **kwargs):
    return RunSession(
        "/tmp/example.isy", "example",
        actions if actions is not None else [{"name": "Go"}, {"name": "Stop"}],
        {"a": 1}, config or {}, headless_factory=FakeHeadless, **kwargs)


class Failure(Exception):
    def __init__(self, text, index=1, snapshot=None):
        super().__init__(text)
        self.top_index = index
        self.pre_snapshot = {"a": 2} if snapshot is None else snapshot


def run_inline(function, *args, **_kwargs):
    function(*args)


def patched(execute=None, skipped=None):
    """Run the worker on this thread with the interpreter replaced."""
    stack = [
        mock.patch.object(session_module, "start_daemon_thread", run_inline),
        mock.patch.object(session_module, "start_driver",
                          lambda headless, driver: driver or "driver"),
        mock.patch.object(session_module, "cleanup_run", lambda run_id: None),
        mock.patch.object(
            session_module, "execute_actions",
            execute or (lambda *a, **k: ("driver", None))),
        mock.patch.object(
            session_module, "execute_skipped_action",
            skipped or (lambda headless, actions, index, *a, **k: (
                "driver", index + 1))),
    ]
    return stack


class SessionCase(unittest.TestCase):
    def patch_worker(self, **kwargs):
        for patcher in patched(**kwargs):
            patcher.start()
            self.addCleanup(patcher.stop)

    def started(self, **kwargs):
        run = make(**kwargs)
        run.prepare()
        return run


class StateTest(SessionCase):
    def test_a_new_session_has_not_started(self):
        run = make()
        self.assertEqual(run.phase, PHASE_STARTING)
        self.assertTrue(run.active)
        self.assertIsNone(run.outcome)
        self.assertEqual(run.elapsed(), 0.0)
        self.assertTrue(run.run_id)

    def test_every_session_has_its_own_run_id(self):
        self.assertNotEqual(make().run_id, make().run_id)

    def test_preparing_builds_the_hidden_browser(self):
        run = make(execution_settings={"run_timeout": 5})
        headless = run.prepare()
        self.assertTrue(headless.started)
        self.assertEqual(headless.run_id, run.run_id)
        self.assertTrue(headless.is_running)
        self.assertEqual(headless.default_webdriver_config,
                         {"run_timeout": 5})
        self.assertTrue(run.in_progress)

    def test_launching_without_a_browser_does_nothing(self):
        self.assertFalse(make().launch())

    def test_events_fill_in_the_status_and_the_journal(self):
        run = make()
        run.apply(RunStarted(run_id="x", action_count=2))
        self.assertEqual(run.entries, [("Run started · 2 actions", "running")])
        run.apply(ActionStarted(index=0, action={"name": "Go"}))
        self.assertEqual(run.status_text, "Running: Go")
        self.assertEqual(run.journal_status, ("running", "Running · Go"))
        run.apply(ActionFinished(index=0, action={"name": "Go"}, status="done"))
        self.assertEqual(run.entries[-1], ("Go — done", "success"))
        run.apply(ActionFailed(index=0, action={"name": "Go"}, error="no"))
        self.assertEqual(run.entries[-1], ("Go failed: no", "failed"))
        self.assertEqual(run.journal_status, ("failed", "Failed"))
        run.apply(StatusUpdate("first line\nsecond"))
        self.assertEqual(run.status_text, "first line")

    def test_one_action_is_not_pluralised(self):
        run = make()
        run.apply(RunStarted(run_id="x", action_count=1))
        self.assertEqual(run.entries[0][0], "Run started · 1 action")

    def test_the_listener_hears_every_event(self):
        run = make()
        heard = []
        run.on_event = lambda session, event: heard.append((session, event))
        event = StatusUpdate("hi")
        run.apply(event)
        self.assertEqual(heard, [(run, event)])

    def test_finishing_sets_the_outcome_and_freezes_the_clock(self):
        run = make()
        run.started_at = 10.0
        run.apply(RunFinished("done", status="success"))
        self.assertEqual(run.outcome, SUCCESS)
        self.assertFalse(run.active)
        self.assertEqual(run.journal_status, ("success", "Success"))
        frozen = run.elapsed()
        self.assertEqual(run.elapsed(now=10**9), frozen)

    def test_the_clock_runs_while_the_run_does(self):
        run = make()
        run.started_at = 100.0
        self.assertEqual(run.elapsed(now=107.5), 7.5)


class WorkerTest(SessionCase):
    def finish(self, run):
        while run.tick():
            pass

    def test_a_good_run_succeeds_and_releases_the_browser(self):
        self.patch_worker()
        run = self.started()
        run._worker(run.actions, run.variables)
        headless = run.headless
        self.finish(run)
        self.assertEqual(run.outcome, SUCCESS)
        self.assertFalse(run.in_progress)
        self.assertEqual(headless.stopped, 1)
        self.assertIsNotNone(run.started_at)
        self.assertEqual(run.entries[0][0], "Run started · 2 actions")
        self.assertEqual(run.entries[-1][1], SUCCESS)

    def test_the_run_is_still_running_until_its_last_event_is_queued(self):
        # A poll that sees the run as over must find its closing event waiting.
        self.patch_worker()
        run = self.started()
        seen = []
        original = run.headless.enqueue_event

        def record(event):
            seen.append((type(event).__name__, run.headless.is_running))
            original(event)

        run.headless.enqueue_event = record
        run._worker(run.actions, run.variables)
        self.assertEqual(seen[-1], ("RunFinished", True))
        self.assertFalse(run.headless.is_running)

    def test_a_failure_event_is_also_queued_before_the_run_is_over(self):
        def boom(*a, **k):
            raise Failure("it broke")

        self.patch_worker(execute=boom)
        run = self.started()
        seen = []
        original = run.headless.enqueue_event
        run.headless.enqueue_event = lambda event: (
            seen.append((type(event).__name__, run.headless.is_running)),
            original(event))
        run._worker(run.actions, run.variables)
        self.assertEqual(seen[-1], ("RunFailed", True))

    def test_the_run_ends_even_if_the_closing_event_cannot_be_queued(self):
        self.patch_worker()
        run = self.started()
        original = run.headless.enqueue_event

        def refuse(event):
            if type(event).__name__ == "RunFinished":
                raise RuntimeError("queue gone")
            original(event)

        run.headless.enqueue_event = refuse
        with self.assertRaises(RuntimeError):
            run._worker(run.actions, run.variables)
        self.assertFalse(run.headless.is_running)

    def test_events_queued_before_the_flag_cleared_are_not_lost(self):
        run = self.started()
        run.headless.enqueue_event(RunFinished("done", status="success"))
        run.headless.is_running = False
        self.assertFalse(run.tick())
        self.assertEqual(run.outcome, SUCCESS)

    def test_a_failure_waits_for_a_decision_and_keeps_the_browser(self):
        def boom(*a, **k):
            raise Failure("it broke")

        self.patch_worker(execute=boom)
        run = self.started()
        run._worker(run.actions, run.variables)
        self.assertFalse(run.tick())
        self.assertTrue(run.failed_pending)
        self.assertEqual(run.failed_index, 1)
        self.assertEqual(run.failed_snapshot, {"a": 2})
        self.assertIsNone(run.outcome)
        self.assertEqual(run.phase, PHASE_NEEDS_ATTENTION)
        self.assertEqual(run.headless.stopped, 0)
        self.assertEqual(run.display_outcome, FAILED)
        self.assertTrue(run.active)

    def test_a_failure_without_a_snapshot_ends_the_run(self):
        def boom(*a, **k):
            raise RuntimeError("plain")

        self.patch_worker(execute=boom)
        run = self.started()
        run._worker(run.actions, run.variables)
        self.finish(run)
        self.assertEqual(run.outcome, FAILED)
        self.assertEqual(run.headless.stopped, 1)
        self.assertFalse(run.failed_pending)

    def test_stopping_is_not_a_failure(self):
        def boom(headless, *a, **k):
            headless.stop_requested = True
            raise RuntimeError("interrupted")

        self.patch_worker(execute=boom)
        run = self.started()
        run._worker(run.actions, run.variables)
        self.finish(run)
        self.assertEqual(run.outcome, STOPPED)

    def test_a_quiet_unwind_after_stop_is_still_a_stop(self):
        def quiet(headless, *a, **k):
            return "driver", None

        self.patch_worker(execute=quiet)
        run = self.started()
        run.request_stop()
        run._worker(run.actions, run.variables)
        self.finish(run)
        self.assertEqual(run.outcome, STOPPED)
        self.assertEqual(run.entries[-1][0], "Automation stopped.")

    def test_a_run_nobody_stopped_is_a_success_even_after_cleanup(self):
        self.patch_worker()
        run = self.started()
        run._worker(run.actions, run.variables)
        self.finish(run)
        self.assertEqual(run.outcome, SUCCESS)

    def test_retrying_resumes_at_the_failed_action_with_the_snapshot(self):
        calls = []

        def execute(headless, actions, variables, **kwargs):
            calls.append((kwargs["start_index"], dict(variables)))
            if len(calls) == 1:
                raise Failure("first", index=1, snapshot={"a": 7})
            return "driver", None

        self.patch_worker(execute=execute)
        run = self.started()
        run._worker(run.actions, run.variables)
        run.tick()
        self.assertTrue(run.begin_recovery(retry=True))
        self.assertEqual(calls[1], (1, {"a": 7}))
        self.finish(run)
        self.assertEqual(run.outcome, SUCCESS)
        self.assertIn(("Retrying the failed action", "running"), run.entries)

    def test_skipping_runs_the_failed_action_as_skipped_and_goes_on(self):
        seen = []

        def execute(headless, actions, variables, **kwargs):
            seen.append(kwargs["start_index"])
            if len(seen) == 1:
                raise Failure("first", index=0)
            return "driver", None

        def skipped(headless, actions, index, variables, driver, error, **k):
            seen.append(("skipped", index, str(error)))
            return "driver", index + 1

        self.patch_worker(execute=execute, skipped=skipped)
        run = self.started()
        run._worker(run.actions, run.variables)
        run.tick()
        self.assertTrue(run.begin_recovery(retry=False))
        self.assertEqual(seen[1], ("skipped", 0, "first"))
        self.assertEqual(seen[2], 1)
        self.finish(run)
        self.assertEqual(run.outcome, SUCCESS)

    def test_recovery_needs_a_failure(self):
        run = self.started()
        self.assertFalse(run.begin_recovery(retry=True))

    def test_an_automatic_retry_starts_the_whole_run_again(self):
        calls = []

        def execute(headless, actions, variables, **kwargs):
            calls.append(kwargs["start_index"])
            if len(calls) == 1:
                raise Failure("first", index=1)
            return "driver", None

        self.patch_worker(execute=execute)
        run = self.started(config={"on_run_end_fail": "retry"})
        run._worker(run.actions, run.variables)
        run.tick()
        budget = run.retry_budget
        self.assertTrue(run.auto_retry_pending)
        self.assertTrue(run.begin_restart())
        self.assertEqual(calls, [0, 0])
        self.assertIs(run.retry_budget, budget)
        self.finish(run)
        self.assertEqual(run.outcome, SUCCESS)

    def test_an_automatic_retry_is_not_a_failure_notice_yet(self):
        from isoxya.runs.notices import milestone

        run = make(config={"on_run_end_fail": "retry"})
        run.failed_index = 1
        run.failed_snapshot = {"x": 1}
        run.failed_pending = True
        run.auto_retry_pending = run._automatic_retry_planned()
        self.assertTrue(run.auto_retry_pending)
        self.assertIsNone(milestone(run))

    def test_a_resumed_run_does_not_restart_the_clock_or_journal(self):
        def execute(headless, actions, variables, **kwargs):
            if kwargs["start_index"] == 0:
                raise Failure("first", index=1)
            return "driver", None

        self.patch_worker(execute=execute)
        run = self.started()
        run._worker(run.actions, run.variables)
        run.tick()
        started = run.started_at
        run.begin_recovery(retry=True)
        self.finish(run)
        self.assertEqual(run.started_at, started)
        starts = [e for e in run.entries if e[0].startswith("Run started")]
        self.assertEqual(len(starts), 1)


class FailureActionTest(unittest.TestCase):
    def failed(self, behavior, retries=None, window=None, **state):
        config = {"on_run_end_fail": behavior}
        if retries is not None:
            config["failure_max_retries"] = retries
        if window is not None:
            config["failure_retry_window"] = window
        run = make(config=config)
        run.failed_index = 2
        run.failed_snapshot = {"x": 1}
        for key, value in state.items():
            setattr(run, key, value)
        return run

    def test_each_project_choice_maps_to_an_action(self):
        self.assertEqual(self.failed("ask").failure_action(),
                         AFTER_FAILURE_ASK)
        self.assertEqual(self.failed("end").failure_action(),
                         AFTER_FAILURE_END)
        self.assertEqual(self.failed("skip").failure_action(),
                         AFTER_FAILURE_SKIP)
        self.assertEqual(self.failed("retry").failure_action(),
                         AFTER_FAILURE_RETRY)

    def test_a_retry_is_automatic_only_once_by_default(self):
        run = self.failed("retry")
        self.assertEqual(run.failure_action(), AFTER_FAILURE_RETRY)
        self.assertEqual(run.failure_action(), AFTER_FAILURE_END)

    def test_the_retry_count_is_configurable(self):
        run = self.failed("retry", retries=3)
        for _ in range(3):
            self.assertEqual(run.failure_action(), AFTER_FAILURE_RETRY)
        self.assertEqual(run.failure_action(), AFTER_FAILURE_END)

    def test_zero_retries_means_unlimited(self):
        run = self.failed("retry", retries=0)
        for _ in range(100):
            self.assertEqual(run.failure_action(), AFTER_FAILURE_RETRY)

    def test_zero_retries_still_obeys_the_window(self):
        now = [100.0]
        run = self.failed("retry", retries=0, window=10)
        run.retry_budget = RetryBudget(0, 10, clock=lambda: now[0])
        self.assertEqual(run.failure_action(), AFTER_FAILURE_RETRY)
        now[0] = 110.0
        self.assertEqual(run.failure_action(), AFTER_FAILURE_END)

    def test_the_retry_window_can_end_the_budget(self):
        now = [100.0]
        run = self.failed("retry", retries=5, window=10)
        run.retry_budget = RetryBudget(5, 10, clock=lambda: now[0])
        self.assertEqual(run.failure_action(), AFTER_FAILURE_RETRY)
        now[0] = 110.0
        self.assertEqual(run.failure_action(), AFTER_FAILURE_END)

    def test_a_timed_out_run_ends(self):
        self.assertEqual(
            self.failed("retry", failed_timed_out=True).failure_action(),
            AFTER_FAILURE_END)

    def test_nothing_to_resume_from_ends(self):
        self.assertEqual(
            self.failed("skip", failed_snapshot=None).failure_action(),
            AFTER_FAILURE_END)


class ControlTest(SessionCase):
    def test_stop_wakes_a_paused_run(self):
        run = self.started()
        run.headless.is_paused = True
        self.assertTrue(run.request_stop())
        self.assertTrue(run.headless.stop_requested)
        self.assertFalse(run.headless.is_paused)
        self.assertEqual(run.phase, PHASE_STOPPING)
        self.assertEqual(run.status_text, "Stopping automation…")

    def test_the_workers_own_cleanup_is_not_a_stop(self):
        run = self.started()
        run.started_at = 1.0
        run.headless.stop_requested = True
        self.assertEqual(run.phase, PHASE_RUNNING)

    def test_stop_without_a_browser_is_refused(self):
        self.assertFalse(make().request_stop())

    def test_pause_toggles_and_the_phase_follows(self):
        run = self.started()
        run.started_at = 1.0
        self.assertEqual(run.phase, PHASE_RUNNING)
        self.assertTrue(run.toggle_pause())
        self.assertEqual(run.phase, PHASE_PAUSED)
        self.assertEqual(run.journal_status, ("running", "Paused"))
        self.assertFalse(run.toggle_pause())
        self.assertEqual(run.phase, PHASE_RUNNING)
        self.assertEqual(run.status_text, "Resumed")

    def test_a_run_that_is_not_working_cannot_be_paused(self):
        run = self.started()
        run.in_progress = False
        self.assertIsNone(run.toggle_pause())
        self.assertIsNone(make().toggle_pause())


class TeardownTest(SessionCase):
    def test_teardown_releases_everything_once_over(self):
        removed = []
        with mock.patch.object(session_module, "cleanup_run", removed.append):
            run = self.started()
            headless = run.headless
            run.failed_pending = True
            run.teardown()
        self.assertTrue(run.torn_down)
        self.assertIsNone(run.headless)
        self.assertEqual(headless.stopped, 1)
        self.assertEqual(headless.incognito_resets, 1)
        self.assertEqual(removed, [run.run_id])
        self.assertFalse(run.active)
        self.assertFalse(run.in_progress)
        self.assertFalse(run.failed_pending)
        self.assertIsNotNone(run.finished_at)

    def test_teardown_survives_a_browser_that_will_not_stop(self):
        run = self.started()
        run.headless.stop = mock.Mock(side_effect=RuntimeError("stuck"))
        run.teardown()
        self.assertTrue(run.torn_down)

    def test_a_session_is_not_launched_after_teardown(self):
        run = self.started()
        run.teardown()
        self.assertFalse(run.launch())


class LaunchTest(unittest.TestCase):
    def test_a_damaged_project_is_refused_with_a_reason(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "bad.isy"
            path.write_text("not a project", encoding="utf-8")
            with self.assertRaises(launch.RunRefused) as raised:
                launch.build_session(str(path))
        self.assertIn("Could not read the project", str(raised.exception))

    def test_a_project_without_actions_is_refused(self):
        state = ([], {}, {}, [])
        with mock.patch.object(launch.project_library, "project_name",
                               lambda path: "Empty"):
            with self.assertRaises(launch.RunRefused) as raised:
                launch.build_session("/tmp/x.isy", loaded_state=state)
        self.assertEqual(str(raised.exception),
                         "'Empty' has no actions to run.")

    def test_a_session_is_built_from_the_loaded_project(self):
        state = ([{"name": "Go"}], {"v": 1}, {"builtin_profile": "Work"}, [])
        with mock.patch.object(launch, "load_app_settings",
                               lambda: {"run_timeout": 30}), \
                mock.patch.object(launch, "run_subflows", lambda path: ["s"]):
            run = launch.build_session(
                "/tmp/x.isy", loaded_state=state)
        self.assertEqual(run.project_path, "/tmp/x.isy")
        self.assertEqual(run.actions, [{"name": "Go"}])
        self.assertEqual(run.variables, {"v": 1})
        self.assertEqual(run.config["builtin_profile"], "Work")
        self.assertEqual(run.subflows, ["s"])
        self.assertIsNotNone(run.deadline)
        self.assertEqual(run.execution_settings, {"run_timeout": 30})

    def test_no_time_budget_means_no_deadline(self):
        state = ([{"name": "Go"}], {}, {}, [])
        with mock.patch.object(launch, "load_app_settings", lambda: {}), \
                mock.patch.object(launch, "run_subflows", lambda path: []):
            run = launch.build_session("/tmp/x.isy", loaded_state=state)
        self.assertIsNone(run.deadline)

    def test_a_real_project_file_is_read(self):
        from isoxya.projects.core import save_app_state
        from isoxya.settings.defaults import (
            DEFAULT_PROJECT_CONFIG, DEFAULT_VARIABLES,
        )

        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "p.isy")
            save_app_state(
                path, [{"id": "a1", "name": "Wait", "seconds": "1"}],
                dict(DEFAULT_VARIABLES), dict(DEFAULT_PROJECT_CONFIG))
            with mock.patch.object(launch, "run_subflows", lambda p: []):
                run = launch.build_session(path)
        self.assertEqual(run.project_name, "p")
        self.assertEqual(len(run.actions), 1)


if __name__ == "__main__":
    unittest.main()
