# -*- coding: utf-8 -*-
"""Per-machine project automation state and its settings-file round trip."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from isoxya.settings import project_automation, storage


class ProjectAutomationTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = os.path.join(
            self.directory.name, "app_settings.json")
        self.patch = patch.object(storage, "APP_SETTINGS_PATH", self.path)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def write_settings(self, data):
        Path(self.path).write_text(
            json.dumps(data), encoding="utf-8")

    def settings(self):
        return json.loads(Path(self.path).read_text(encoding="utf-8"))

    def test_a_new_project_is_enabled_by_default(self):
        path = os.path.join(self.directory.name, "new.isy")
        self.assertTrue(project_automation.is_project_enabled(path))
        self.assertEqual(
            project_automation.load_project_automation(),
            {"disabled_projects": []})
        self.assertFalse(os.path.exists(self.path))

    def test_disabling_preserves_unrelated_settings_sections(self):
        path = os.path.join(self.directory.name, "paused.isy")
        self.write_settings({
            "ai_config": {"provider": "google"},
            "recent_projects": ["/tmp/Demo.isy"],
            "project_automation": {"future_setting": "keep"},
        })

        self.assertTrue(
            project_automation.set_project_enabled(path, False))

        data = self.settings()
        self.assertEqual(data["ai_config"], {"provider": "google"})
        self.assertEqual(data["recent_projects"], ["/tmp/Demo.isy"])
        self.assertEqual(
            data["project_automation"]["future_setting"], "keep")
        self.assertEqual(
            data["project_automation"]["disabled_projects"],
            [os.path.abspath(path)])
        self.assertFalse(project_automation.is_project_enabled(path))

    def test_paths_are_stored_canonically(self):
        path = os.path.join(
            self.directory.name, "folder", "..", "canonical.isy")
        canonical = os.path.abspath(path)
        self.assertTrue(
            project_automation.set_project_enabled(path, False))
        self.assertFalse(
            project_automation.is_project_enabled(canonical))
        self.assertEqual(
            self.settings()["project_automation"]["disabled_projects"],
            [canonical])

    def test_enabling_again_removes_the_entry(self):
        path = os.path.join(self.directory.name, "enabled.isy")
        project_automation.set_project_enabled(path, False)
        self.assertTrue(
            project_automation.set_project_enabled(path, True))
        self.assertTrue(project_automation.is_project_enabled(path))
        self.assertEqual(
            self.settings()["project_automation"]["disabled_projects"], [])

    def test_rename_moves_a_disabled_entry(self):
        old = os.path.join(self.directory.name, "old.isy")
        new = os.path.join(self.directory.name, "new.isy")
        project_automation.set_project_enabled(old, False)

        self.assertTrue(project_automation.migrate_project(old, new))

        self.assertTrue(project_automation.is_project_enabled(old))
        self.assertFalse(project_automation.is_project_enabled(new))
        self.assertEqual(
            self.settings()["project_automation"]["disabled_projects"],
            [os.path.abspath(new)])

    def test_forgetting_a_disabled_project_removes_its_entry(self):
        path = os.path.join(self.directory.name, "gone.isy")
        project_automation.set_project_enabled(path, False)

        self.assertTrue(project_automation.forget_project(path))

        self.assertTrue(project_automation.is_project_enabled(path))
        self.assertEqual(
            self.settings()["project_automation"]["disabled_projects"], [])

    def test_an_empty_path_does_not_change_the_setting(self):
        self.assertFalse(project_automation.set_project_enabled("", False))
        self.assertFalse(project_automation.forget_project(""))
        self.assertTrue(project_automation.is_project_enabled(""))
        self.assertFalse(os.path.exists(self.path))


if __name__ == "__main__":
    unittest.main()
