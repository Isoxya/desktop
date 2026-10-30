# -*- coding: utf-8 -*-
"""Closing and quitting while flows run, and what the background notice says."""

import queue
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.support import REPO_ROOT, require_gtk
from tests.test_run_session import FakeHeadless, make
from webstudio.app.events import RunFailed, RunFinished, UserPrompt
from webstudio.runs.summary import RunsSummary, summarize


def working():
    run = make()
    run.prepare()
    run.started_at = 1.0
    return run


def waiting():
    run = working()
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


class SummaryTest(unittest.TestCase):
    def test_nothing_going_says_nothing(self):
        summary = summarize([])
        self.assertEqual(summary, RunsSummary(0, 0))
        self.assertEqual(summary.total, 0)
        self.assertEqual(summary.text(), "")

    def test_finished_runs_are_not_counted(self):
        self.assertEqual(summarize([finished()]).total, 0)

    def test_working_runs_are_counted_and_pluralised(self):
        self.assertEqual(summarize([working()]).text(), "1 flow running")
        self.assertEqual(
            summarize([working(), working()]).text(), "2 flows running")

    def test_runs_that_need_the_user_are_counted_apart(self):
        summary = summarize([waiting()])
        self.assertEqual((summary.working, summary.attention), (0, 1))
        self.assertEqual(summary.text(), "1 flow needs your attention")
        self.assertEqual(summarize([asking()]).attention, 1)
        self.assertEqual(
            summarize([waiting(), asking()]).text(),
            "2 flows need your attention")

    def test_both_kinds_are_said_together(self):
        summary = summarize([working(), working(), waiting()])
        self.assertEqual(
            summary.text(), "2 flows running, 1 flow needs your attention")


class ApplicationCase(unittest.TestCase):
    """The application's rules, with its windows and registry faked."""

    def app(self, *, others=False, background=False, quitting=False,
            running=None):
        from webstudio.main import WebStudioApp

        asked = []
        stopped = []
        registry = SimpleNamespace(
            active=lambda: running if running is not None else [],
            stop_all=lambda: stopped.append(True))

        class App:
            confirm_closing = WebStudioApp.confirm_closing
            closing_would_end_runs = WebStudioApp.closing_would_end_runs
            quit_completely = WebStudioApp.quit_completely
            _window_run_in_progress = staticmethod(
                WebStudioApp._window_run_in_progress)

            def __init__(self):
                self._quitting = quitting
                self._main_window = None
                self._project_manager_window = None
                self.cancelled = 0
                self.quit_calls = 0

            def _other_windows_open(self, window):
                return others

            def _background_enabled(self):
                return background

            def cancel_quit(self):
                self.cancelled += 1
                self._quitting = False

            def quit(self):
                self.quit_calls += 1

        app = App()
        app.asked, app.stopped, app.registry = asked, stopped, registry
        return app

    def confirm(self, app, window="w"):
        proceeded = []

        def ask(parent, count, action, on_stop, on_cancel=None):
            app.asked.append((parent, count, action))
            app.on_stop, app.on_cancel = on_stop, on_cancel

        with mock.patch("webstudio.ui.run_scheduler.shared_registry",
                        return_value=app.registry), \
                mock.patch("webstudio.ui.run_confirm.ask_stop_runs", ask):
            result = app.confirm_closing(window, lambda: proceeded.append(1))
        return result, proceeded


class ConfirmClosingTest(ApplicationCase):
    def test_nothing_running_means_nothing_to_ask(self):
        app = self.app(running=[])
        result, _ = self.confirm(app)
        self.assertFalse(result)
        self.assertEqual(app.asked, [])

    def test_closing_the_last_window_with_the_preference_off_asks(self):
        app = self.app(running=[object(), object()])
        result, proceeded = self.confirm(app)
        self.assertTrue(result)
        self.assertEqual(app.asked, [("w", 2, "Stop and Close")])
        self.assertEqual(proceeded, [])
        app.on_stop()
        self.assertEqual(app.stopped, [True])
        self.assertEqual(proceeded, [1])

    def test_keeping_them_running_cancels_the_close(self):
        app = self.app(running=[object()], quitting=True)
        self.confirm(app)
        app.on_cancel()
        self.assertEqual(app.cancelled, 1)
        self.assertEqual(app.stopped, [])

    def test_with_the_preference_on_the_flows_carry_on_without_asking(self):
        app = self.app(running=[object()], background=True)
        result, _ = self.confirm(app)
        self.assertFalse(result)
        self.assertEqual(app.asked, [])

    def test_another_open_window_means_no_question(self):
        app = self.app(running=[object()], others=True)
        result, _ = self.confirm(app)
        self.assertFalse(result)

    def test_quitting_asks_whatever_the_preference_and_windows_say(self):
        app = self.app(running=[object()], background=True, others=True,
                       quitting=True)
        result, _ = self.confirm(app)
        self.assertTrue(result)
        self.assertEqual(app.asked[0][2], "Stop and Quit")

    def test_one_flow_is_asked_about_as_one(self):
        app = self.app(running=[object()])
        self.confirm(app)
        self.assertEqual(app.asked[0][1], 1)


class EditorRunInQuestionTest(ApplicationCase):
    def window(self, running=True):
        stopped = []

        def stop_run_then(then):
            stopped.append(then)

        return SimpleNamespace(
            _run_in_progress=lambda: running,
            stop_run_then=stop_run_then), stopped

    def test_the_editors_run_is_counted_in_the_question(self):
        app = self.app(running=[], quitting=True)
        window, stopped = self.window()
        result, proceeded = self.confirm(app, window)
        self.assertTrue(result)
        self.assertEqual(app.asked, [(window, 1, "Stop and Quit")])
        app.on_stop()
        self.assertEqual(app.stopped, [True])
        self.assertEqual(len(stopped), 1)
        self.assertEqual(proceeded, [])
        stopped[0]()
        self.assertEqual(proceeded, [1])

    def test_manager_and_editor_runs_are_asked_about_together(self):
        app = self.app(running=[object(), object()], quitting=True)
        window, stopped = self.window()
        result, _proceeded = self.confirm(app, window)
        self.assertTrue(result)
        self.assertEqual(app.asked[0][1], 3)
        app.on_stop()
        self.assertEqual(app.stopped, [True])
        self.assertEqual(len(stopped), 1)

    def test_an_editor_run_alone_is_not_asked_about_by_a_plain_close(self):
        app = self.app(running=[], background=False)
        window, _stopped = self.window()
        result, _proceeded = self.confirm(app, window)
        self.assertFalse(result)
        self.assertEqual(app.asked, [])


class QuitCompletelyTest(ApplicationCase):
    def run_quit(self, app, editor=None):
        app._main_window = editor
        with mock.patch("webstudio.ui.run_scheduler.shared_registry",
                        return_value=app.registry), \
                mock.patch("webstudio.ui.run_confirm.ask_stop_runs",
                           lambda parent, count, action, on_stop,
                           on_cancel=None: app.asked.append(
                               (parent, count, action, on_stop))):
            app.quit_completely()

    def test_quitting_with_flows_running_asks_before_it_quits(self):
        app = self.app(running=[object()])
        self.run_quit(app)
        self.assertEqual(app.quit_calls, 0)
        self.assertEqual(len(app.asked), 1)
        self.assertEqual(app.asked[0][2], "Stop and Quit")
        app.asked[0][3]()
        self.assertEqual(app.stopped, [True])
        self.assertEqual(app.quit_calls, 1)

    def test_quitting_with_nothing_running_just_quits(self):
        app = self.app(running=[])
        self.run_quit(app)
        self.assertEqual(app.quit_calls, 1)
        self.assertEqual(app.asked, [])

    def test_an_open_editor_is_asked_through_its_own_close(self):
        closed = []
        editor = SimpleNamespace(
            get_visible=lambda: True, close=lambda: closed.append(True))
        app = self.app(running=[object()])
        self.run_quit(app, editor)
        self.assertEqual(closed, [True])
        self.assertEqual(app.asked, [])
        self.assertEqual(app.quit_calls, 0)


class EditorCloseTest(unittest.TestCase):
    def editor(self, confirm, quitting=False):
        from webstudio.ui.shell.closing import WindowClosingMixin
        from webstudio.ui.shell.session import WindowSessionMixin

        calls = []

        class Editor(WindowSessionMixin, WindowClosingMixin):
            has_unsaved_changes = False
            is_running = False
            run_complete = False

            def __init__(self):
                self.closed = 0
                self.after_profiles = 0
                self.errors = []
                self.cancelled = 0
                self.stop_then = []
                self.exited = 0

            def _run_in_progress(self):
                return self.is_running and not self.run_complete

            def stop_run_then(self, then):
                self.stop_then.append(then)

            def _exit_run_mode(self, message):
                self.run_complete = False
                self.is_running = False
                self.exited += 1

            def get_application(self):
                return SimpleNamespace(confirm_closing=confirm,
                                       cancel_quit=self._cancel,
                                       _quitting=quitting)

            def _cancel(self):
                self.cancelled += 1

            def _show_error_dialog(self, heading, body, transient_for=None):
                self.errors.append((heading, body))

            def close(self):
                self.closed += 1
                calls.append("close")
                self.on_close_request(self)

            def _ai_has_active_run(self):
                return False

            def _set_profile_saving_status(self, on):
                pass

            def _sync_profiles_then(self, then):
                self.after_profiles += 1

        return Editor(), calls

    def test_the_question_comes_before_anything_is_saved_or_closed(self):
        asked = []
        editor, _calls = self.editor(
            lambda window, proceed: asked.append(proceed) or True)
        self.assertTrue(editor.on_close_request(editor))
        self.assertEqual(len(asked), 1)
        self.assertFalse(getattr(editor, "_shutting_down", False))
        self.assertEqual(editor.after_profiles, 0)

    def test_agreeing_closes_for_real_without_asking_again(self):
        asked = []
        editor, calls = self.editor(
            lambda window, proceed: asked.append(proceed) or True)
        editor.on_close_request(editor)
        asked[0]()
        self.assertEqual(calls, ["close"])
        self.assertEqual(len(asked), 1)
        self.assertTrue(editor._shutting_down)
        self.assertEqual(editor.after_profiles, 1)
        self.assertFalse(editor._runs_confirmed)

    def test_with_nothing_to_ask_the_usual_close_goes_ahead(self):
        editor, _calls = self.editor(lambda window, proceed: False)
        self.assertTrue(editor.on_close_request(editor))
        self.assertTrue(editor._shutting_down)
        self.assertEqual(editor.after_profiles, 1)

    def test_a_run_inside_the_editor_refuses_to_close(self):
        asked = []
        editor, calls = self.editor(
            lambda window, proceed: asked.append(proceed) or True)
        editor.is_running = True
        self.assertTrue(editor.on_close_request(editor))
        self.assertEqual(editor.errors, [(
            "Automation Running",
            "Stop the running automation before closing this project.")])
        self.assertEqual(asked, [])
        self.assertEqual(editor.after_profiles, 0)
        self.assertFalse(getattr(editor, "_shutting_down", False))
        self.assertEqual(editor.cancelled, 1)
        self.assertEqual(calls, [])

    def test_refusing_to_close_also_cancels_a_quit(self):
        editor, _calls = self.editor(lambda window, proceed: False)
        editor.is_running = True
        editor.on_close_request(editor)
        self.assertEqual(editor.cancelled, 1)

    def test_a_run_in_the_editor_does_not_ask_about_manager_flows(self):
        asked = []
        editor, _calls = self.editor(
            lambda window, proceed: asked.append(proceed) or True)
        editor.is_running = True
        editor.on_close_request(editor)
        self.assertEqual(asked, [])
        self.assertEqual(len(editor.errors), 1)

    def test_a_finished_run_does_not_block_closing(self):
        editor, _calls = self.editor(lambda window, proceed: False)
        editor.is_running = True
        editor.run_complete = True
        self.assertTrue(editor.on_close_request(editor))
        self.assertEqual(editor.errors, [])
        self.assertTrue(editor._shutting_down)
        self.assertEqual(editor.after_profiles, 1)
        self.assertEqual(editor.exited, 1)

    def test_quitting_with_a_run_offers_to_stop_it_and_quit(self):
        asked = []
        editor, _calls = self.editor(
            lambda window, proceed: asked.append((window, proceed)) or True,
            quitting=True)
        editor.is_running = True
        self.assertTrue(editor.on_close_request(editor))
        self.assertEqual(editor.errors, [])
        self.assertEqual(len(asked), 1)
        self.assertIs(asked[0][0], editor)
        self.assertEqual(asked[0][1], editor._close_after_runs)
        self.assertEqual(editor.stop_then, [])
        self.assertEqual(editor.after_profiles, 0)

    def test_agreeing_stops_the_run_and_closes_once_it_ends(self):
        asked = []
        editor, calls = self.editor(
            lambda window, proceed: asked.append(proceed) or True,
            quitting=True)
        editor.is_running = True
        editor.on_close_request(editor)
        # The application's stop action stops this window's run first.
        editor.is_running = False
        asked[0]()
        self.assertEqual(calls, ["close"])
        self.assertTrue(editor._shutting_down)

    def test_without_a_question_the_run_is_stopped_then_it_closes(self):
        editor, calls = self.editor(None, quitting=True)
        editor.is_running = True
        self.assertTrue(editor.on_close_request(editor))
        self.assertEqual(len(editor.stop_then), 1)
        self.assertEqual(calls, [])
        editor.is_running = False
        editor.stop_then[0]()
        self.assertEqual(calls, ["close"])
        self.assertTrue(editor._shutting_down)

    def test_while_a_stop_is_in_flight_the_question_is_not_asked_again(self):
        asked = []
        editor, _calls = self.editor(
            lambda window, proceed: asked.append(proceed) or True,
            quitting=True)
        editor.is_running = True
        editor._stop_then = lambda: None
        self.assertTrue(editor.on_close_request(editor))
        self.assertEqual(asked, [])

    def test_an_application_without_the_question_is_fine(self):
        editor, _calls = self.editor(None)
        editor.get_application = lambda: SimpleNamespace()
        editor.on_close_request(editor)
        self.assertEqual(editor.after_profiles, 1)


class FakeNote:
    """Gio.Notification has no getters, so record what is set on it."""

    def __init__(self, title):
        self.title = title
        self.body = ""
        self.priority = None
        self.buttons = []

    def set_body(self, body):
        self.body = body

    def set_priority(self, priority):
        self.priority = priority

    def set_default_action(self, action):
        self.default = action

    def add_button(self, label, action):
        self.buttons.append((label, action))


class StopRunThenTest(unittest.TestCase):
    """The editor's side of Stop and Quit."""

    def host(self, **state):
        from webstudio.ui.shell.run_stop import WindowRunStopMixin

        class Host(WindowRunStopMixin):
            def __init__(self):
                self.is_running = True
                self.run_complete = False
                self.run_failed_pending = False
                self.pause_cond = threading.Condition()
                self.is_paused = True
                self.stop_requested = False
                self.forced = 0
                self.failed_stops = 0
                self.debug_hidden = 0
                for key, value in state.items():
                    setattr(self, key, value)

            def _force_stop_active_work(self):
                self.forced += 1

            def _stop_failed_run(self):
                self.failed_stops += 1

            def _hide_debug_controls(self):
                self.debug_hidden += 1

        return Host()

    def test_a_run_that_is_over_calls_back_at_once(self):
        host = self.host(run_complete=True)
        calls = []
        host.stop_run_then(lambda: calls.append(1))
        self.assertEqual(calls, [1])
        self.assertFalse(host.stop_requested)
        self.assertIsNone(getattr(host, "_stop_then", None))

    def test_a_working_run_is_asked_to_stop(self):
        host = self.host()
        calls = []
        host.stop_run_then(lambda: calls.append(1))
        self.assertTrue(host.stop_requested)
        self.assertFalse(host.is_paused)
        self.assertEqual(host.forced, 1)
        self.assertEqual(host.debug_hidden, 1)
        self.assertEqual(calls, [])
        self.assertIsNotNone(host._stop_then)

    def test_a_run_waiting_for_a_decision_ends_now(self):
        host = self.host(run_failed_pending=True)
        host.stop_run_then(lambda: None)
        self.assertEqual(host.failed_stops, 1)
        self.assertFalse(host.stop_requested)
        self.assertIsNotNone(host._stop_then)

    def test_the_callback_runs_once_when_the_run_ends(self):
        host = self.host()
        calls = []
        host.stop_run_then(lambda: calls.append(1))
        with mock.patch("webstudio.ui.shell.run_stop.GLib.idle_add",
                        lambda function: function()):
            host._continue_after_stop()
            host._continue_after_stop()
        self.assertEqual(calls, [1])
        self.assertIsNone(host._stop_then)

    def test_without_a_pending_stop_nothing_is_scheduled(self):
        host = self.host()
        with mock.patch("webstudio.ui.shell.run_stop.GLib.idle_add") as idle:
            host._continue_after_stop()
        idle.assert_not_called()


def run_host():
    """A runner host with the widgets run mode touches, for GTK tests."""
    from gi.repository import Gtk

    from webstudio.ui.shell.report import WindowReportMixin
    from webstudio.ui.shell.runner import WindowRunnerMixin

    class Host(WindowRunnerMixin, WindowReportMixin):
        def __init__(self):
            self.is_running = True
            self.run_complete = False
            self.run_failed_pending = False
            self.failed_run_index = None
            self.failed_run_snapshot = None
            self.failed_run_error = None
            self.current_running_action = None
            self.pause_btn = Gtk.Button()
            self.play_again_btn = Gtk.Button()
            self.play_btn = Gtk.Button()
            self.recovery_box = Gtk.Box()
            self.debug_box = Gtk.Box()
            self.status_bar_box = Gtk.Box()
            self.status_label = Gtk.Label()
            self.status_bar_box.status_label = self.status_label
            self.variables = {"a": 1}
            self.runtime_variables = {}
            self.run_journal = None
            self.run_report = None
            self.webdriver_config = None
            self.ui_queue = queue.Queue()
            self.pause_cond = threading.Condition()
            self.is_paused = False
            self.stop_requested = False
            self.forced = 0
            self.rebuilt = 0
            self.recoveries = 0

        def get_application(self):
            return SimpleNamespace(run_notifier=None)

        def _force_stop_active_work(self):
            self.forced += 1

        def _start_recovery(self, *args, **kwargs):
            self.recoveries += 1

        def _notify_test_run_finished(self, event):
            pass

        def set_app_interactive(self, interactive):
            pass

        def refresh_journal_view(self):
            pass

        def rebuild_list_box(self):
            self.rebuilt += 1

    return Host()


@require_gtk
class RunEndContinuesQuitTest(unittest.TestCase):
    def test_leaving_run_mode_continues_a_pending_quit(self):
        host = run_host()
        calls = []
        host._stop_then = lambda: calls.append(1)
        with mock.patch("webstudio.ui.shell.run_stop.GLib.idle_add",
                        lambda function: function()):
            host._exit_run_mode("done")
        self.assertEqual(calls, [1])
        self.assertFalse(host.is_running)
        self.assertIsNone(host._stop_then)

    def test_a_successful_run_also_continues_a_pending_quit(self):
        host = run_host()
        calls = []
        host._stop_then = lambda: calls.append(1)
        with mock.patch("webstudio.ui.shell.run_stop.GLib.idle_add",
                        lambda function: function()):
            host._finish_run_success("done")
        self.assertEqual(calls, [1])
        self.assertIsNone(host._stop_then)

    def test_a_failure_while_a_quit_waits_ends_the_run_instead(self):
        host = run_host()
        # Even a project set to retry must not start another run under a
        # window that is on its way out.
        host.webdriver_config = {"on_run_end_fail": "retry"}
        calls = []
        host._stop_then = lambda: calls.append(1)
        host.ui_queue.put(RunFailed(
            message="boom", failed_index=None, snapshot={},
            failed_action=None))
        with mock.patch("webstudio.ui.shell.run_stop.GLib.idle_add",
                        lambda function: function()):
            host.process_ui_queue()
        self.assertEqual(calls, [1])
        self.assertEqual(host.recoveries, 0)
        self.assertFalse(host.run_failed_pending)
        self.assertFalse(host.is_running)
        self.assertIsNone(host._stop_then)


class BackgroundNoticeTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch(
            "webstudio.main.Gio.Notification.new", FakeNote)
        patcher.start()
        self.addCleanup(patcher.stop)
        # Exercise the GNotification path even on a Windows test host.
        patcher = mock.patch(
            "webstudio.platform.notifications.native_notifications_available",
            return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch(
            "webstudio.platform.notifications.notifications_available",
            return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch(
            "webstudio.platform.notifications.background_mode",
            return_value="portal")
        patcher.start()
        self.addCleanup(patcher.stop)

    def app(self, summary):
        from webstudio.main import WebStudioApp

        sent = []
        statuses = []

        class App:
            _notify_background = WebStudioApp._notify_background
            _runs_summary = WebStudioApp._runs_summary
            _background_portal_enabled = staticmethod(
                WebStudioApp._background_portal_enabled)

            def __init__(self):
                self._background_notice = None
                self._notified_background = False
                self.summary = summary

            def _runs_summary(self):
                return self.summary

            def send_notification(self, ident, note):
                sent.append((ident, note))

        app = App()
        app.sent, app.statuses = sent, statuses
        return app

    def notify(self, app):
        with mock.patch("webstudio.ui.background_portal.set_status",
                        app.statuses.append):
            app._notify_background()

    def test_with_nothing_running_the_notice_is_the_plain_one(self):
        app = self.app(RunsSummary())
        self.notify(app)
        body = app.sent[0][1].body
        self.assertTrue(body.startswith("It stays in the background"))
        self.assertEqual(app.statuses, ["Running in the background"])

    def test_running_flows_are_counted_in_the_notice_and_the_status(self):
        app = self.app(RunsSummary(working=2))
        self.notify(app)
        self.assertTrue(
            app.sent[0][1].body.startswith("2 flows running. "))
        self.assertEqual(app.statuses, ["2 flows running"])

    def test_the_same_notice_is_not_sent_twice(self):
        app = self.app(RunsSummary(working=1))
        self.notify(app)
        self.notify(app)
        self.assertEqual(len(app.sent), 1)

    def test_a_change_sends_it_again_under_the_same_id(self):
        app = self.app(RunsSummary(working=1))
        self.notify(app)
        app.summary = RunsSummary(working=1, attention=1)
        self.notify(app)
        self.assertEqual([i for i, _n in app.sent],
                         ["background", "background"])
        self.assertIn("needs your attention", app.sent[1][1].body)

    def test_needing_attention_raises_the_priority(self):
        from gi.repository import Gio

        app = self.app(RunsSummary(working=1))
        self.notify(app)
        app.summary = RunsSummary(attention=1)
        self.notify(app)
        self.assertEqual(app.sent[0][1].priority,
                         Gio.NotificationPriority.LOW)
        self.assertEqual(app.sent[1][1].priority,
                         Gio.NotificationPriority.NORMAL)

    def test_the_flows_finishing_goes_back_to_the_plain_notice(self):
        app = self.app(RunsSummary(working=1))
        self.notify(app)
        app.summary = RunsSummary()
        self.notify(app)
        self.assertEqual(len(app.sent), 2)
        self.assertTrue(app.sent[1][1].body.startswith("It stays"))

    def test_an_active_flow_notice_keeps_the_tray_balloon(self):
        app = self.app(RunsSummary())
        app.run_notifier = SimpleNamespace(
            has_active_notice=lambda: True)
        app._background_notice = ("old", False)
        tray = SimpleNamespace(notify=mock.Mock())
        with mock.patch(
                "webstudio.platform.notifications.native_notifications_available",
                return_value=True), mock.patch(
                    "webstudio.platform.notifications.get_native_notifier",
                    return_value=tray):
            app._notify_background()
        tray.notify.assert_not_called()
        self.assertIsNone(app._background_notice)


@require_gtk
class SourceTest(unittest.TestCase):
    def test_the_background_follows_the_registry_only_while_it_lasts(self):
        source = (REPO_ROOT / "webstudio" / "main.py").read_text(
            encoding="utf-8")
        self.assertIn("self._follow_runs_in_background()", source)
        self.assertIn("self._unfollow_runs()", source)


if __name__ == "__main__":
    unittest.main()
