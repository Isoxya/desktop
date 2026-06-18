# -*- coding: utf-8 -*-
"""The palette's suggestion engine is headless and reads the command schema."""

import unittest

from webstudio.command_palette.completions import CommandCompletionsMixin
from webstudio.command_palette.sources import project_settings, variables
from webstudio.settings.defaults import DEFAULT_WEBDRIVER_CONFIG


class FakePalette(CommandCompletionsMixin):
    def __init__(self):
        self.actions = [{
            "id": "a1", "name": "Open_URL", "children": None,
            "url": "https://example.com",
        }]
        self.variables = {"cfg": {"email": "a@b.c"}, "count": 1}
        self.subflows = [{
            "id": "s1", "name": "Log in",
            "variables": {"user": "", "remember": True},
            "actions": [],
        }]
        self.webdriver_config = dict(DEFAULT_WEBDRIVER_CONFIG)
        self.project_locked = False

    def project_name(self):
        return "demo"

    def edits_locked(self):
        return self.project_locked


class CompletionTest(unittest.TestCase):
    def setUp(self):
        self.palette = FakePalette()

    def test_kinds_verbs_and_action_names_come_from_the_definitions(self):
        self.assertEqual(
            [entry[0] for entry in self.palette._command_entries([])],
            ["actions", "variables", "edit", "settings", "subflows"])
        self.assertEqual(
            [entry[0] for entry in self.palette._command_entries(["actions"])],
            ["add", "edit", "delete", "parent", "unparent",
             "move_above", "move_under", "move_up", "move_down"])
        self.assertIn(
            "Open_URL",
            [entry[0] for entry in self.palette._command_entries(
                ["actions", "add"], "actions\\add\\", "")])

    def test_variable_and_setting_sources_read_the_live_project(self):
        names = [entry[0] for entry in variables.variable_choice_entries(
            self.palette, "")]
        self.assertEqual(names, ["cfg", "cfg.email", "count"])

        values = [entry[0] for entry in project_settings.project_setting_value_entries(
            self.palette, {}, "default_selector", "", False)]
        self.assertEqual(values[0], DEFAULT_WEBDRIVER_CONFIG["default_selector"])

    def test_a_setting_value_completion_is_narrowed_by_its_key(self):
        entries = self.palette._command_entries(
            ["settings", "set"], "settings\\set\\default_selector=",
            "default_selector=")
        self.assertEqual(
            [entry[0] for entry in entries],
            ["XPath", "CSS Selector", "ID", "Class Name", "Name", "Tag Name"])

    def test_subflow_references_come_from_the_project(self):
        entries = self.palette._command_entries(
            ["subflows", "delete"], "subflows\\delete\\", "")
        self.assertEqual([entry[0] for entry in entries], ["Log in"])
        self.assertIn("2 input(s)", entries[0][1])
        extractable = self.palette._command_entries(
            ["subflows", "extract"], "subflows\\extract\\", "")
        self.assertEqual([entry[0] for entry in extractable], ["a1"])

    def test_the_run_row_appears_only_for_a_complete_command(self):
        self.assertIsNone(self.palette._command_that_can_run(
            "actions\\add\\Open_URL"))
        self.assertIsNotNone(self.palette._command_that_can_run(
            "actions\\add\\Open_URL\\url=https://example.com"))
        self.assertIsNotNone(self.palette._command_that_can_run("edit\\save"))


if __name__ == "__main__":
    unittest.main()
