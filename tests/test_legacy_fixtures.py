# -*- coding: utf-8 -*-
"""Golden tests for projects written before the hardening work."""

import json
import os
import queue
import tempfile
import unittest
from pathlib import Path

from tests.support import FIXTURES
from webstudio.actions.runtime.interpreter import execute_actions
from webstudio.project import (
    SCHEMA_VERSION, StateLoadError, load_app_state, save_app_state,
)
from webstudio.project.archive import read_archive
from webstudio.settings.defaults import DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG


class FakeWindow:
    def __init__(self):
        self.webdriver_config = {"wait_timeout": 1, "max_loop_iterations": 100}
        self.ui_queue = queue.Queue()
        self.active_driver = None
        self.active_process = None
        self.stop_requested = False
        self.messages = []

    def check_pause_and_stop(self):
        return self.stop_requested

    def log_message(self, message):
        self.messages.append(message)


class LegacyFixtureTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)

    def load(self, name):
        path = FIXTURES / "legacy" / name
        return load_app_state(
            str(path), DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG)

    def run_actions(self, actions, variables):
        window = FakeWindow()
        execute_actions(window, actions, variables, None)
        return variables

    def test_old_conditions_still_run(self):
        actions, variables, *_ = self.load("old_conditions.webstudio")
        variables = self.run_actions(actions, variables)
        self.assertEqual(variables["branch"], "yes")
        self.assertEqual(variables["big"], "no")

    def test_old_math_still_runs(self):
        actions, variables, *_ = self.load("old_math.webstudio")
        variables = self.run_actions(actions, variables)
        self.assertEqual(variables["total"], 13)
        self.assertEqual(variables["product"], 20)
        self.assertEqual(variables["difference"], 6)

    def test_try_catch_finally_still_runs(self):
        actions, variables, *_ = self.load("try_catch_finally.webstudio")
        variables = self.run_actions(actions, variables)
        self.assertEqual(variables["caught"], "yes")
        self.assertEqual(variables["finished"], "yes")
        self.assertIn("out of range", variables["problem"])

    def test_list_and_dictionary_actions_still_run(self):
        actions, variables, *_ = self.load("list_dictionary.webstudio")
        variables = self.run_actions(actions, variables)
        self.assertEqual(variables["data"], {"name": "Alice", "role": "admin"})
        self.assertEqual(variables["role"], "admin")
        self.assertEqual(variables["second"], "second")

    def test_python_code_receives_variables_and_driver(self):
        actions, variables, *_ = self.load("python_variables.webstudio")
        variables = self.run_actions(actions, variables)
        self.assertEqual(variables["python_made"], 42)
        self.assertIs(variables["driver_seen"], True)
        self.assertEqual(variables["after"], 42)

    def test_renamed_and_missing_references_still_load_and_run(self):
        actions, variables, *_ = self.load("variable_references.webstudio")
        self.assertEqual(actions[0]["name"], "Set_Variable")
        self.assertEqual(actions[3]["name"], "Save_Variable")
        variables = self.run_actions(actions[:3], variables)
        self.assertEqual(variables["copy"], "first")
        self.assertEqual(variables["nested"], "Alice")
        self.assertEqual(variables["missing"], "@no_such_variable")

    def test_complex_reference_fixture_loads(self):
        actions, variables, config, *_ = self.load(
            "complex_reference_workflow.webstudio")
        names = [action["name"] for action in actions]
        self.assertIn("Open_URL", names)
        self.assertIn("While_Loop", names)
        self.assertIn("Try_Catch", names)
        self.assertEqual(config["max_loop_iterations"], 100)
        self.assertEqual(config["run_timeout"], 300)
        self.assertEqual(variables["username"], "demo")


class SchemaMigrationTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = os.path.join(self.directory.name, "project.webstudio")

    def test_missing_version_migrates_and_is_saved(self):
        source = FIXTURES / "legacy" / "old_conditions.webstudio"
        actions, variables, config, *_ = load_app_state(
            str(source), DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG)
        self.assertTrue(save_app_state(self.path, actions, variables, config))
        saved, _manifest = read_archive(self.path)
        self.assertEqual(saved["schema_version"], SCHEMA_VERSION)

    def test_newer_schema_is_refused(self):
        Path(self.path).write_text(json.dumps({
            "schema_version": SCHEMA_VERSION + 1,
            "actions": [],
            "variables": {},
            "webdriver_config": {},
        }), encoding="utf-8")
        with self.assertRaises(StateLoadError):
            load_app_state(
                self.path, DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG)


if __name__ == "__main__":
    unittest.main()
