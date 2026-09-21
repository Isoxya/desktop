# -*- coding: utf-8 -*-
"""UX-03: libraries refresh when files appear."""

import tempfile
import unittest
from pathlib import Path

from tests.support import require_gtk
from webstudio.project.persistence import save_app_state
from webstudio.project.subflows import import_subflow_file, load_library
from webstudio.projects import recent as recent_projects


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
        project = _make_project(self.directory / "fresh.webstudio")

        self.assertIn(project, recent_projects.visible_projects(
            str(self.directory)))

    def test_subflow_import_refreshes_library(self):
        project = _make_project(self.directory / "source.webstudio")
        library = self.directory / "subflows"
        library.mkdir()

        self.assertEqual(load_library(str(library)), [])
        import_subflow_file(project, directory=str(library))

        names = [item.get("name") for item in load_library(str(library))]
        self.assertIn("source", names)


class ManagerRefreshGtkTest(unittest.TestCase):
    @require_gtk
    def test_project_manager_refreshes_on_map(self):
        from unittest import mock

        from webstudio.projects.ui import manager as manager_module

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
                    Path(self._temporary.name) / "appeared.webstudio")
                initial.append(project)
                window.refresh_projects_list()
                self.assertIsNotNone(window.list_box.get_first_child())
            finally:
                window.destroy()

    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()

    def tearDown(self):
        self._temporary.cleanup()


if __name__ == "__main__":
    unittest.main()
