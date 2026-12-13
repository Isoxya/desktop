# -*- coding: utf-8 -*-
"""The palette's suggestion engine is headless and reads the command schema."""

import unittest
from types import SimpleNamespace
from unittest import mock

from isoxya.ui.palette.completions import CommandCompletionsMixin
from isoxya.ui.palette.sources import project_settings, variables
from tests.support import DEFAULT_WEBDRIVER_CONFIG


class FakePalette(CommandCompletionsMixin):
    def __init__(self):
        self.actions = [{
            "id": "a1", "name": "Open_URL", "children": None,
            "url": "https://example.com",
        }]
        self.variables = {"cfg": {"email": "a@b.c"}, "count": 1}
        self.webdriver_config = dict(DEFAULT_WEBDRIVER_CONFIG)
        self.project_locked = False
        self.state_file_path = "/tmp/demo.isy"
        self.subflows = [
            {"id": "Log in", "name": "Log in", "local": True,
             "subflow_description": "Signs the user in."},
        ]
        self.subflow_description = ""
        self.subflow_inputs = None
        self.subflow_tab_mode = "separate"
        self.subflow_resolution = None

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
            ["actions", "variables", "edit", "settings", "subflows", "run"])
        self.assertEqual(
            [entry[0] for entry in self.palette._command_entries(["actions"])],
            ["add", "execute", "edit", "delete", "pop", "parent", "unparent",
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

    def test_retry_limits_show_their_current_values(self):
        self.palette.webdriver_config["failure_max_retries"] = 4
        self.palette.webdriver_config["failure_retry_window"] = 120
        self.assertEqual(
            project_settings.current_project_setting(
                self.palette, "failure_max_retries"), "4")
        self.assertEqual(
            project_settings.current_project_setting(
                self.palette, "failure_retry_window"), "120")

    def test_success_settings_show_their_current_values(self):
        self.palette.webdriver_config.update({
            "on_run_end_success": "restart",
            "success_max_restarts": 3,
            "success_restart_window": 60,
            "notify_on_success": True,
            "notify_on_failure": False,
        })
        self.assertEqual(
            project_settings.current_project_setting(
                self.palette, "on_run_end_success"), "restart")
        self.assertEqual(
            project_settings.current_project_setting(
                self.palette, "success_max_restarts"), "3")
        self.assertEqual(
            project_settings.current_project_setting(
                self.palette, "success_restart_window"), "60")
        self.assertEqual(
            project_settings.current_project_setting(
                self.palette, "notify_on_success"), "true")
        self.assertEqual(
            project_settings.current_project_setting(
                self.palette, "notify_on_failure"), "false")

    def test_success_choices_are_offered(self):
        values = [entry[0] for entry in
                  project_settings.project_setting_value_entries(
                      self.palette, {}, "on_run_end_success", "", False)]
        self.assertEqual(values, ["end", "restart"])
        values = [entry[0] for entry in
                  project_settings.project_setting_value_entries(
                      self.palette, {}, "notify_on_success", "", False)]
        self.assertEqual(values, ["true", "false"])

    def test_a_setting_value_completion_is_narrowed_by_its_key(self):
        entries = self.palette._command_entries(
            ["settings", "set"], "settings\\set\\default_selector=",
            "default_selector=")
        self.assertEqual(
            [entry[0] for entry in entries],
            ["XPath", "CSS Selector", "ID", "Class Name", "Name", "Tag Name"])

    def test_subflow_switch_commands_list_the_projects_subflows(self):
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
        self.assertIsNotNone(self.palette._command_that_can_run(
            "actions\\add\\Open_URL"))
        self.assertIsNotNone(self.palette._command_that_can_run(
            "actions\\add\\Open_URL\\url=https://example.com"))
        self.assertIsNotNone(self.palette._command_that_can_run("edit\\save"))


class RunCommandTest(unittest.TestCase):
    def test_a_run_command_starts_the_shared_run_request(self):
        try:
            from isoxya.ui.palette.panel import CommandPaletteMixin
        except Exception as exc:  # GTK is not available in a headless run
            self.skipTest(f"GTK UI unavailable: {exc}")
        from isoxya.command_engine.outcomes import CommandOutcome

        request = {"actions": [{"id": "a1"}], "scope": "document"}
        host = SimpleNamespace(
            command_said=mock.Mock(),
            start_run_request=mock.Mock(return_value=True),
        )
        with mock.patch(
                "isoxya.ui.palette.panel.command_target",
                return_value=object()), mock.patch(
                "isoxya.ui.palette.panel.carry_out",
                return_value=CommandOutcome("run", request)):
            self.assertTrue(
                CommandPaletteMixin.run_command(host, r"run\document"))
        host.start_run_request.assert_called_once_with(request)


if __name__ == "__main__":
    unittest.main()
