# -*- coding: utf-8 -*-
"""The command language is parsed by the engine and must not drift."""

import json
import unittest

from tests.support import SNAPSHOTS
from isoxya.command_engine.builders import (
    action_command, settings_command, variable_add_command,
    variable_delete_command, variable_edit_command, variable_parent_command,
)
from isoxya.command_engine.definitions import COMMANDS, KIND_INFO
from isoxya.command_engine.engine import is_complete
from isoxya.command_engine.language import (
    CommandError, canonical_action_name, escape_piece, parse_command,
    read_action_name, split_arguments, split_line,
)


class FakeProject:
    def __init__(self, variables=None, actions=None):
        self.variables = {} if variables is None else variables
        self.actions = [] if actions is None else actions
        self.is_running = False
        self.locked = False

COMMAND_FIELDS = ("id", "name", "syntax", "summary", "params")


def command_table():
    table = [
        {field: command.get(field) for field in COMMAND_FIELDS}
        for command in COMMANDS
    ]
    # The snapshot is JSON, so tuples become lists; compare in that shape.
    return json.loads(json.dumps(table))


class CommandTableSnapshotTest(unittest.TestCase):
    def test_command_table_matches_snapshot(self):
        expected = json.loads(
            (SNAPSHOTS / "command_table.json").read_text(encoding="utf-8"))
        self.assertEqual(command_table(), expected)

    def test_kinds_have_a_description(self):
        descriptions = {info["id"]: info["summary"] for info in KIND_INFO}
        self.assertEqual(set(descriptions), {"actions", "variables", "edit",
                                             "settings", "subflows", "run"})
        self.assertTrue(all(descriptions.values()))

    def test_subflow_commands_open_make_change_and_remove_subflows(self):
        self.assertEqual(
            [command["id"] for command in COMMANDS
             if command["id"].startswith("subflows/")],
            ["subflows/switch_to", "subflows/switch_back", "subflows/new",
             "subflows/extract", "subflows/rename", "subflows/delete"])


class CommandParsingTest(unittest.TestCase):
    def test_split_line_keeps_the_typed_argument(self):
        line = (r"actions\add\Open_URL\locator_strategy=CSS Selector"
                r"\url=https://example.com/a?b=c")
        committed, current = split_line(line)
        self.assertEqual(committed, ["actions", "add", "Open_URL",
                                     ("locator_strategy", "CSS Selector")])
        self.assertEqual(current, ("url", "https://example.com/a?b=c"))

    def test_double_separator_is_a_literal_backslash(self):
        arguments = split_arguments(r"actions\add\Prompt_AI\prompt=a\\b")
        self.assertEqual(arguments[-1], ("prompt", "a\\b"))

    def test_eq_inside_a_value_is_not_a_second_pair(self):
        arguments = split_arguments(r"actions\add\X\url=https://e.test/?a=b")
        self.assertEqual(arguments[-1], ("url", "https://e.test/?a=b"))

    def test_forward_slashes_are_ordinary_value_text(self):
        command, rest = parse_command(
            r"actions\edit\a1\path=c/users/alice/Desktop")
        self.assertEqual(command["id"], "actions/edit")
        self.assertEqual(
            split_arguments(rest),
            ["a1", ("path", "c/users/alice/Desktop")])

    def test_parse_command_returns_the_command_and_the_rest(self):
        command, rest = parse_command(r"actions\add\Open_URL")
        self.assertEqual(command["id"], "actions/add")
        self.assertEqual(rest, "Open_URL")

        command, rest = parse_command(r"variables\edit\count\value=2")
        self.assertEqual(command["id"], "variables/edit")
        self.assertEqual(rest, r"count\value=2")

    def test_slash_is_rejected_with_a_hint(self):
        with self.assertRaises(CommandError) as caught:
            parse_command("actions/add/Open_URL")
        self.assertIn("Write \\ between the parts", str(caught.exception))

    def test_unknown_commands_are_reported(self):
        for line in ("", "nothing", r"actions\nope"):
            with self.assertRaises(CommandError):
                parse_command(line)

    def test_action_names_accept_case(self):
        self.assertEqual(read_action_name(r"open_url\url=x"),
                         ("Open_URL", "url=x"))
        self.assertEqual(canonical_action_name("save_as_json"),
                         "Save_as_JSON")

    def test_the_shared_builder_writes_add_edit_and_execute_lines(self):
        action = {"id": "a1", "name": "Open_URL", "url": "https://example.com"}
        self.assertEqual(
            action_command(action, verb="execute"),
            r"actions\execute\Open_URL\url=https://example.com")
        self.assertEqual(
            action_command(action),
            r"actions\edit\a1\url=https://example.com")
        self.assertEqual(
            action_command(action, verb="add"),
            r"actions\add\Open_URL\url=https://example.com")


class CommandReadinessTest(unittest.TestCase):
    def setUp(self):
        self.project = FakeProject(variables={"cfg": {}})

    def test_variable_add_needs_a_free_name_and_a_parseable_value(self):
        command, tail = parse_command(
            r"variables\add\path=cfg.email\type=string\value=a@b.c")
        self.assertTrue(is_complete(command, tail, self.project))

        command, tail = parse_command(
            r"variables\add\path=count\type=integer\value=nope")
        self.assertFalse(is_complete(command, tail, self.project))

        self.project.variables["taken"] = "x"
        command, tail = parse_command(
            r"variables\add\path=taken\type=string\value=x")
        self.assertFalse(is_complete(command, tail, self.project))

    def test_a_running_project_is_never_ready(self):
        command, tail = parse_command(r"edit\undo")
        self.assertFalse(is_complete(command, tail, self.project))
        self.project.is_running = True
        self.assertFalse(is_complete(command, tail, self.project))

    def test_missing_required_steps_are_not_ready(self):
        command, tail = parse_command(r"actions\add")
        self.assertFalse(is_complete(command, tail, self.project))


class CommandBuilderTest(unittest.TestCase):
    def test_variable_builders_escape_their_pieces(self):
        self.assertEqual(
            variable_add_command("my var", "Text", "hi"),
            r"variables\add\name=my var\type=Text\value=hi")
        self.assertEqual(
            variable_add_command("n", "Dictionary", {"a": 1},
                                 path="cfg.email"),
            r'variables\add\path=cfg.email\type=Dictionary\value={"a": 1}')
        self.assertEqual(
            variable_edit_command("@count", 2),
            r"variables\edit\@count\value=2")
        self.assertEqual(variable_delete_command("@items[0]"),
                         r"variables\delete\@items[0]")
        self.assertEqual(variable_parent_command("@a", "@cfg"),
                         r"variables\parent\@a\@cfg")

    def test_settings_escape_the_separator(self):
        line = settings_command({"project_name": "a\\b", "lock": True})
        self.assertEqual(line, r"settings\set\project_name=a\\b\lock=True")
        self.assertEqual(escape_piece("a\\b"), "a\\\\b")

    def test_built_command_can_be_parsed_again(self):
        line = variable_add_command("n", "Dictionary", {"a": 1},
                                    path="cfg.email")
        command, rest = parse_command(line)
        self.assertEqual(command["id"], "variables/add")
        self.assertEqual(split_arguments(rest)[0], ("path", "cfg.email"))


if __name__ == "__main__":
    unittest.main()
