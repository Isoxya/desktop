# -*- coding: utf-8 -*-
"""The command engine changes a project through a narrow target.

These tests use a fake target instead of a window, which is the point of the
split: the command language, its checks and its handlers are headless.
"""

import copy
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from webstudio.actions.tree import ensure_action_ids
from webstudio.command_engine.builders import (
    variable_add_command, variable_edit_command,
)
from webstudio.command_engine.engine import carry_out, is_complete
from webstudio.command_engine.language import CommandError, parse_command
from webstudio.project.archive import asset_root
from webstudio.settings.defaults import DEFAULT_WEBDRIVER_CONFIG


class FakeTarget:
    """The project data and operations the command engine needs."""

    def __init__(self, directory):
        self.actions = []
        self.variables = {}
        self.webdriver_config = copy.deepcopy(DEFAULT_WEBDRIVER_CONFIG)
        self.state_file_path = os.path.join(directory, "demo.webstudio")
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

    def project_name(self):
        return os.path.basename(self.state_file_path).removesuffix(
            ".webstudio")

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
            os.path.dirname(self.state_file_path), f"{new_name}.webstudio")
        return True

    def on_project_settings_saved(self, new_config):
        self.webdriver_config = copy.deepcopy(new_config)
        self.saved += 1
        return True

    def refresh_project_settings(self):
        self.refreshed += 1


class CommandEngineTest(unittest.TestCase):
    def setUp(self):
        self._directory = tempfile.TemporaryDirectory()
        self.addCleanup(self._directory.cleanup)
        self.target = FakeTarget(self._directory.name)
        self.addCleanup(
            shutil.rmtree, asset_root(self.target.state_file_path), True)

    def run_line(self, line, context=None):
        return carry_out(self.target, line, context=context)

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

        self.run_line(r"actions\move_up\a2")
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

    def test_file_and_folder_variables_are_copied_when_added(self):
        directory = Path(self._directory.name)
        source_file = directory / "notes.txt"
        source_file.write_text("hello", encoding="utf-8")
        source_folder = directory / "data"
        source_folder.mkdir()
        (source_folder / "item.txt").write_text("item", encoding="utf-8")

        self.run_line(variable_add_command(
            "notes", "file", str(source_file)))
        self.run_line(variable_add_command(
            "data", "folder", str(source_folder)))

        root = Path(asset_root(self.target.state_file_path))
        file_copy = Path(self.target.variables["notes"])
        folder_copy = Path(self.target.variables["data"])
        self.assertTrue(file_copy.is_relative_to(root))
        self.assertTrue(folder_copy.is_relative_to(root))
        self.assertNotEqual(file_copy, source_file)
        self.assertNotEqual(folder_copy, source_folder)

        # The project owns its copy, so moving or deleting the pick is safe.
        source_file.unlink()
        shutil.rmtree(source_folder)
        self.assertEqual(file_copy.read_text(encoding="utf-8"), "hello")
        self.assertEqual(
            (folder_copy / "item.txt").read_text(encoding="utf-8"), "item")

    def test_editing_a_file_variable_copies_the_replacement(self):
        directory = Path(self._directory.name)
        first = directory / "first.txt"
        first.write_text("one", encoding="utf-8")
        second = directory / "second.txt"
        second.write_text("two", encoding="utf-8")

        self.run_line(variable_add_command("notes", "file", str(first)))
        self.run_line(variable_edit_command("notes", str(second)))

        copy = Path(self.target.variables["notes"])
        self.assertTrue(copy.is_relative_to(
            Path(asset_root(self.target.state_file_path))))
        self.assertNotEqual(copy, first)
        self.assertNotEqual(copy, second)
        self.assertEqual(copy.read_text(encoding="utf-8"), "two")

    def test_variable_lists_keep_their_items_in_order(self):
        self.run_line(r"variables\add\path=items\type=list")
        self.run_line(r"variables\add\path=items[]\type=string\value=first")
        self.run_line(r"variables\add\path=items[]\type=string\value=second")

        self.assertEqual(self.target.variables["items"], ["first", "second"])
        self.run_line(r"variables\delete\items[0]")
        self.assertEqual(self.target.variables["items"], ["second"])

    def test_settings_change_one_project_and_the_lock_guards_edits(self):
        self.run_line(
            r"settings\set\default_selector=CSS Selector\verbose_logging=true")
        self.assertEqual(self.target.webdriver_config["default_selector"],
                         "CSS Selector")
        self.assertTrue(self.target.webdriver_config["verbose_logging"])

        self.run_line(r"settings\set\lock=true")
        self.assertTrue(self.target.project_locked)

        with self.assertRaises(CommandError):
            self.run_line(r"actions\add\Open_URL\url=https://example.com")

        self.run_line(r"settings\set\lock=false")
        self.assertFalse(self.target.project_locked)

    def test_execution_limits_are_project_settings(self):
        self.run_line(
            r"settings\set\max_loop_iterations=250\run_timeout=120"
            r"\run_journal=true")
        self.assertEqual(
            self.target.webdriver_config["max_loop_iterations"], 250)
        self.assertEqual(self.target.webdriver_config["run_timeout"], 120)
        self.assertTrue(self.target.webdriver_config["run_journal"])
        with self.assertRaises(CommandError):
            self.run_line(r"settings\set\max_loop_iterations=-1")
        with self.assertRaises(CommandError):
            self.run_line(r"settings\set\run_journal=maybe")

    def test_settings_rename_moves_to_a_new_project_file(self):
        self.run_line(r"settings\set\project_name=renamed")
        self.assertEqual(self.target.renamed, ["renamed"])
        self.assertEqual(self.target.project_name(), "renamed")

    def test_commands_are_complete_only_when_the_checks_allow_them(self):
        command, tail = parse_command(r"actions\add\Open_URL")
        self.assertFalse(is_complete(command, tail, self.target))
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
