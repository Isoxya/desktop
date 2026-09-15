# -*- coding: utf-8 -*-
"""UX-23: a successful project-manager run returns to the project list."""

import unittest
from unittest.mock import patch

from tests.support import REPO_ROOT, require_gtk
from webstudio.app.run_outcome import FAILED, STOPPED, SUCCESS


class ProjectRunSourceTest(unittest.TestCase):
    def setUp(self):
        self.root = REPO_ROOT / "webstudio"
        self.run_view = (self.root / "projects" / "ui" /
                         "run_view.py").read_text(encoding="utf-8")
        self.manager = (self.root / "projects" / "ui" /
                        "manager.py").read_text(encoding="utf-8")

    def test_success_auto_exit_is_scheduled_on_idle(self):
        self.assertIn("should_auto_exit", self.run_view)
        self.assertIn("GLib.idle_add(self._restore_run_mode)", self.run_view)

    def test_success_is_remembered_by_project_path(self):
        self.assertIn("_last_run_outcomes", self.run_view)
        self.assertIn("outcomes[path] = SUCCESS", self.run_view)

    def test_project_play_button_shows_the_success_marker(self):
        self.assertIn("object-select-symbolic", self.run_view)
        self.assertIn('"run-success"', self.run_view)
        self.assertIn("Last run succeeded", self.run_view)

    def test_refreshing_the_project_list_clears_the_marker(self):
        refresh = self.manager.index("def refresh_projects_list")
        clear = self.manager.index("outcomes.clear()", refresh)
        self.assertGreater(clear, refresh)

    def test_starting_a_run_clears_that_projects_marker(self):
        start = self.run_view.index("def _enter_run_mode")
        clear = self.run_view.index("outcomes.pop(", start)
        self.assertGreater(clear, start)

    def test_final_journal_row_is_written_before_the_idle_exit(self):
        finished = self.run_view.index("isinstance(event, RunFinished)")
        journal = self.run_view.index("_append_journal", finished)
        idle = self.run_view.index(
            "GLib.idle_add(self._restore_run_mode)", finished)
        self.assertLess(journal, idle)


@require_gtk
class ProjectRunBadgeTest(unittest.TestCase):
    def _host(self, path="/tmp/example.webstudio"):
        from webstudio.projects.ui.run_view import ProjectRunHostMixin

        class FakeRow:
            pass

        class Host(ProjectRunHostMixin):
            pass

        host = Host()
        row = FakeRow()
        row._ws_project_path = path
        row._ws_play_button = self._button()
        host.list_box = [row]
        return host, row, path

    @staticmethod
    def _button():
        from gi.repository import Gtk

        return Gtk.Button(icon_name="media-playback-start-symbolic",
                          tooltip_text="Run this project in the browser panel")

    def test_success_changes_the_play_button(self):
        host, row, path = self._host()

        host._apply_project_run_badge(path, SUCCESS)

        button = row._ws_play_button
        self.assertEqual(button.get_icon_name(), "object-select-symbolic")
        self.assertTrue(button.has_css_class("run-success"))
        self.assertIn("succeeded", button.get_tooltip_text().lower())

    def test_clearing_the_marker_restores_the_play_button(self):
        host, row, path = self._host()
        host._apply_project_run_badge(path, SUCCESS)

        host._clear_project_run_badge(path)

        button = row._ws_play_button
        self.assertEqual(
            button.get_icon_name(), "media-playback-start-symbolic")
        self.assertFalse(button.has_css_class("run-success"))
        self.assertIn("run this project", button.get_tooltip_text().lower())

    def test_badge_is_ignored_for_other_projects(self):
        host, row, _path = self._host()
        host._apply_project_run_badge("/tmp/other.webstudio", SUCCESS)
        self.assertFalse(row._ws_play_button.has_css_class("run-success"))


@require_gtk
class RunFinishedExitTest(unittest.TestCase):
    """Exercise the event classifier without building real manager widgets."""

    class _Label:
        def __init__(self):
            self.text = ""
            self.tooltip = None

        def set_text(self, text):
            self.text = text

        def set_tooltip_text(self, text):
            self.tooltip = text

    class _StatusBar:
        def __init__(self):
            self.classes = set()
            self.status_label = RunFinishedExitTest._Label()

        def add_css_class(self, name):
            self.classes.add(name)

        def remove_css_class(self, name):
            self.classes.discard(name)

    def _host(self):
        from webstudio.projects.ui.run_view import ProjectRunHostMixin

        class Host(ProjectRunHostMixin):
            def __init__(self):
                self.status_label = RunFinishedExitTest._Label()
                self.status_bar_box = RunFinishedExitTest._StatusBar()
                self._last_run_outcomes = {}
                self._current_project_path = "/tmp/example.webstudio"
                self._run_exit_after = False
                self._close_after_run = False
                self._run_failed_pending = False
                self.journal = []
                self.journal_status = None
                self.badge = None

            def _append_journal(self, text, status="running"):
                self.journal.append((text, status))

            def _set_journal_status(self, status, text):
                self.journal_status = (status, text)

            def _clear_running_project(self):
                pass

            def _apply_project_run_badge(self, path, outcome):
                self.badge = (path, outcome)

            def _restore_run_mode(self):
                self.restored = True

        return Host()

    def test_success_schedules_an_idle_return(self):
        from webstudio.app.events import RunFinished
        from webstudio.projects.ui import run_view

        host = self._host()
        with patch.object(run_view.GLib, "idle_add") as idle:
            host._handle_run_event(
                RunFinished("done", status="success"))

        idle.assert_called_once_with(host._restore_run_mode)
        self.assertEqual(host._last_run_outcomes[host._current_project_path],
                         SUCCESS)
        self.assertEqual(host.badge, (host._current_project_path, SUCCESS))
        self.assertIn("run-success", host.status_bar_box.classes)

    def test_failure_does_not_leave_run_mode(self):
        from webstudio.app.events import RunFinished
        from webstudio.projects.ui import run_view

        host = self._host()
        with patch.object(run_view.GLib, "idle_add") as idle:
            host._handle_run_event(
                RunFinished("boom", status="failed", error=RuntimeError("x")))

        idle.assert_not_called()
        self.assertNotIn(host._current_project_path, host._last_run_outcomes)
        self.assertIn("run-failed", host.status_bar_box.classes)

    def test_stop_does_not_leave_run_mode(self):
        from webstudio.app.events import RunFinished
        from webstudio.projects.ui import run_view

        host = self._host()
        with patch.object(run_view.GLib, "idle_add") as idle:
            host._handle_run_event(
                RunFinished("stopped", stopped=True, status="stopped"))

        idle.assert_not_called()
        self.assertIn("run-stopped", host.status_bar_box.classes)

    def test_failed_event_themes_the_status_bar(self):
        from webstudio.app.events import RunFailed
        from webstudio.projects.ui import run_view

        host = self._host()
        with patch.object(run_view.GLib, "idle_add") as idle:
            host._handle_run_event(RunFailed("boom"))

        idle.assert_not_called()
        self.assertIn("run-failed", host.status_bar_box.classes)


if __name__ == "__main__":
    unittest.main()
