# -*- coding: utf-8 -*-
"""Several projects running at once, owned by the application."""

import unittest
from pathlib import Path
from unittest import mock

from tests.runs.test_run_session import (
    FakeHeadless, Failure, SessionCase, patched,
)
from isoxya.app.events import RunFinished, UserPrompt
from isoxya.app.run_outcome import FAILED, STOPPED, SUCCESS
from isoxya.runs import registry as registry_module
from isoxya.runs.launch import RunRefused
from isoxya.runs.registry import AlreadyRunning, RunRegistry
from isoxya.runs.session import RunSession


class ManualScheduler:
    """Runs what the registry asks for when the test says so."""

    def __init__(self):
        self.idles = []
        self.timers = {}
        self.cancelled = []
        self._next = 1

    def idle(self, function):
        self.idles.append(function)

    def every(self, milliseconds, function):
        handle = self._next
        self._next += 1
        self.timers[handle] = function
        return handle

    def cancel(self, handle):
        self.cancelled.append(handle)
        self.timers.pop(handle, None)

    def run_idles(self):
        pending, self.idles = self.idles, []
        for function in pending:
            function()

    def fire(self):
        """One timer tick; returns whether the timer wants to carry on."""
        for handle, function in list(self.timers.items()):
            if not function():
                self.timers.pop(handle, None)
        return bool(self.timers)


def builder(config=None):
    def build(path, loaded_state=None):
        return RunSession(
            path, path.rsplit("/", 1)[-1].replace(".isy", ""),
            [{"name": "Go"}, {"name": "Stop"}], {}, config or {},
            headless_factory=FakeHeadless)
    return build


class RegistryCase(SessionCase):
    def make(self, config=None):
        self.scheduler = ManualScheduler()
        self.registry = RunRegistry(self.scheduler, builder(config))
        self.changes = []
        self.registry.subscribe(
            lambda path, session: self.changes.append((path, session)))
        return self.registry

    def drive(self, registry, ticks=3):
        for _ in range(ticks):
            registry.tick()


class StartTest(RegistryCase):
    def test_starting_a_project_prepares_it_and_schedules_the_worker(self):
        registry = self.make()
        session = registry.start("/p/a.isy")
        self.assertTrue(session.headless.started)
        self.assertEqual(len(self.scheduler.idles), 1)
        self.assertTrue(registry.is_active("/p/a.isy"))
        self.assertIs(registry.get("/p/a.isy"), session)
        self.assertEqual(len(self.scheduler.timers), 1)
        self.assertEqual(self.changes[0][0], "/p/a.isy")

    def test_different_projects_run_side_by_side(self):
        registry = self.make()
        first = registry.start("/p/a.isy")
        second = registry.start("/p/b.isy")
        third = registry.start("/p/c.isy")
        self.assertEqual(len(registry.active()), 3)
        self.assertEqual(len({first.run_id, second.run_id, third.run_id}), 3)
        self.assertEqual(len({id(s.headless) for s in registry.active()}), 3)
        # One timer serves them all.
        self.assertEqual(len(self.scheduler.timers), 1)

    def test_the_same_project_is_not_started_twice(self):
        registry = self.make()
        session = registry.start("/p/a.isy")
        with self.assertRaises(AlreadyRunning) as raised:
            registry.start("/p/a.isy")
        self.assertIs(raised.exception.session, session)
        self.assertEqual(str(raised.exception), "'a' is already running.")
        self.assertEqual(len(registry.active()), 1)

    def test_a_trigger_is_recorded_and_explained_in_the_run(self):
        registry = self.make()
        session = registry.start(
            "/p/a.isy", trigger="the hourly schedule")
        self.assertEqual(session.trigger, "the hourly schedule")
        self.assertIn(
            ("Started by the hourly schedule.", "running"),
            session.entries)

    def test_a_project_can_run_again_once_it_has_finished(self):
        registry = self.make()
        first = registry.start("/p/a.isy")
        first.apply(RunFinished("done", status="success"))
        first.in_progress = False
        second = registry.start("/p/a.isy")
        self.assertIsNot(first, second)
        self.assertIs(registry.get("/p/a.isy"), second)

    def test_a_project_that_cannot_run_is_refused_and_not_kept(self):
        def refuse(path, loaded_state=None):
            raise RunRefused("nothing to run")

        registry = RunRegistry(ManualScheduler(), refuse)
        with self.assertRaises(RunRefused):
            registry.start("/p/a.isy")
        self.assertIsNone(registry.get("/p/a.isy"))

    def test_without_a_scheduler_nothing_starts(self):
        registry = RunRegistry(None, builder())
        with self.assertRaises(RuntimeError):
            registry.start("/p/a.isy")
        self.assertIsNone(registry.get("/p/a.isy"))

    def test_the_shared_registry_is_one_object(self):
        with mock.patch.object(RunRegistry, "_shared", None):
            first = RunRegistry.shared(ManualScheduler())
            second = RunRegistry.shared(ManualScheduler())
            self.assertIs(first, second)


class TickTest(RegistryCase):
    def test_a_good_run_is_archived_with_its_result_kept(self):
        self.patch_worker()
        registry = self.make()
        session = registry.start("/p/a.isy")
        self.scheduler.run_idles()
        session._worker(session.actions, session.variables)
        self.assertTrue(registry.active())
        self.assertFalse(self.scheduler.fire())
        self.assertEqual(session.outcome, SUCCESS)
        self.assertTrue(session.torn_down)
        self.assertEqual(registry.active(), [])
        # The run is no longer current, but its timestamp and journal remain.
        self.assertIsNone(registry.get("/p/a.isy"))
        self.assertIs(registry.last_result("/p/a.isy"), session)
        # And the timer stopped by itself.
        self.assertEqual(self.scheduler.timers, {})

    def test_the_timer_keeps_going_while_any_run_is_active(self):
        self.patch_worker()
        registry = self.make()
        quick = registry.start("/p/a.isy")
        slow = registry.start("/p/b.isy")
        quick._worker(quick.actions, quick.variables)
        self.assertTrue(self.scheduler.fire())
        self.assertEqual(quick.outcome, SUCCESS)
        self.assertTrue(slow.active)

    def test_one_failing_run_does_not_disturb_another(self):
        calls = []

        def execute(headless, actions, variables, **kwargs):
            calls.append(headless)
            if len(calls) == 1:
                raise Failure("it broke")
            return "driver", None

        self.patch_worker(execute=execute)
        registry = self.make()
        bad = registry.start("/p/a.isy")
        good = registry.start("/p/b.isy")
        bad._worker(bad.actions, bad.variables)
        good._worker(good.actions, good.variables)
        registry.tick()
        self.assertTrue(bad.failed_pending)
        self.assertTrue(bad.active)
        self.assertEqual(good.outcome, SUCCESS)

    def test_every_change_is_announced_to_listeners(self):
        self.patch_worker()
        registry = self.make()
        session = registry.start("/p/a.isy")
        session._worker(session.actions, session.variables)
        before = len(self.changes)
        registry.tick()
        self.assertGreater(len(self.changes), before)
        self.assertEqual({p for p, _s in self.changes}, {"/p/a.isy"})

    def test_a_broken_listener_does_not_stop_the_others(self):
        registry = self.make()
        registry.subscribe(lambda path, session: 1 / 0)
        seen = []
        registry.subscribe(lambda path, session: seen.append(path))
        registry.start("/p/a.isy")
        self.assertEqual(seen, ["/p/a.isy"])

    def test_unsubscribing_stops_the_calls(self):
        registry = self.make()
        seen = []
        unsubscribe = registry.subscribe(lambda p, s: seen.append(p))
        unsubscribe()
        unsubscribe()
        registry.start("/p/a.isy")
        self.assertEqual(seen, [])

    def test_a_worker_that_vanished_is_reported_not_left_spinning(self):
        registry = self.make()
        session = registry.start("/p/a.isy")
        session.headless.is_running = False
        registry.tick()
        self.assertEqual(session.outcome, FAILED)
        self.assertIn("unexpectedly", session.status_text)
        self.assertTrue(session.torn_down)


class FailureTest(RegistryCase):
    def failing(self, config, then=None, fail_times=1):
        calls = []

        def execute(headless, actions, variables, **kwargs):
            calls.append(kwargs["start_index"])
            if len(calls) <= fail_times:
                raise Failure("it broke", index=1, snapshot={"a": 2})
            return "driver", None

        self.patch_worker(execute=then or execute)
        registry = self.make(config)
        session = registry.start("/p/a.isy")
        session._worker(session.actions, session.variables)
        return registry, session, calls

    def test_asking_leaves_the_run_waiting_with_its_browser(self):
        registry, session, _calls = self.failing({"on_run_end_fail": "ask"})
        registry.tick()
        self.assertTrue(session.failed_pending)
        self.assertTrue(session.active)
        self.assertIsNotNone(session.headless)
        self.assertEqual(registry.active(), [session])
        self.assertIs(registry.get("/p/a.isy"), session)
        self.assertIsNone(registry.last_result("/p/a.isy"))

    def test_ending_archives_the_failure_result(self):
        registry, session, _calls = self.failing({"on_run_end_fail": "end"})
        registry.tick()
        self.assertEqual(session.outcome, FAILED)
        self.assertTrue(session.torn_down)
        self.assertEqual(registry.active(), [])
        self.assertIsNone(registry.get("/p/a.isy"))
        self.assertIs(registry.last_result("/p/a.isy"), session)

    def test_retry_restarts_the_whole_run_once(self):
        registry, session, calls = self.failing({"on_run_end_fail": "retry"})
        registry.tick()
        self.assertEqual(calls, [0, 0])
        registry.tick()
        self.assertEqual(session.outcome, SUCCESS)

    def test_retry_ends_after_the_configured_count(self):
        registry, session, calls = self.failing(
            {"on_run_end_fail": "retry", "failure_max_retries": 3},
            fail_times=4)
        self.drive(registry, ticks=4)
        self.assertEqual(calls, [0, 0, 0, 0])
        self.assertEqual(session.outcome, FAILED)
        self.assertEqual(registry.active(), [])

    def test_skip_carries_on(self):
        registry, session, _calls = self.failing({"on_run_end_fail": "skip"})
        registry.tick()
        registry.tick()
        self.assertEqual(session.outcome, SUCCESS)

    def test_the_user_can_retry_a_waiting_run(self):
        registry, session, calls = self.failing({"on_run_end_fail": "ask"})
        registry.tick()
        self.assertTrue(registry.recover("/p/a.isy", retry=True))
        self.assertEqual(calls, [0, 1])
        registry.tick()
        self.assertEqual(session.outcome, SUCCESS)

    def test_recovery_is_refused_when_nothing_failed(self):
        registry = self.make()
        registry.start("/p/a.isy")
        self.assertFalse(registry.recover("/p/a.isy", retry=True))
        self.assertFalse(registry.recover("/p/none.isy", retry=False))


class DecisionTimeoutTest(RegistryCase):
    def waiting(self, wait):
        self.patch_worker(execute=mock.Mock(side_effect=Failure("it broke")))
        registry = self.make({"on_run_end_fail": "ask", "failure_wait": wait})
        session = registry.start("/p/a.isy")
        session._worker(session.actions, session.variables)
        registry.tick()
        return registry, session

    def test_a_run_waits_for_ever_by_default(self):
        registry, session = self.waiting(0)
        session.waiting_since -= 10**6
        registry.tick()
        self.assertTrue(session.active)
        self.assertTrue(session.failed_pending)
        self.assertIsNone(session.decision_time_left())

    def test_waiting_starts_when_the_failure_arrives(self):
        _registry, session = self.waiting(60)
        self.assertIsNotNone(session.waiting_since)
        self.assertEqual(session.decision_wait(), 60)
        left = session.decision_time_left()
        self.assertTrue(0 < left <= 60)

    def test_a_run_still_inside_its_time_keeps_waiting(self):
        registry, session = self.waiting(60)
        session.waiting_since -= 30
        registry.tick()
        self.assertTrue(session.active)

    def test_a_run_nobody_decided_on_ends_as_failed_and_frees_its_browser(
            self):
        registry, session = self.waiting(60)
        headless = session.headless
        session.waiting_since -= 61
        registry.tick()
        self.assertEqual(session.outcome, FAILED)
        self.assertTrue(session.torn_down)
        self.assertEqual(registry.active(), [])
        self.assertGreaterEqual(headless.stopped, 1)
        self.assertIn("Ended after waiting 60s for a decision",
                      session.status_text)
        self.assertIn("it broke", session.status_text)
        self.assertEqual(session.entries[-1][1], FAILED)

    def test_deciding_in_time_cancels_the_wait(self):
        registry, session = self.waiting(60)
        self.assertTrue(registry.recover("/p/a.isy", retry=True))
        self.assertIsNone(session.waiting_since)
        self.assertIsNone(session.decision_time_left())
        session.waiting_since = 0.0
        registry.tick()
        self.assertNotEqual(session.outcome, FAILED)

    def test_the_wait_only_counts_while_the_run_is_waiting(self):
        registry = self.make({"failure_wait": 5})
        session = registry.start("/p/a.isy")
        self.assertIsNone(session.decision_time_left())
        self.assertFalse(session.decision_expired())

    def test_stopping_a_waiting_run_beats_the_timeout(self):
        registry, session = self.waiting(60)
        registry.stop("/p/a.isy")
        self.assertEqual(session.outcome, STOPPED)
        session.waiting_since = None
        registry.tick()
        self.assertEqual(session.outcome, STOPPED)


class SharedProfileTest(RegistryCase):
    def start(self, registry, path, profile):
        registry._builder = builder({"builtin_profile": profile})
        return registry.start(path)

    def test_the_first_run_on_a_profile_shares_with_nobody(self):
        registry = self.make()
        session = self.start(registry, "/p/a.isy", "Work")
        self.assertEqual(session.shared_profile_with, [])
        self.assertEqual(session.entries, [])

    def test_a_second_run_on_the_same_profile_is_told_and_goes_ahead(self):
        registry = self.make()
        self.start(registry, "/p/a.isy", "Work")
        second = self.start(registry, "/p/b.isy", "Work")
        self.assertEqual(second.shared_profile_with, ["a"])
        self.assertTrue(second.active)
        self.assertIn("Shares the browser profile 'Work' with 'a'",
                      second.entries[0][0])
        self.assertIn("cookies and logins", second.entries[0][0])

    def test_every_other_run_on_the_profile_is_named(self):
        registry = self.make()
        self.start(registry, "/p/a.isy", "Work")
        self.start(registry, "/p/b.isy", "Work")
        third = self.start(registry, "/p/c.isy", "Work")
        self.assertEqual(third.shared_profile_with, ["a", "b"])

    def test_different_profiles_do_not_share(self):
        registry = self.make()
        self.start(registry, "/p/a.isy", "Work")
        second = self.start(registry, "/p/b.isy", "Home")
        self.assertEqual(second.shared_profile_with, [])

    def test_incognito_is_never_shared(self):
        registry = self.make()
        self.start(registry, "/p/a.isy", "Incognito")
        second = self.start(registry, "/p/b.isy", "incognito")
        self.assertEqual(second.shared_profile_with, [])
        self.assertFalse(second.profile_is_shared)

    def test_a_finished_run_no_longer_shares(self):
        registry = self.make()
        first = self.start(registry, "/p/a.isy", "Work")
        first.apply(RunFinished("done", status="success"))
        second = self.start(registry, "/p/b.isy", "Work")
        self.assertEqual(second.shared_profile_with, [])

    def test_a_project_without_a_profile_uses_the_default(self):
        registry = self.make()
        first = registry.start("/p/a.isy")
        second = registry.start("/p/b.isy")
        self.assertEqual(first.profile, "Default")
        self.assertEqual(second.shared_profile_with, ["a"])


class ControlTest(RegistryCase):
    def test_stopping_a_working_run_ends_it_at_once(self):
        registry = self.make()
        session = registry.start("/p/a.isy")
        headless = session.headless
        self.assertTrue(registry.stop("/p/a.isy"))
        self.assertTrue(headless.stop_requested)
        self.assertEqual(session.outcome, STOPPED)
        self.assertTrue(session.torn_down)
        self.assertIsNone(registry.get("/p/a.isy"))
        self.assertIs(registry.last_result("/p/a.isy"), session)

    def test_stopping_a_waiting_run_ends_it_as_stopped(self):
        self.patch_worker(execute=mock.Mock(side_effect=Failure("x")))
        registry = self.make({"on_run_end_fail": "ask"})
        session = registry.start("/p/a.isy")
        session._worker(session.actions, session.variables)
        registry.tick()
        self.assertTrue(registry.stop("/p/a.isy"))
        self.assertEqual(session.outcome, STOPPED)
        self.assertTrue(session.torn_down)
        self.assertIs(registry.last_result("/p/a.isy"), session)

    def test_stopping_something_else_does_nothing(self):
        registry = self.make()
        self.assertFalse(registry.stop("/p/none.isy"))
        session = registry.start("/p/a.isy")
        session.apply(RunFinished("done", status="success"))
        self.assertFalse(registry.stop("/p/a.isy"))

    def test_pausing_one_run_leaves_the_others(self):
        registry = self.make()
        first = registry.start("/p/a.isy")
        second = registry.start("/p/b.isy")
        self.assertTrue(registry.toggle_pause("/p/a.isy"))
        self.assertTrue(first.headless.is_paused)
        self.assertFalse(second.headless.is_paused)
        self.assertFalse(registry.toggle_pause("/p/a.isy"))
        self.assertIsNone(registry.toggle_pause("/p/none.isy"))

    def test_a_question_is_answered_for_the_right_run(self):
        registry = self.make()
        first = registry.start("/p/a.isy")
        second = registry.start("/p/b.isy")
        answers = []
        first.apply(UserPrompt(
            title="t", message="m", callback=answers.append))
        second.apply(UserPrompt(
            title="t", message="m", callback=lambda v: answers.append("b")))
        self.assertTrue(registry.answer("/p/a.isy", "yes"))
        self.assertEqual(answers, ["yes"])
        self.assertIsNone(first.pending_prompt)
        self.assertIsNotNone(second.pending_prompt)
        self.assertFalse(registry.answer("/p/a.isy", "again"))

    def test_stopping_a_run_releases_a_worker_waiting_on_a_question(self):
        registry = self.make()
        session = registry.start("/p/a.isy")
        answers = []
        session.apply(UserPrompt(
            title="t", message="m", callback=answers.append))
        registry.stop("/p/a.isy")
        self.assertEqual(answers, [""])

    def test_a_result_can_be_dismissed_but_a_run_cannot(self):
        registry = self.make()
        session = registry.start("/p/a.isy")
        self.assertFalse(registry.dismiss("/p/a.isy"))
        session.apply(RunFinished("done", status="success"))
        self.changes.clear()
        self.assertTrue(registry.dismiss("/p/a.isy"))
        self.assertIsNone(registry.get("/p/a.isy"))
        self.assertEqual(self.changes, [("/p/a.isy", None)])
        self.assertFalse(registry.dismiss("/p/a.isy"))

    def test_stopping_everything_releases_every_browser(self):
        registry = self.make()
        sessions = [registry.start(f"/p/{n}.isy") for n in "abc"]
        headlesses = [s.headless for s in sessions]
        registry.stop_all()
        self.assertEqual(registry.active(), [])
        self.assertTrue(all(h.stopped >= 1 for h in headlesses))
        self.assertTrue(all(s.outcome == STOPPED for s in sessions))
        self.assertEqual(self.scheduler.timers, {})

    def test_stopping_everything_with_nothing_running_is_fine(self):
        self.make().stop_all()


class ModuleTest(unittest.TestCase):
    def test_the_registry_needs_no_gtk(self):
        text = Path(registry_module.__file__).read_text(encoding="utf-8")
        self.assertNotIn("gi.repository", text)
        self.assertNotIn("GLib", text)


if __name__ == "__main__":
    unittest.main()
