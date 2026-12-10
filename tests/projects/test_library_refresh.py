# -*- coding: utf-8 -*-
"""UX-03: the project library refreshes when files appear."""

import tempfile
import unittest
from pathlib import Path

from tests.support import require_gtk
from isoxya.projects.core.persistence import save_app_state
from isoxya.projects import recent as recent_projects


def _make_project(path):
    save_app_state(str(path), [], {}, {})
    return str(path)


class LibraryRefreshTest(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.directory = Path(self._temporary.name)

    def tearDown(self):
        self._temporary.cleanup()

    def test_import_without_open_appears_in_library(self):
        project = _make_project(self.directory / "fresh.isy")

        self.assertIn(project, recent_projects.visible_projects(
            str(self.directory)))

class ManagerRefreshGtkTest(unittest.TestCase):
    @require_gtk
    def test_project_manager_refreshes_on_map(self):
        from unittest import mock

        from isoxya.ui.projects import manager as manager_module

        initial = []
        with mock.patch.object(
                manager_module.recent_projects, "visible_projects",
                return_value=initial):
            window = manager_module.ProjectsDialog(
                None, standalone=True, application=None)
            try:
                self.assertEqual(
                    window.list_box.get_first_child(), None)

                project = _make_project(
                    Path(self._temporary.name) / "appeared.isy")
                initial.append(project)
                window.refresh_projects_list()
                self.assertIsNotNone(window.list_box.get_first_child())
            finally:
                window.destroy()

    @require_gtk
    def test_automation_switch_saves_without_opening_the_project(self):
        from unittest import mock

        from isoxya.settings import project_automation, storage
        from isoxya.ui.projects import manager as manager_module

        project = _make_project(
            Path(self._temporary.name) / "paused.isy")
        settings_path = Path(self._temporary.name) / "app_settings.json"
        with mock.patch.object(
                storage, "APP_SETTINGS_PATH", str(settings_path)), \
                mock.patch.object(
                    manager_module.recent_projects, "visible_projects",
                    return_value=[project]):
            window = manager_module.ProjectsDialog(
                None, standalone=True, application=None)
            try:
                row = window.list_box.get_first_child()
                switch = row._ws_automation_switch
                self.assertTrue(switch.get_active())
                self.assertFalse(hasattr(row, "_ws_automation_badge"))

                opened = []
                window.on_edit_project = opened.append
                with mock.patch.object(
                        window, "_refresh_automatic_runs") as refresh:
                    switch.set_active(False)

                self.assertEqual(opened, [])
                self.assertFalse(switch.get_active())
                self.assertFalse(
                    project_automation.is_project_enabled(project))
                refresh.assert_called_once_with()
                self.assertTrue(row._ws_play_button.get_sensitive())

                row.emit("activated")
                self.assertEqual(opened, [project])
            finally:
                window.destroy()

    @require_gtk
    def test_activating_a_project_card_opens_its_project(self):
        from unittest import mock

        from isoxya.ui.projects import manager as manager_module

        project = _make_project(
            Path(self._temporary.name) / "open-me.isy")
        with mock.patch.object(
                manager_module.recent_projects, "visible_projects",
                return_value=[project]):
            window = manager_module.ProjectsDialog(
                None, standalone=True, application=None)
            try:
                row = window.list_box.get_first_child()
                self.assertIsNotNone(row)
                self.assertTrue(row.get_activatable())
                opened = []
                window.on_edit_project = opened.append
                row.emit("activated")
                self.assertEqual(opened, [project])
            finally:
                window.destroy()

    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()

    def tearDown(self):
        self._temporary.cleanup()


if __name__ == "__main__":
    unittest.main()
