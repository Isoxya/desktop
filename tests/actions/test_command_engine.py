# -*- coding: utf-8 -*-
"""The command engine changes a project through a narrow target.

These tests use a fake target instead of a window, which is the point of the
split: the command language, its checks and its handlers are headless.
"""

import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from isoxya.actions.tree import ensure_action_ids
from isoxya.command_engine.builders import (
    variable_add_command,
)
from isoxya.command_engine.engine import carry_out, is_complete
from isoxya.command_engine.language import CommandError, parse_command
from tests.support import DEFAULT_WEBDRIVER_CONFIG
from isoxya.settings.execution import strip_execution_settings
from isoxya.variables import FileValue, file_from_path
from isoxya.command_engine.handlers.variables import replace_variable_value


class FakeTarget:
    """The project data and operations the command engine needs."""

    def __init__(self, directory):
        self.actions = []
        self.variables = {}
        self.webdriver_config = strip_execution_settings(
            copy.deepcopy(DEFAULT_WEBDRIVER_CONFIG))
        self.state_file_path = os.path.join(directory, "demo.isy")
        self.project_locked = False
        self.undo_stack = []
        self.redo_stack = []
        self.clipboard_action = None
        self.flash_action = None
        self.is_running = False
        self.history = []
        self.saved = 0
        self.renamed = []
        self.refreshed = 0
        self.subflows = []
        self.subflow_inputs = None
        self.subflow_description = ""
        self.subflow_input_descriptions = {}
        self.subflow_tab_mode = None
        self.subflow_tab_profile = None
        self.subflow_resolution = None
        self.has_unsaved_changes = False
        self.editor_context = "project"
        self._main_project_path = None
        self.main_project_path = None
        self.subflow_refreshed = 0

    def project_name(self):
        return os.path.basename(self.state_file_path).removesuffix(
            ".isy")

    def edits_locked(self):
        return self.project_locked

    def push_undo_state(self):
        self.undo_stack.append({
            "actions": copy.deepcopy(self.actions),
            "variables": copy.deepcopy(self.variables),
        })
        self.redo_stack.clear()

    def command_changed(self, variables=False):
        ensure_action_ids(self.actions)

    def save_app_state(self):
        self.saved += 1
        return True

    def record_command_history(self, command, text, message, undo_before):
        self.history.append({
            "command": command["id"],
            "text": text,
            "message": message,
            "undo_before": undo_before,
        })

    def perform_undo(self, announce=True):
        if not self.undo_stack:
            return False
        self.redo_stack.append({
            "actions": copy.deepcopy(self.actions),
            "variables": copy.deepcopy(self.variables),
        })
        state = self.undo_stack.pop()
        self.actions = state["actions"]
        self.variables = state["variables"]
        return True

    def perform_redo(self, announce=True):
        if not self.redo_stack:
            return False
        self.undo_stack.append({
            "actions": copy.deepcopy(self.actions),
            "variables": copy.deepcopy(self.variables),
        })
        state = self.redo_stack.pop()
        self.actions = state["actions"]
        self.variables = state["variables"]
        return True

    def apply_project_lock(self):
        pass

    def rename_current_project(self, new_name):
        self.renamed.append(new_name)
        self.state_file_path = os.path.join(
            os.path.dirname(self.state_file_path), f"{new_name}.isy")
        return True

    def on_project_settings_saved(self, new_config):
        self.webdriver_config = copy.deepcopy(new_config)
        self.saved += 1
        return True

    def refresh_project_settings(self):
        self.refreshed += 1

    def refresh_subflow_state(self):
        self.subflow_refreshed += 1

    def switch_to_subflow(self, reference):
        self.switched_to = reference
        return True

    def switch_back_to_project(self):
        self.switched_back = True
        return True


class CommandEngineTest(unittest.TestCase):
    def setUp(self):
        self._directory = tempfile.TemporaryDirectory()
        self.addCleanup(self._directory.cleanup)
        self.target = FakeTarget(self._directory.name)

    def run_line(self, line, context=None):
        return carry_out(self.target, line, context=context)

    def test_execute_is_a_run_event_not_command_history(self):
        self.run_line(r"actions\execute\Comment\note=hello")
        self.assertFalse(any(
            entry["command"] == "actions/execute"
            for entry in self.target.history))

    def test_execute_accepts_locator_shorthand(self):
        outcome = self.run_line(
            r"actions\execute\Press_Element\by=css\selector=#submit")
        self.assertEqual(
            outcome.run_request["actions"][0]["locator_strategy"],
            "CSS Selector")
        self.assertEqual(
            outcome.run_request["actions"][0]["locator_value"], "#submit")

    def test_run_document_builds_the_editor_document_request(self):
        self.target.actions = [
            {"id": "a1", "name": "Comment", "note": "hello"}]
        outcome = self.run_line(r"run\document")
        self.assertEqual(outcome.run_request["scope"], "document")
        self.assertEqual(
            [action["id"] for action in outcome.run_request["actions"]],
            ["a1"])
        self.assertFalse(any(
            entry["command"] == "run/document"
            for entry in self.target.history))

    def test_run_action_builds_a_saved_partial_request(self):
        self.target.actions = [
            {"id": "a1", "name": "Comment", "note": "hello"},
            {"id": "a2", "name": "Comment", "note": "later"},
        ]
        outcome = self.run_line(r"run\action\a2")
        self.assertEqual(outcome.run_request["scope"], "saved")
        self.assertEqual(
            [action["id"] for action in outcome.run_request["actions"]],
            ["a2"])

    def test_run_stop_uses_the_editor_stop_entry_point(self):
        calls = []
        self.target.is_running = True
        self.target.stop_run_from_command = lambda: calls.append(True)
        message = self.run_line(r"run\stop")
        self.assertEqual(str(message), "Stopping the run.")
        self.assertEqual(calls, [True])

    def test_run_stop_says_when_nothing_is_running(self):
        message = self.run_line(r"run\stop")
        self.assertEqual(str(message), "Nothing is running.")

    def test_run_stop_is_the_one_command_allowed_during_a_run(self):
        self.target.is_running = True
        stop, _tail = parse_command(r"run\stop")
        add, _tail = parse_command(r"actions\add\Comment")
        self.assertTrue(is_complete(stop, "", self.target))
        self.assertFalse(is_complete(add, r"\note=hello", self.target))

    def test_actions_are_added_edited_moved_and_deleted(self):
        self.run_line(
            r"actions\add\Open_URL\url=https://example.com")
        self.run_line(r"actions\add\Action_Group")
        self.run_line(r"actions\add\Open_URL\url=https://nested.test\parent=a2")

        self.assertEqual([action["id"] for action in self.target.actions],
                         ["a1", "a2"])
        self.assertEqual(len(self.target.actions[1]["children"]), 1)
        self.assertEqual(self.target.actions[1]["children"][0]["id"], "a3")

        self.run_line(r"actions\edit\a1\url=https://changed.test")
        self.assertEqual(self.target.actions[0]["url"], "https://changed.test")

        self.run_line(r"actions\move_above\a2\a1")
        self.assertEqual([action["id"] for action in self.target.actions],
                         ["a2", "a1"])

        self.run_line(r"actions\delete\a3")
        self.assertEqual(self.target.actions[0]["children"], [])

        self.assertEqual(len(self.target.history), 6)
        self.assertTrue(all(
            entry["undo_before"] <= len(self.target.undo_stack)
            for entry in self.target.history))

    def test_new_logic_actions_are_added_through_the_command_engine(self):
        self.run_line(r"actions\add\For_Each\source=1..3\item_var=item")
        self.run_line(r"actions\add\Assert_Value\expression=@count > 0")
        self.run_line(
            r"actions\add\Evaluate_Expression\expression=@count + 1\save_to=next")
        self.run_line(r"actions\add\Continue")
        self.assertEqual(
            [action["name"] for action in self.target.actions],
            ["For_Each", "Assert_Value", "Evaluate_Expression", "Continue"])

    def test_an_unknown_setting_is_refused_before_anything_changes(self):
        with self.assertRaises(CommandError):
            self.run_line(r"actions\add\Open_URL\not_a_setting=x")
        self.assertEqual(self.target.actions, [])
        self.assertEqual(self.target.undo_stack, [])

    def test_actions_can_be_copied_and_pasted_beside_another(self):
        self.run_line(r"actions\add\Open_URL\url=https://example.com")
        self.run_line(r"actions\add\Action_Group")
        self.run_line(r"edit\copy_to_clipboard\a1")
        self.run_line(r"edit\paste\above=a2")

        self.assertEqual([action["name"] for action in self.target.actions],
                         ["Open_URL", "Open_URL", "Action_Group"])
        pasted = self.target.actions[1]
        self.assertIsNot(pasted, self.target.clipboard_action)
        self.assertEqual(pasted.get("id"), "a3")

    def test_variables_can_be_added_edited_renamed_and_deleted(self):
        self.target.variables["cfg"] = {}
        self.run_line(
            r"variables\add\path=cfg.email\type=string\value=a@b.c")
        self.assertEqual(self.target.variables["cfg"]["email"], "a@b.c")

        self.run_line(r"variables\edit\cfg.email\value=z")
        self.assertEqual(self.target.variables["cfg"]["email"], "z")

        self.run_line(r"variables\edit\cfg.email\value=z\rename=contact")
        self.assertEqual(self.target.variables["cfg"], {"contact": "z"})

        self.run_line(r"variables\delete\cfg.contact")
        self.assertEqual(self.target.variables["cfg"], {})

    def test_file_variables_are_project_owned_when_added(self):
        directory = Path(self._directory.name)
        source_file = directory / "notes.txt"
        source_file.write_text("hello", encoding="utf-8")

        self.run_line(variable_add_command(
            "notes", "file", str(source_file)))

        notes = self.target.variables["notes"]
        self.assertIsInstance(notes, FileValue)
        self.assertNotEqual(notes.name, "")
        # The project owns its copy, so deleting the chosen file is safe.
        source_file.unlink()
        self.assertEqual(notes.text(), "hello")

    def test_file_variable_is_replaced_with_a_picker_value(self):
        directory = Path(self._directory.name)
        first = directory / "first.txt"
        first.write_text("one", encoding="utf-8")
        second = directory / "second.txt"
        second.write_text("two", encoding="utf-8")

        self.run_line(variable_add_command("notes", "file", str(first)))
        replace_variable_value(
            self.target, "notes", file_from_path(second))

        value = self.target.variables["notes"]
        self.assertIsInstance(value, FileValue)
        self.assertEqual(value.text(), "two")

    def test_variable_lists_keep_their_items_in_order(self):
        self.run_line(r"variables\add\path=items\type=list")
        self.run_line(r"variables\add\path=items[]\type=string\value=first")
        self.run_line(r"variables\add\path=items[]\type=string\value=second")

        self.assertEqual(self.target.variables["items"], ["first", "second"])
        self.run_line(r"variables\delete\items[0]")
        self.assertEqual(self.target.variables["items"], ["second"])

    def test_settings_change_one_project_and_the_lock_guards_edits(self):
        self.run_line(r"settings\set\default_selector=CSS Selector")
        self.assertEqual(self.target.webdriver_config["default_selector"],
                         "CSS Selector")

        self.run_line(r"settings\set\lock=true")
        self.assertTrue(self.target.project_locked)

        with self.assertRaises(CommandError):
            self.run_line(r"actions\add\Open_URL\url=https://example.com")

        self.run_line(r"settings\set\lock=false")
        self.assertFalse(self.target.project_locked)

    def test_run_end_failure_behavior_is_a_project_setting(self):
        self.run_line(r"settings\set\on_run_end_fail=skip")
        self.assertEqual(
            self.target.webdriver_config["on_run_end_fail"], "skip")
        self.run_line(r"settings\set\on_run_end_fail=End the run")
        self.assertEqual(
            self.target.webdriver_config["on_run_end_fail"], "end")
        with self.assertRaises(CommandError):
            self.run_line(r"settings\set\on_run_end_fail=sometimes")

    def test_the_wait_for_a_decision_is_a_project_setting(self):
        self.run_line(r"settings\set\failure_wait=90")
        self.assertEqual(self.target.webdriver_config["failure_wait"], 90)
        self.run_line(r"settings\set\failure_wait=0")
        self.assertEqual(self.target.webdriver_config["failure_wait"], 0)
        for bad in ("soon", "-5", "1.5", "99999999", ""):
            with self.assertRaises(CommandError, msg=bad):
                self.run_line(rf"settings\set\failure_wait={bad}")

    def test_the_automatic_retry_budget_is_a_project_setting(self):
        self.run_line(r"settings\set\failure_max_retries=3")
        self.assertEqual(
            self.target.webdriver_config["failure_max_retries"], 3)
        self.run_line(r"settings\set\failure_retry_window=90")
        self.assertEqual(
            self.target.webdriver_config["failure_retry_window"], 90)
        self.run_line(r"settings\set\failure_max_retries=0")
        self.assertEqual(
            self.target.webdriver_config["failure_max_retries"], 0)

        self.run_line(r"settings\set\failure_max_retries=100")
        self.run_line(r"settings\set\failure_retry_window=86400")
        for bad in ("soon", "-1", "1.5", "101", ""):
            with self.assertRaises(CommandError, msg=bad):
                self.run_line(
                    rf"settings\set\failure_max_retries={bad}")
        for bad in ("soon", "-1", "1.5", "86401", ""):
            with self.assertRaises(CommandError, msg=bad):
                self.run_line(
                    rf"settings\set\failure_retry_window={bad}")

    def test_the_success_budget_and_alerts_are_project_settings(self):
        self.run_line(r"settings\set\on_run_end_success=restart")
        self.assertEqual(
            self.target.webdriver_config["on_run_end_success"], "restart")
        self.run_line(r"settings\set\success_max_restarts=3")
        self.assertEqual(
            self.target.webdriver_config["success_max_restarts"], 3)
        self.run_line(r"settings\set\success_restart_window=90")
        self.assertEqual(
            self.target.webdriver_config["success_restart_window"], 90)
        self.run_line(r"settings\set\notify_on_success=true")
        self.assertTrue(self.target.webdriver_config["notify_on_success"])
        self.run_line(r"settings\set\notify_on_failure=false")
        self.assertFalse(self.target.webdriver_config["notify_on_failure"])

        for bad in ("keep", "soon", ""):
            with self.assertRaises(CommandError, msg=bad):
                self.run_line(
                    rf"settings\set\on_run_end_success={bad}")
        for bad in ("soon", "-1", "1.5", "101", ""):
            with self.assertRaises(CommandError, msg=bad):
                self.run_line(
                    rf"settings\set\success_max_restarts={bad}")
        for bad in ("soon", "-1", "1.5", "86401", ""):
            with self.assertRaises(CommandError, msg=bad):
                self.run_line(
                    rf"settings\set\success_restart_window={bad}")
        for bad in ("soon", "maybe", ""):
            with self.assertRaises(CommandError, msg=bad):
                self.run_line(rf"settings\set\notify_on_success={bad}")

    def test_automatic_run_triggers_are_a_project_setting(self):
        value = json.dumps([
            {"id": "a", "kind": "interval", "every_minutes": 15},
        ])
        self.run_line(rf"settings\set\triggers={value}")
        self.assertEqual(
            self.target.webdriver_config["triggers"],
            [{"id": "a", "kind": "interval", "enabled": True,
              "every_minutes": 15}])
        for bad in ("not-json", "[]x", "{}"):
            with self.assertRaises(CommandError, msg=bad):
                self.run_line(rf"settings\set\triggers={bad}")
        with self.assertRaises(CommandError):
            self.run_line(
                r'settings\set\triggers=[{"id": "a", "kind": '
                r'"app_start"}, {"id": "a", "kind": "app_start"}]')

    def test_settings_do_not_accept_subflow_metadata_on_a_normal_project(self):
        for line in (
                r"settings\set\subflow_description=Adds numbers",
                r"settings\set\subflow_resolution=1440x900",
                r"settings\set\subflow_inputs=a",
                r"settings\set\subflow_input_description=a=First"):
            with self.assertRaises(CommandError):
                self.run_line(line)

    def test_subflow_metadata_is_a_setting_only_while_a_subflow_is_open(self):
        self.target.editor_context = "subflow"
        self.target.variables = {"a": 1, "b": 2}
        self.run_line(r"settings\set\subflow_description=Adds numbers")
        self.assertEqual(self.target.subflow_description,
                         "Adds numbers")
        self.run_line(r"settings\set\subflow_inputs=a")
        self.assertEqual(self.target.subflow_inputs, ["a"])
        self.run_line(
            r"settings\set\subflow_input_description=a=First number")
        self.assertEqual(
            self.target.subflow_input_descriptions,
            {"a": "First number"})
        self.assertEqual(self.target.subflow_refreshed, 3)
        self.assertGreaterEqual(self.target.saved, 3)

    def test_subflow_call_tab_settings_require_separate_mode(self):
        self.target.editor_context = "subflow"
        with self.assertRaises(CommandError):
            self.run_line(r"settings\set\subflow_tab_profile=Default")
        with self.assertRaises(CommandError):
            self.run_line(r"settings\set\subflow_resolution=1440x900")
        self.run_line(r"settings\set\subflow_tab_mode=separate")
        self.assertEqual(self.target.subflow_tab_mode, "separate")
        self.run_line(r"settings\set\subflow_tab_profile=Default")
        self.assertEqual(self.target.subflow_tab_profile, "Default")
        self.run_line(r"settings\set\subflow_resolution=1440x900")
        self.assertEqual(self.target.subflow_resolution, "1440x900")
        self.run_line(r"settings\set\subflow_resolution=")
        self.assertIsNone(self.target.subflow_resolution)
        self.run_line(r"settings\set\subflow_tab_mode=same")
        self.assertEqual(self.target.subflow_tab_mode, "same")
        self.assertEqual(self.target.subflow_tab_profile, "Default")

    def test_editor_context_alone_enables_subflow_settings(self):
        self.target.editor_context = "subflow"
        self.target.variables = {"a": 1}
        self.run_line(r"settings\set\subflow_description=Adds numbers")
        self.assertEqual(self.target.subflow_description, "Adds numbers")
        self.assertEqual(self.target.subflow_refreshed, 1)

    def test_switch_commands_open_a_subflow_and_return(self):
        self.target.subflows = [
            {"id": "Add", "name": "Add", "local": True},
            {"id": "Log", "name": "Log", "local": True},
        ]
        self.run_line(r"subflows\switch_to\Add")
        self.assertEqual(self.target.switched_to, "Add")
        self.run_line(r"subflows\switch_back")
        self.assertTrue(self.target.switched_back)
        self.run_line(r"subflows\switch_to\log")
        self.assertEqual(self.target.switched_to, "log")
        with self.assertRaises(CommandError):
            self.run_line(r"subflows\switch_to\Missing")

    def test_execution_settings_are_not_project_settings(self):
        for key, value in (
                ("max_loop_iterations", "250"),
                ("run_timeout", "120"),
                ("run_journal", "true"),
                ("failure_snapshots", "true")):
            with self.assertRaises(CommandError):
                self.run_line(rf"settings\set\{key}={value}")
        for key in (
                "max_loop_iterations", "run_timeout", "run_journal",
                "failure_snapshots"):
            self.assertNotIn(key, self.target.webdriver_config)

    def test_settings_rename_moves_to_a_new_project_file(self):
        self.run_line(r"settings\set\project_name=renamed")
        self.assertEqual(self.target.renamed, ["renamed"])
        self.assertEqual(self.target.project_name(), "renamed")

    def test_commands_are_complete_only_when_the_checks_allow_them(self):
        # An action card may be added before it has its required settings.
        command, tail = parse_command(r"actions\add\Open_URL")
        self.assertTrue(is_complete(command, tail, self.target))
        command, tail = parse_command(r"actions\add\Open_URL\url=x")
        self.assertTrue(is_complete(command, tail, self.target))

        self.run_line(r"actions\add\Open_URL\url=x")
        command, tail = parse_command(r"actions\edit\a1\url=y")
        self.assertTrue(is_complete(command, tail, self.target))

    def test_commands_cannot_run_while_the_automation_runs(self):
        self.target.is_running = True
        with self.assertRaises(CommandError):
            self.run_line(r"edit\save")


if __name__ == "__main__":
    unittest.main()
