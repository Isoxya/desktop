# -*- coding: utf-8 -*-
"""Desktop notifications for flows that nobody is watching.

The rules live in ``isoxya.runs.notices`` (what is worth a notice and what
it says), ``isoxya.ui.run.notifier`` (when nobody is looking, and the
buttons) and ``isoxya.ui.shell.run_notice`` (the editor's own run).
"""

import unittest
from types import SimpleNamespace
from unittest import mock

from tests.runs.test_run_session import FakeHeadless
from isoxya.app.events import RunFailed, RunFinished, UserPrompt
from isoxya.app.run_outcome import FAILED, STOPPED
from isoxya.runs.notices import (
    ATTENTION, FAILED as NOTICE_FAILED, HIGH, LOW, MilestoneTracker, NORMAL,
    PROMPT, STARTED, STOPPED as NOTICE_STOPPED, SUCCESS as NOTICE_SUCCESS,
    make_notice, milestone, notice_for, notice_key,
)
from isoxya.runs.session import RunSession
from isoxya.runs.status import KIND_RUNNING, KIND_STARTING, describe

try:
    from gi.repository import GLib
    HAS_GI = True
except Exception:  # a machine without PyGObject: the notifier tests skip
    HAS_GI = False

requires_gi = unittest.skipUnless(
    HAS_GI, "needs PyGObject (Gio/GLib), but no display")


def make(**kwargs):
    return RunSession("/p/a.isy", "a", [{"name": "Go"}], {}, {},
                      headless_factory=FakeHeadless, **kwargs)


def working():
    run = make()
    run.prepare()
    run.started_at = 100.0
    return run


def waiting():
    run = working()
    run.apply(RunFailed(message="boom", failed_index=0, snapshot={}))
    run.in_progress = False
    return run


def retrying():
    run = RunSession(
        "/p/a.isy", "a", [{"name": "Go"}], {},
        {"on_run_end_fail": "retry"}, headless_factory=FakeHeadless)
    run.prepare()
    run.started_at = 100.0
    run.apply(RunFailed(message="boom", failed_index=0, snapshot={}))
    run.in_progress = False
    return run


def asking():
    run = working()
    run.apply(UserPrompt(title="t", message="m", callback=print))
    return run


def finished():
    run = working()
    run.apply(RunFinished("done", status="success"))
    return run


class MilestoneTest(unittest.TestCase):
    def test_a_run_that_is_just_working_has_no_milestone(self):
        self.assertIsNone(milestone(make()))
        self.assertIsNone(milestone(working()))
        self.assertEqual(describe(make()).kind, KIND_STARTING)
        self.assertEqual(describe(working()).kind, KIND_RUNNING)

    def test_an_automatic_retry_does_not_look_like_a_failure_notice(self):
        run = retrying()
        self.assertTrue(run.auto_retry_pending)
        self.assertIsNone(milestone(run))

    def test_each_notable_state_has_its_milestone(self):
        self.assertEqual(milestone(waiting()), ATTENTION)
        self.assertEqual(milestone(asking()), PROMPT)
        self.assertEqual(milestone(finished()), NOTICE_SUCCESS)
        stopped = working()
        stopped.finish(STOPPED, "Stopped.")
        self.assertEqual(milestone(stopped), NOTICE_STOPPED)
        failed = working()
        failed.finish(FAILED, "It broke.")
        self.assertEqual(milestone(failed), NOTICE_FAILED)


class NoticeKeyTest(unittest.TestCase):
    def test_a_project_keeps_one_slot(self):
        self.assertEqual(notice_key("/p/a.isy"),
                         notice_key("/p/a.isy"))
        self.assertNotEqual(notice_key("/p/a.isy"),
                            notice_key("/p/b.isy"))

    def test_the_slot_is_short_and_has_no_separators(self):
        key = notice_key("/home/someone/Projects/my project.isy")
        self.assertTrue(key.startswith("flow-"))
        self.assertEqual(len(key), len("flow-") + 16)
        self.assertTrue(key.replace("-", "").isalnum())

    def test_no_path_is_still_a_key(self):
        self.assertTrue(notice_key(""))
        self.assertEqual(notice_key(None), notice_key(""))

    def test_the_notice_of_a_run_uses_its_projects_slot(self):
        run = working()
        self.assertEqual(notice_for(run, NOTICE_SUCCESS).key,
                         notice_key(run.project_path))


class NoticeTextTest(unittest.TestCase):
    def test_each_milestone_has_a_title(self):
        expected = {
            STARTED: "a started",
            ATTENTION: "a needs your attention",
            PROMPT: "a is waiting for your answer",
            NOTICE_SUCCESS: "a finished",
            NOTICE_FAILED: "a failed",
            NOTICE_STOPPED: "a stopped",
        }
        for kind, title in expected.items():
            self.assertEqual(make_notice("k", "a", kind).title, title, kind)

    def test_a_missing_name_still_reads(self):
        self.assertEqual(make_notice("k", "", NOTICE_SUCCESS).title,
                         "A flow finished")

    def test_attention_and_failure_are_urgent(self):
        self.assertEqual(make_notice("k", "a", ATTENTION).urgency, HIGH)
        self.assertEqual(make_notice("k", "a", NOTICE_FAILED).urgency, HIGH)
        self.assertEqual(make_notice("k", "a", PROMPT).urgency, HIGH)
        self.assertEqual(make_notice("k", "a", STARTED).urgency, LOW)
        self.assertEqual(make_notice("k", "a", NOTICE_SUCCESS).urgency, NORMAL)
        self.assertEqual(make_notice("k", "a", NOTICE_STOPPED).urgency, NORMAL)

    def test_only_a_run_with_a_path_offers_buttons(self):
        self.assertEqual(
            make_notice("k", "a", ATTENTION, "", "/p/a.isy").buttons,
            ("retry", "skip"))
        self.assertEqual(
            make_notice("k", "a", ATTENTION).buttons, ())
        self.assertEqual(
            make_notice("k", "a", NOTICE_SUCCESS, "", "/p/a.isy").buttons,
            ())

    def test_a_triggered_run_says_what_started_it(self):
        run = working()
        run.trigger = "a schedule"
        notice = notice_for(run, STARTED)
        self.assertEqual(notice.title, "a started")
        self.assertEqual(notice.body, "Started by a schedule.")
        self.assertEqual(notice.key, notice_key("/p/a.isy"))
        self.assertEqual(notice.path, "/p/a.isy")

    def test_a_finished_run_says_how_long_it_took(self):
        run = finished()
        run.started_at = run.finished_at - 65
        self.assertEqual(notice_for(run, NOTICE_SUCCESS).body,
                         "Finished in 1:05.")

    def test_a_stopped_run_says_how_long_it_ran(self):
        run = working()
        run.started_at = 100.0
        run.finish(STOPPED, "Stopped.")
        run.started_at = run.finished_at - 7
        self.assertEqual(notice_for(run, NOTICE_STOPPED).body,
                         "Stopped after 0:07.")

    def test_a_failure_says_why_in_one_line(self):
        run = waiting()
        run.status_text = "Execution failed: nope\nmore detail"
        notice = notice_for(run, ATTENTION)
        self.assertEqual(notice.body, "Execution failed: nope Retry or skip it.")
        run.finish(FAILED, "It broke.")
        self.assertEqual(notice_for(run, NOTICE_FAILED).body, "It broke.")

    def test_a_failure_without_a_reason_still_reads(self):
        run = waiting()
        run.status_text = ""
        self.assertEqual(notice_for(run, ATTENTION).body,
                         "An action failed. Retry or skip it.")
        run.finish(FAILED, "")
        self.assertEqual(notice_for(run, NOTICE_FAILED).body, "It failed.")

    def test_a_secret_in_a_failure_message_never_leaves_the_app(self):
        from isoxya.secrets import redaction

        redaction.remember_secret("hunter2-value")
        self.addCleanup(redaction.clear_known_secrets)
        run = waiting()
        run.status_text = "Login failed for hunter2-value"
        self.assertEqual(notice_for(run, NOTICE_FAILED).body,
                         "Login failed for ***")
        self.assertNotIn("hunter2", notice_for(run, ATTENTION).body)


class TrackerTest(unittest.TestCase):
    def test_a_manual_start_is_not_a_milestone(self):
        tracker = MilestoneTracker()
        self.assertIsNone(tracker.advance(working()))

    def test_a_triggered_start_is_announced_once(self):
        tracker = MilestoneTracker()
        run = working()
        run.trigger = "a schedule"
        self.assertEqual(tracker.advance(run), STARTED)
        self.assertIsNone(tracker.advance(run))

    def test_a_triggered_run_already_working_is_not_announced(self):
        tracker = MilestoneTracker()
        run = working()
        run.trigger = "a schedule"
        # The first look happens after it is already past Starting.
        tracker._seen.add(run.run_id)
        self.assertIsNone(tracker.advance(run))

    def test_each_milestone_is_announced_once(self):
        tracker = MilestoneTracker()
        run = waiting()
        self.assertEqual(tracker.advance(run), ATTENTION)
        self.assertEqual(tracker.advance(run), None)
        self.assertEqual(tracker.current(run), ATTENTION)

    def test_going_back_to_work_clears_the_milestone(self):
        tracker = MilestoneTracker()
        run = waiting()
        tracker.advance(run)
        run.failed_pending = False
        run.in_progress = True
        self.assertIsNone(tracker.advance(run))
        self.assertIsNone(tracker.current(run))

    def test_the_same_milestone_can_happen_again_later(self):
        tracker = MilestoneTracker()
        run = waiting()
        tracker.advance(run)
        run.failed_pending = False
        run.in_progress = True
        tracker.advance(run)
        run.failed_pending = True
        run.in_progress = False
        self.assertEqual(tracker.advance(run), ATTENTION)

    def test_forgetting_a_run_lets_it_be_announced_again(self):
        tracker = MilestoneTracker()
        run = waiting()
        tracker.advance(run)
        tracker.forget(run)
        self.assertEqual(tracker.advance(run), ATTENTION)


class FakeWindow:
    def __init__(self, visible=True, active=True):
        self.visible = visible
        self.active = active

    def get_visible(self):
        return self.visible

    def is_active(self):
        return self.active


class FakeNote:
    def __init__(self, title):
        self.title = title
        self.body = ""
        self.priority = None
        self.default_action = ""
        self.buttons = []

    def set_body(self, body):
        self.body = body

    def set_priority(self, priority):
        self.priority = priority

    def set_default_action(self, action):
        self.default_action = action

    def add_button_with_target_value(self, label, action, target):
        self.buttons.append((label, action, target.get_string()))


class FakeApp:
    def __init__(self, windows=()):
        self.windows = list(windows)
        self.sent = []
        self.withdrawn = []
        self.actions = {}

    def get_windows(self):
        return list(self.windows)

    def send_notification(self, ident, note):
        self.sent.append((ident, note))

    def withdraw_notification(self, ident):
        self.withdrawn.append(ident)

    def add_action(self, action):
        self.actions[action.get_name()] = action


class FakeRegistry:
    def __init__(self):
        self.quiet = False
        self._listeners = []
        self.calls = []

    def subscribe(self, callback):
        self._listeners.append(callback)
        return lambda: self._listeners.remove(callback)

    def announce(self, path, session):
        for callback in list(self._listeners):
            callback(path, session)

    def recover(self, path, retry):
        self.calls.append(("recover", path, retry))
        return True

    def stop(self, path):
        self.calls.append(("stop", path))
        return True


class NotifierCase(unittest.TestCase):
    def setUp(self):
        # These cases exercise the notifier itself, not whether the host
        # platform has a notification service.  MissingBackendTest overrides
        # this to cover the platform gate.
        patcher = mock.patch(
            "isoxya.platform.notifications.notifications_available",
            return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        # These cases use the GNotification fake even when the host is Windows.
        patcher = mock.patch(
            "isoxya.platform.notifications.native_notifications_available",
            return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def notifier(self, windows=(), sound=None):
        from isoxya.ui.run.notifier import RunNotifier

        app = FakeApp(windows)
        registry = FakeRegistry()
        notifier = RunNotifier(
            app, registry, notification=FakeNote, sound=sound)
        return notifier, app, registry

    def show(self, notifier, app, run, kind=None):
        """Look at ``run`` the way the registry does, once."""
        registry = notifier.registry
        registry.announce(run.project_path, run)
        return app


@requires_gi
class MissingBackendTest(NotifierCase):
    def test_no_notification_backend_sends_nothing(self):
        notifier, app, _registry = self.notifier()
        with mock.patch(
                "isoxya.platform.notifications.notifications_available",
                return_value=False):
            self.show(notifier, app, finished())
            self.assertFalse(notifier.announce_editor_run(
                "run-1", "a", NOTICE_SUCCESS))
        self.assertEqual(app.sent, [])


@requires_gi
class InFrontTest(NotifierCase):
    def test_no_window_at_all_is_not_in_front(self):
        notifier, _app, _registry = self.notifier()
        self.assertFalse(notifier.in_front())

    def test_a_hidden_window_is_not_in_front(self):
        notifier, _app, _registry = self.notifier(
            [FakeWindow(visible=False, active=True)])
        self.assertFalse(notifier.in_front())

    def test_an_unfocused_window_is_not_in_front(self):
        notifier, _app, _registry = self.notifier(
            [FakeWindow(visible=True, active=False)])
        self.assertFalse(notifier.in_front())

    def test_one_window_in_front_is_enough(self):
        notifier, _app, _registry = self.notifier(
            [FakeWindow(visible=True, active=False), FakeWindow()])
        self.assertTrue(notifier.in_front())


@requires_gi
class ManagerRunTest(NotifierCase):
    def test_a_manual_run_is_not_announced(self):
        notifier, app, _registry = self.notifier()
        self.show(notifier, app, working())
        self.assertEqual(app.sent, [])

    def test_a_triggered_run_is_announced_when_nobody_is_looking(self):
        notifier, app, _registry = self.notifier()
        run = working()
        run.trigger = "a schedule"
        self.show(notifier, app, run)
        self.show(notifier, app, run)
        self.assertEqual(len(app.sent), 1)
        ident, note = app.sent[0]
        self.assertEqual(ident, notice_key("/p/a.isy"))
        self.assertEqual(note.title, "a started")
        self.assertEqual(note.body, "Started by a schedule.")
        self.assertEqual(note.default_action, "app.show")
        self.assertEqual(note.buttons,
                         [("Stop", "app.run-stop", "/p/a.isy")])
        from isoxya.ui.run.notifier import PRIORITIES

        self.assertEqual(note.priority, PRIORITIES[LOW])

    def test_nothing_is_sent_while_a_window_is_in_front(self):
        notifier, app, _registry = self.notifier([FakeWindow()])
        run = finished()
        self.show(notifier, app, run)
        self.assertEqual(app.sent, [])

    def test_a_project_success_alert_ignores_the_window_and_beeps(self):
        sounds = []
        notifier, app, _registry = self.notifier(
            [FakeWindow()], sound=lambda: sounds.append(1))
        run = finished()
        run.config = {"notify_on_success": True}
        self.show(notifier, app, run)
        self.assertEqual(len(app.sent), 1)
        self.assertEqual(sounds, [1])

    def test_a_project_failure_alert_ignores_the_window_and_beeps(self):
        sounds = []
        notifier, app, _registry = self.notifier(
            [FakeWindow()], sound=lambda: sounds.append(1))
        run = working()
        run.config = {"notify_on_failure": True}
        run.finish(FAILED, "It broke.")
        self.show(notifier, app, run)
        self.assertEqual(app.sent[0][1].title, "a failed")
        self.assertEqual(sounds, [1])

    def test_a_finished_run_is_announced(self):
        notifier, app, _registry = self.notifier()
        run = finished()
        run.started_at = run.finished_at - 3
        self.show(notifier, app, run)
        ident, note = app.sent[0]
        self.assertEqual(ident, notice_key("/p/a.isy"))
        self.assertEqual(note.title, "a finished")
        self.assertEqual(note.body, "Finished in 0:03.")

    def test_a_failure_waiting_for_a_decision_offers_retry_and_skip(self):
        notifier, app, _registry = self.notifier()
        run = waiting()
        self.show(notifier, app, run)
        _ident, note = app.sent[0]
        self.assertEqual(note.title, "a needs your attention")
        self.assertIn("Retry or skip it.", note.body)
        self.assertEqual(note.buttons,
                         [("Retry", "app.run-retry", "/p/a.isy"),
                          ("Skip", "app.run-skip", "/p/a.isy")])
        from isoxya.ui.run.notifier import PRIORITIES

        self.assertEqual(note.priority, PRIORITIES[HIGH])

    def test_a_question_offers_stop(self):
        notifier, app, _registry = self.notifier()
        run = asking()
        self.show(notifier, app, run)
        _ident, note = app.sent[0]
        self.assertEqual(note.title, "a is waiting for your answer")
        self.assertEqual(note.buttons,
                         [("Stop", "app.run-stop", "/p/a.isy")])

    def test_a_stopped_run_is_announced(self):
        notifier, app, _registry = self.notifier()
        run = working()
        run.finish(STOPPED, "Stopped.")
        self.show(notifier, app, run)
        self.assertEqual(app.sent[0][1].title, "a stopped")

    def test_a_run_that_goes_back_to_work_withdraws_its_notice(self):
        notifier, app, _registry = self.notifier()
        run = asking()
        self.show(notifier, app, run)
        self.assertEqual(len(app.sent), 1)
        run.pending_prompt = None
        self.show(notifier, app, run)
        self.assertEqual(app.withdrawn, [notice_key("/p/a.isy")])

    def test_dismissing_a_result_withdraws_its_notice(self):
        notifier, app, _registry = self.notifier()
        run = finished()
        self.show(notifier, app, run)
        self.assertEqual(len(app.sent), 1)
        notifier.registry.announce("/p/a.isy", None)
        self.assertEqual(app.withdrawn, [notice_key("/p/a.isy")])

    def test_every_active_notice_can_be_withdrawn_together(self):
        notifier, app, _registry = self.notifier()
        run = finished()
        self.show(notifier, app, run)
        self.assertTrue(notifier.has_active_notice())
        notifier.withdraw_all()
        self.assertFalse(notifier.has_active_notice())
        self.assertEqual(app.withdrawn, [notice_key("/p/a.isy")])

    def test_stopping_everything_on_quit_is_silent(self):
        notifier, app, registry = self.notifier()
        registry.quiet = True
        run = working()
        run.finish(STOPPED, "Stopped.")
        self.show(notifier, app, run)
        self.assertEqual(app.sent, [])

    def test_a_new_run_of_the_same_project_replaces_the_old_tracking(self):
        notifier, app, _registry = self.notifier()
        first = working()
        first.trigger = "a schedule"
        self.show(notifier, app, first)
        second = working()
        self.show(notifier, app, second)
        self.assertEqual(len(notifier.tracker._last), 1)
        self.assertNotIn(first.run_id, notifier.tracker._seen)
        self.assertIn(second.run_id, notifier.tracker._seen)

    def test_a_second_moment_of_the_same_run_is_announced_again(self):
        notifier, app, _registry = self.notifier()
        run = waiting()
        self.show(notifier, app, run)
        run.failed_pending = False
        run.in_progress = True
        self.show(notifier, app, run)
        run.apply(RunFinished("done", status="success"))
        self.show(notifier, app, run)
        self.assertEqual([n.title for _i, n in app.sent],
                         ["a needs your attention", "a finished"])
        self.assertEqual([i for i, _n in app.sent][-1],
                         notice_key("/p/a.isy"))


@requires_gi
class NotifierActionsTest(NotifierCase):
    def test_the_three_buttons_are_application_actions(self):
        _notifier, app, _registry = self.notifier()
        self.assertEqual(sorted(app.actions),
                         ["run-retry", "run-skip", "run-stop"])

    def test_retry_skips_and_stops_reach_the_registry(self):
        notifier, app, registry = self.notifier()
        for name, path in (("run-retry", "/p/a.isy"),
                           ("run-skip", "/p/b.isy"),
                           ("run-stop", "/p/c.isy")):
            app.actions[name].activate(GLib.Variant("s", path))
        self.assertEqual(registry.calls, [
            ("recover", "/p/a.isy", True),
            ("recover", "/p/b.isy", False),
            ("stop", "/p/c.isy"),
        ])
        self.assertEqual(notifier.registry, registry)


@requires_gi
class RealRegistryTest(unittest.TestCase):
    """The notifier against the registry it is actually given."""

    def setUp(self):
        patcher = mock.patch(
            "isoxya.platform.notifications.notifications_available",
            return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        # These cases use the GNotification fake even when the host is Windows.
        patcher = mock.patch(
            "isoxya.platform.notifications.native_notifications_available",
            return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        from tests.runs.test_run_registry import ManualScheduler, builder
        from isoxya.runs.registry import RunRegistry
        from isoxya.ui.run.notifier import RunNotifier

        self.scheduler = ManualScheduler()
        self.registry = RunRegistry(self.scheduler, builder())
        self.app = FakeApp()
        self.notifier = RunNotifier(self.app, self.registry,
                                    notification=FakeNote)

    def test_a_triggered_start_is_announced_once_in_its_projects_slot(self):
        self.registry.start("/p/a.isy", trigger="a schedule")
        self.assertEqual(len(self.app.sent), 1)
        self.assertEqual(self.app.sent[0][0], notice_key("/p/a.isy"))
        self.assertEqual(self.app.sent[0][1].body, "Started by a schedule.")

    def test_a_failure_reaches_the_notice_through_a_tick(self):
        run = self.registry.start("/p/a.isy")
        self.assertEqual(self.app.sent, [])
        # A run that has been launched, then failed.
        run.started_at = 100.0
        run.apply(RunFailed(message="boom", failed_index=0, snapshot={}))
        run.in_progress = False
        self.registry.tick()
        self.assertEqual([n.title for _i, n in self.app.sent],
                         ["a needs your attention"])

    def test_stopping_everything_on_quit_sends_nothing(self):
        run = self.registry.start("/p/a.isy")
        run.started_at = 100.0
        run.apply(RunFailed(message="boom", failed_index=0, snapshot={}))
        run.in_progress = False
        self.registry.tick()
        self.app.sent.clear()
        self.registry.stop_all()
        self.assertEqual(self.app.sent, [])


class EditorNoticeTest(unittest.TestCase):
    def editor(self, notifier, run_id="r1", test_run=False, config=None):
        from isoxya.ui.shell import run_notice

        window = SimpleNamespace(
            run_id=run_id,
            project_name=lambda: "Demo",
            webdriver_config=config or {},
            get_application=lambda: SimpleNamespace(run_notifier=notifier),
        )
        if test_run:
            window._test_run_actions = object()
        return window, run_notice

    def test_a_finished_editor_run_is_announced(self):
        calls = []
        notifier = SimpleNamespace(
            announce_editor_run=lambda *args: calls.append(args) or True,
            withdraw_editor_run=lambda run_id: calls.append(("withdraw",
                                                            run_id)))
        window, module = self.editor(notifier)
        self.assertTrue(module.announce_editor_run(
            window, NOTICE_SUCCESS, "Finished in 0:05."))
        self.assertEqual(calls, [("r1", "Demo", NOTICE_SUCCESS,
                                  "Finished in 0:05.")])

    def test_going_back_to_work_withdraws(self):
        calls = []
        notifier = SimpleNamespace(
            withdraw_editor_run=lambda run_id: calls.append(run_id))
        window, module = self.editor(notifier)
        module.withdraw_editor_run(window)
        self.assertEqual(calls, ["r1"])

    def test_a_new_run_can_clear_the_one_it_replaced(self):
        calls = []
        notifier = SimpleNamespace(
            withdraw_editor_run=lambda run_id: calls.append(run_id))
        window, module = self.editor(notifier, run_id="new")
        module.withdraw_editor_run(window, "old")
        self.assertEqual(calls, ["old"])

    def test_a_test_run_stays_quiet(self):
        calls = []
        notifier = SimpleNamespace(
            announce_editor_run=lambda *args: calls.append(args) or True)
        window, module = self.editor(notifier, test_run=True)
        self.assertFalse(module.announce_editor_run(window, NOTICE_SUCCESS))
        self.assertEqual(calls, [])

    def test_an_application_without_a_notifier_is_fine(self):
        window, module = self.editor(None)
        self.assertFalse(module.announce_editor_run(window, NOTICE_SUCCESS))
        module.withdraw_editor_run(window)

    def test_a_window_without_a_name_still_reads(self):
        calls = []
        notifier = SimpleNamespace(
            announce_editor_run=lambda *args: calls.append(args) or True)
        window, module = self.editor(notifier)
        window.project_name = None
        module.announce_editor_run(window, NOTICE_FAILED, "It broke.")
        self.assertEqual(calls[0][1], "Project")

    def test_a_failure_line_is_redacted_and_kept_to_one_line(self):
        from isoxya.secrets import redaction

        redaction.remember_secret("hunter2-value")
        self.addCleanup(redaction.clear_known_secrets)
        _window, module = self.editor(None)
        self.assertEqual(
            module.safe_line("Bad hunter2-value\nsecond line"),
            "Bad ***")
        self.assertEqual(module.safe_line(None), "")

    def test_the_finish_line_uses_the_duration_when_it_is_known(self):
        _window, module = self.editor(None)
        self.assertEqual(
            module.finished_detail(SimpleNamespace(duration=65)),
            "Finished in 1:05.")
        self.assertEqual(
            module.finished_detail(SimpleNamespace(duration=0)), "Finished.")
        self.assertEqual(module.finished_detail(SimpleNamespace()), "Finished.")

    def test_the_project_can_force_a_success_alert(self):
        calls = []

        def announce(*args, **kwargs):
            calls.append((args, kwargs))
            return True

        notifier = SimpleNamespace(announce_editor_run=announce)
        window, module = self.editor(
            notifier, config={"notify_on_success": True})
        self.assertTrue(module.announce_editor_run(
            window, NOTICE_SUCCESS, "Finished."))
        self.assertEqual(calls[0][1], {"force": True})

    def test_the_project_can_force_a_failure_alert(self):
        calls = []

        def announce(*args, **kwargs):
            calls.append((args, kwargs))
            return True

        notifier = SimpleNamespace(announce_editor_run=announce)
        window, module = self.editor(
            notifier, config={"notify_on_failure": True})
        module.announce_editor_run(window, NOTICE_FAILED, "It broke.")
        self.assertEqual(calls[0][1], {"force": True})

    def test_an_alert_switch_for_the_other_outcome_stays_normal(self):
        calls = []

        def announce(*args, **kwargs):
            calls.append((args, kwargs))
            return True

        notifier = SimpleNamespace(announce_editor_run=announce)
        window, module = self.editor(
            notifier, config={"notify_on_failure": True})
        module.announce_editor_run(window, NOTICE_SUCCESS, "Finished.")
        self.assertEqual(calls[0][1], {})


class WiringTest(unittest.TestCase):
    def test_the_application_owns_one_notifier(self):
        from tests.support import REPO_ROOT

        source = (REPO_ROOT / "isoxya" / "main.py").read_text(
            encoding="utf-8")
        self.assertIn("self.run_notifier = RunNotifier(", source)

    def test_the_editor_announces_each_ending(self):
        from tests.support import REPO_ROOT

        source = (REPO_ROOT / "isoxya" / "ui" / "shell" /
                  "runner.py").read_text(encoding="utf-8")
        self.assertIn("announce_editor_run(", source)
        self.assertIn("withdraw_editor_run(self)", source)
        self.assertIn("withdraw_editor_run(self, previous_run_id)", source)


if __name__ == "__main__":
    unittest.main()
