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
        self.webdriver_config = dict(DEFAULT_WEBDRIVER_CONFIG)
        self.project_locked = False
        self.state_file_path = "/tmp/demo.webstudio"
        self.subflows = [
            {"id": "Log in", "name": "Log in", "path": "/tmp/Log in.webstudio",
             "subflow_description": "Signs the user in.",
             "subflow_protected": False},
            {"id": "Secret", "name": "Secret",
             "path": "/tmp/Secret.webstudio",
             "subflow_description": "Protected helper.",
             "subflow_protected": True},
        ]
        self.subflow_description = ""
        self.subflow_protected = False
        self.subflow_inputs = None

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
             "move_above", "move_under"])
        self.assertEqual(
            [entry[0] for entry in self.palette._command_entries(["subflows"])],
            ["switch_to", "switch_back", "new", "extract", "rename",
             "delete"])
        self.assertIn(
            "Open_URL",
            [entry[0] for entry in self.palette._command_entries(
                ["actions", "add"], "actions\\add\\", "")])

    def test_variable_and_setting_sources_read_the_live_project(self):
        names = [entry[0] for entry in variables.variable_choice_entries(
            self.palette, "")]
        self.assertEqual(names, ["cfg", "cfg[email]", "count"])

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

    def test_subflow_switch_commands_list_only_unprotected_subflows(self):
        entries = self.palette._command_entries(
            ["subflows", "switch_to"], "subflows\\switch_to\\", "")
        self.assertEqual([entry[0] for entry in entries], ["Log in"])
        self.assertEqual(entries[0][1], "Signs the user in.")
        self.assertEqual(entries[0][2], "Log in")
        switch_back = self.palette._command_that_can_run(
            "subflows\\switch_back")
        self.assertIsNotNone(switch_back)
        self.assertEqual(switch_back["id"], "subflows/switch_back")

    def test_suggestion_rows_are_bounded_but_report_the_total(self):
        entries = [(f"item {index}", "", f"item {index}")
                   for index in range(250)]
        visible, total = self.palette._limited_entries(entries)
        self.assertEqual(len(visible), 100)
        self.assertEqual(total, 250)
        self.assertEqual(visible[0][0], "item 0")
        self.assertEqual(visible[-1][0], "item 99")

    def test_the_run_row_appears_only_for_a_complete_command(self):
        self.assertIsNone(self.palette._command_that_can_run(
            "actions\\add\\Open_URL"))
        self.assertIsNotNone(self.palette._command_that_can_run(
            "actions\\add\\Open_URL\\url=https://example.com"))
        self.assertIsNotNone(self.palette._command_that_can_run("edit\\save"))


if __name__ == "__main__":
    unittest.main()
