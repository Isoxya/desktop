# -*- coding: utf-8 -*-
"""UX-22: the run status bar uses a theme colour for each outcome."""

import threading
import unittest

from tests.support import REPO_ROOT, require_gtk
from webstudio.app.run_outcome import (
    FAILED, RUNNING, STOPPED, SUCCESS, class_for_outcome,
    outcome_for_failed_event, outcome_for_finished, should_auto_exit,
)


class RunOutcomeHelperTest(unittest.TestCase):
    def test_each_outcome_has_a_class(self):
        self.assertEqual(class_for_outcome(RUNNING), "run-running")
        self.assertEqual(class_for_outcome(SUCCESS), "run-success")
        self.assertEqual(class_for_outcome(FAILED), "run-failed")
        self.assertEqual(class_for_outcome(STOPPED), "run-stopped")

    def test_unknown_outcome_falls_back_to_running(self):
        self.assertEqual(class_for_outcome(""), "run-running")
        self.assertEqual(class_for_outcome("nonsense"), "run-running")

    def test_a_finished_run_without_error_is_success(self):
        self.assertEqual(outcome_for_finished(), SUCCESS)
        self.assertEqual(
            outcome_for_finished(stopped=False, error=None, status="success"),
            SUCCESS)

    def test_a_stopped_run_is_stopped(self):
        self.assertEqual(
            outcome_for_finished(stopped=True, error=RuntimeError("boom")),
            STOPPED)

    def test_an_error_makes_the_finish_failed(self):
        self.assertEqual(
            outcome_for_finished(error=RuntimeError("boom")), FAILED)

    def test_a_failed_status_makes_the_finish_failed(self):
        self.assertEqual(outcome_for_finished(status="failed"), FAILED)

    def test_a_failed_event_is_failed(self):
        self.assertEqual(outcome_for_failed_event(), FAILED)
        self.assertEqual(
            outcome_for_failed_event(error=RuntimeError("boom")), FAILED)

    def test_only_a_success_exits_run_mode(self):
        self.assertTrue(should_auto_exit(SUCCESS))
        self.assertFalse(should_auto_exit(FAILED))
        self.assertFalse(should_auto_exit(STOPPED))
        self.assertFalse(should_auto_exit(RUNNING))

    def test_close_after_run_disables_auto_exit(self):
        self.assertFalse(should_auto_exit(SUCCESS, close_after=True))


class StatusBarStyleTest(unittest.TestCase):
    def test_status_bar_css_defines_every_outcome(self):
        source = (REPO_ROOT / "webstudio" / "ui" / "shell" /
                  "style_panels.py").read_text(encoding="utf-8")
        for css_class in (
                "run-running", "run-success", "run-failed", "run-stopped"):
            self.assertIn(f".status-bar.{css_class}", source)

    def test_status_bar_css_uses_theme_colours(self):
        source = (REPO_ROOT / "webstudio" / "ui" / "shell" /
                  "style_panels.py").read_text(encoding="utf-8")
        for colour in (
                "@accent_color", "@success_color", "@error_color",
                "@warning_color"):
            self.assertIn(colour, source)

    def test_a_running_status_bar_has_no_accent_tint(self):
        source = (REPO_ROOT / "webstudio" / "ui" / "shell" /
                  "style_panels.py").read_text(encoding="utf-8")
        block = source.split(".status-bar.run-running {", 1)[1].split(
            "}", 1)[0]
        self.assertNotIn("@accent_color", block)
        self.assertIn("rgba(0, 0, 0, 0.06)", block)

    def test_the_editor_uses_the_shared_helper(self):
        source = (REPO_ROOT / "webstudio" / "ui" / "shell" /
                  "runner.py").read_text(encoding="utf-8")
        self.assertIn("set_status_bar_outcome", source)

    def test_the_status_bar_does_not_show_an_outcome_icon(self):
        source = (REPO_ROOT / "webstudio" / "ui" / "shell" /
                  "status_bar.py").read_text(encoding="utf-8")
        self.assertNotIn("status_outcome_icon", source)
        self.assertNotIn("_OUTCOME_ICONS", source)

    def test_play_again_uses_a_replay_icon_instead_of_play(self):
        source = (REPO_ROOT / "webstudio" / "ui" / "shell" /
                  "status_bar.py").read_text(encoding="utf-8")
        self.assertIn(
            'host.play_again_btn.set_icon_name(Icon.REFRESH)', source)
        self.assertNotIn(
            'host.play_again_btn.set_icon_name(Icon.RUN)', source)

    def test_success_clears_the_run_button_icon(self):
        source = (REPO_ROOT / "webstudio" / "ui" / "shell" /
                  "runner.py").read_text(encoding="utf-8")
        self.assertIn('self.play_btn.set_icon_name("")', source)
        self.assertNotIn(
            'self.play_btn.set_icon_name(Icon.SUCCESS)', source)

    def test_command_history_uses_its_own_glyph(self):
        source = (REPO_ROOT / "webstudio" / "ui" / "shell" /
                  "status_bar.py").read_text(encoding="utf-8")
        history = source[source.index("host.history_btn"):
                         source.index(
                             "host.status_bar_box.append(host.history_btn)")]
        self.assertIn("icon_name=Icon.HISTORY", history)
        report = source[source.index("host.report_btn"):
                        source.index(
                            "host.status_bar_box.append(host.report_btn)")]
        self.assertIn("icon_name=Icon.RECENT", report)

    def test_the_manager_has_no_status_bar_of_its_own(self):
        # Each project card shows its own run instead.
        source = (REPO_ROOT / "webstudio" / "projects" / "ui" /
                  "run_cards.py").read_text(encoding="utf-8")
        self.assertNotIn("build_run_status_bar", source)
        self.assertNotIn("set_status_bar_outcome", source)

    def test_editor_resets_the_outcome_when_a_run_starts(self):
        source = (REPO_ROOT / "webstudio" / "ui" / "shell" /
                  "runner.py").read_text(encoding="utf-8")
        started = source.index("isinstance(event, RunStarted)")
        call = source.index("set_status_bar_outcome", started)
        self.assertLess(started, call)


@require_gtk
class FailedRunStatusTest(unittest.TestCase):
    def test_failure_message_stays_on_the_status_bar_without_a_toast(self):
        from gi.repository import Gtk

        from webstudio.ui.shell.runner import WindowRunnerMixin

        class ToastOverlay:
            def __init__(self):
                self.toasts = []

            def add_toast(self, toast):
                self.toasts.append(toast)

        class Host(WindowRunnerMixin):
            def __init__(self):
                self.is_running = False
                self.run_complete = True
                self.run_failed_pending = False
                self.failed_run_index = None
                self.failed_run_snapshot = None
                self.failed_run_error = None
                self.pause_btn = Gtk.Button()
                self.play_again_btn = Gtk.Button()
                self.play_btn = Gtk.Button()
                self.recovery_box = Gtk.Box()
                self.debug_box = Gtk.Box()
                self.status_bar_box = Gtk.Box()
                self.status_label = Gtk.Label()
                self.status_bar_box.status_label = self.status_label
                self.toast_overlay = ToastOverlay()
                self.current_running_action = None
                self.pause_cond = threading.Condition()
                self.is_paused = False

            def refresh_journal_view(self):
                pass

        host = Host()
        host._enter_failed_state(
            0, {"name": "Click"}, None, RuntimeError("boom"),
            "Execution failed: boom")

        self.assertEqual(
            host.status_label.get_text(), "Execution failed: boom")
        self.assertEqual(
            host._status_error_text, "Execution failed: boom")
        self.assertTrue(host.status_label.get_visible())
        self.assertTrue(host.status_bar_box.has_css_class("run-failed"))
        self.assertEqual(host.toast_overlay.toasts, [])


@require_gtk
class StatusBarOutcomeTest(unittest.TestCase):
    def _bar(self):
        from gi.repository import Gtk

        from webstudio.ui.shell.status_bar import set_status_bar_outcome

        bar = Gtk.Box()
        bar.status_label = Gtk.Label()
        return bar, set_status_bar_outcome

    def test_status_bar_replaces_the_previous_outcome(self):
        bar, set_outcome = self._bar()

        set_outcome(bar, SUCCESS)
        self.assertTrue(bar.has_css_class("run-success"))
        set_outcome(bar, FAILED)
        self.assertTrue(bar.has_css_class("run-failed"))
        self.assertFalse(bar.has_css_class("run-success"))
        self.assertFalse(bar.has_css_class("run-running"))

    def test_status_bar_sets_a_matching_tooltip(self):
        bar, set_outcome = self._bar()

        set_outcome(bar, STOPPED)

        tooltip = bar.status_label.get_tooltip_text()
        self.assertTrue(tooltip)
        self.assertIn("stop", tooltip.lower())


if __name__ == "__main__":
    unittest.main()
