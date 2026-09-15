# -*- coding: utf-8 -*-
"""A file that is not a project must fail instead of opening a blank one."""

import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from webstudio.project import StateLoadError, load_app_state, save_app_state
from webstudio.projects.importing import ProjectImporter
from webstudio.settings.defaults import DEFAULT_PROJECT_CONFIG, DEFAULT_VARIABLES


class BrokenProjectStructureTest(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary.cleanup)
        self.path = Path(self._temporary.name) / "project.webstudio"

    def load(self, payload):
        if isinstance(payload, str):
            self.path.write_text(payload, encoding="utf-8")
        else:
            self.path.write_text(json.dumps(payload), encoding="utf-8")
        return load_app_state(
            str(self.path), DEFAULT_VARIABLES, DEFAULT_PROJECT_CONFIG)

    def test_empty_json_object_is_rejected(self):
        # A random JSON document must not turn into an empty project.
        with self.assertRaises(StateLoadError):
            self.load({})

    def test_object_without_actions_is_rejected(self):
        with self.assertRaises(StateLoadError):
            self.load({"variables": {"name": "value"}})

    def test_null_actions_is_rejected(self):
        with self.assertRaises(StateLoadError):
            self.load({"actions": None})

    def test_actions_must_be_a_list(self):
        with self.assertRaises(StateLoadError):
            self.load({"actions": "not a list"})

    def test_a_real_empty_project_still_loads(self):
        self.assertTrue(save_app_state(
            str(self.path), [], {"kept": "yes"}, DEFAULT_PROJECT_CONFIG))
        actions, variables, *_ = load_app_state(
            str(self.path), DEFAULT_VARIABLES, DEFAULT_PROJECT_CONFIG)
        self.assertEqual(actions, [])
        self.assertEqual(variables["kept"], "yes")


class ImportValidationTest(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary.cleanup)
        self.root = Path(self._temporary.name)
        self.library = self.root / "library"
        self.source = self.root / "broken.webstudio"
        self.toasts = []
        self.errors = []
        self.opened = []

    def _importer(self):
        return ProjectImporter(
            None,
            None,
            on_done=lambda *args: self.opened.append(args),
            on_error=lambda heading, body: self.errors.append((heading, body)),
            toast=self.toasts.append,
            library_dir=str(self.library),
        )

    def test_json_object_that_is_not_a_project_is_not_imported(self):
        self.source.write_text("{}", encoding="utf-8")

        self._importer().start_with_path(str(self.source))

        self.assertTrue(self.errors)
        self.assertTrue(self.toasts)
        self.assertEqual(self.opened, [])
        self.assertFalse(
            (self.library / self.source.name).exists())

    def test_project_without_actions_is_not_imported(self):
        self.source.write_text(
            json.dumps({"variables": {"name": "value"}}), encoding="utf-8")

        self._importer().start_with_path(str(self.source))

        self.assertTrue(self.errors)
        self.assertEqual(self.opened, [])

    def test_archive_with_non_project_json_is_not_imported(self):
        with zipfile.ZipFile(self.source, "w") as archive:
            archive.writestr("project.json", json.dumps({}))

        self._importer().start_with_path(str(self.source))

        self.assertTrue(self.errors)
        self.assertEqual(self.opened, [])
        self.assertFalse((self.library / self.source.name).exists())

    def test_valid_empty_project_still_imports(self):
        self.assertTrue(save_app_state(
            str(self.source), [], {}, DEFAULT_PROJECT_CONFIG))

        self._importer().start_with_path(str(self.source))

        self.assertEqual(self.errors, [])
        self.assertEqual(len(self.opened), 1)
        self.assertTrue((self.library / self.source.name).exists())


if __name__ == "__main__":
    unittest.main()
