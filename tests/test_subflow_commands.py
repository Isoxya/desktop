# -*- coding: utf-8 -*-
"""The palette and the AI can make, open, change and remove subflows."""

import unittest
from types import SimpleNamespace

from webstudio.ai.agent.tools.common import (
    AGENT_COMMAND_IDS, ToolError, _guard_writable,
)
from webstudio.ai.agent.tools.project import (
    _get_subflow_documentation, _list_subflows,
)
from webstudio.command_engine.engine import carry_out
from webstudio.command_engine.language import CommandError
from webstudio.command_palette.sources.subflows import subflow_choice_entries
from webstudio.project.local_subflows import (
    find_local, local_record, visible_subflows,
)
from tests.test_extract_subflow import Target, calc, setv


def call(name):
    return {"name": "Call_Subflow", "subflow": name, "arguments": "",
            "save_to": ""}


class CommandTarget(Target):
    """What the command engine sees of the editor."""

    def __init__(self, actions, locals_=(), library=()):
        super().__init__(actions)
        self.local_subflows = list(locals_)
        self.library = list(library)
        self.active_local_subflow = ""
        self.active_subflow_id = None
        self.has_unsaved_changes = False
        self.main_project_path = ""
        self.opened = []
        self.returned = 0

    @property
    def subflows(self):
        return visible_subflows(self.local_subflows, self.library)

    def switch_to_subflow(self, reference):
        self.opened.append(reference)
        return True

    def switch_back_to_project(self):
        self.returned += 1
        return True


def run(target, line):
    return carry_out(target, line)


class MakeAndChangeTest(unittest.TestCase):
    def test_a_new_subflow_is_made_empty(self):
        t = CommandTarget([setv("a = 1")])
        message = run(t, r"subflows\new\Helper")
        self.assertIn('Made the subflow "Helper"', message)
        self.assertIn(r"subflows\switch_to\Helper", message)
        self.assertEqual(find_local(t.local_subflows, "helper")["actions"],
                         [])
        with self.assertRaises(CommandError):
            run(t, r"subflows\new\Helper")
        with self.assertRaises(CommandError):
            run(t, r"subflows\new")
        with self.assertRaises(CommandError):
            run(t, r"subflows\new\a=b")

    def test_actions_are_moved_into_a_subflow_by_id(self):
        t = CommandTarget([setv("a = 2"), calc("b = @a + 1"),
                           calc("c = @b * 10"), setv("d = @c")])
        message = run(t, r"subflows\extract\Scale\a2\a3")
        self.assertIn('Moved 2 actions into the subflow "Scale"', message)
        self.assertIn("Passed in: a", message)
        self.assertIn("Handed back: c", message)
        names = [a["name"] for a in t.actions]
        self.assertEqual(names, ["Set_Variable", "Call_Subflow",
                                 "Set_Variable", "Set_Variable"])
        self.assertIn(t.actions[1]["id"], message)
        self.assertEqual(len(find_local(t.local_subflows, "Scale")["actions"]),
                         3)
        self.assertEqual(len(t.undo), 1)

    def test_one_id_moves_one_action_and_the_order_does_not_matter(self):
        t = CommandTarget([setv("a = 1"), setv("b = 2"), setv("c = 3")])
        self.assertIn("Moved 1 action ", run(t, r"subflows\extract\One\a2"))
        t = CommandTarget([setv("a = 1"), setv("b = 2"), setv("c = 3")])
        self.assertIn("Moved 3 actions",
                      run(t, r"subflows\extract\All\a3\a1"))

    def test_bad_requests_say_why_and_change_nothing(self):
        t = CommandTarget([setv("a = 1"), loop_block(), setv("c = 3")])
        for line in (r"subflows\extract\X", r"subflows\extract\X\a99",
                     r"subflows\extract\X\a1\a3\a4",
                     r"subflows\extract\X\a1\a3",
                     r"subflows\extract\a=b\a1"):
            with self.assertRaises(CommandError, msg=line):
                run(t, line)
        self.assertEqual((t.undo, t.local_subflows, len(t.actions)),
                         ([], [], 3))

    def test_renaming_follows_the_callers_and_deleting_needs_none(self):
        t = CommandTarget([call("Old")], [local_record("Old")])
        self.assertIn("1 call updated",
                      run(t, r"subflows\rename\Old\New"))
        self.assertEqual(t.actions[0]["subflow"], "New")
        with self.assertRaises(CommandError):
            run(t, r"subflows\delete\New")
        t.actions.clear()
        self.assertIn("Deleted", run(t, r"subflows\delete\New"))
        self.assertEqual(t.local_subflows, [])
        with self.assertRaises(CommandError):
            run(t, r"subflows\delete\New")
        with self.assertRaises(CommandError):
            run(t, r"subflows\rename\New")

    def test_nothing_changes_while_locked_or_running(self):
        t = CommandTarget([setv("a = 1")], [local_record("Keep")])
        t.locked = True
        for line in (r"subflows\new\X", r"subflows\extract\X\a1",
                     r"subflows\rename\Keep\Other", r"subflows\delete\Keep"):
            with self.assertRaises(CommandError, msg=line):
                run(t, line)
        t.locked = False
        t.is_running = True
        with self.assertRaises(CommandError):
            run(t, r"subflows\new\X")
        self.assertEqual((t.undo, len(t.local_subflows)), ([], 1))


def loop_block():
    return {"name": "For_Each", "source": "@rows", "item_var": "r",
            "children": [setv("b = 2")]}


class OpenTest(unittest.TestCase):
    def test_a_subflow_of_the_project_opens_without_saving_first(self):
        t = CommandTarget([], [local_record("Mine")])
        t.has_unsaved_changes = True
        self.assertEqual(run(t, r"subflows\switch_to\mine"),
                         'Opened subflow "Mine".')
        self.assertEqual(t.opened, ["mine"])

    def test_a_library_subflow_still_needs_a_saved_project_and_no_protection(
            self):
        library = [
            {"id": "Lib", "name": "Lib", "path": "/x/Lib.webstudio"},
            {"id": "Sec", "name": "Sec", "path": "/x/Sec.webstudio",
             "subflow_protected": True}]
        t = CommandTarget([], library=library)
        run(t, r"subflows\switch_to\Lib")
        with self.assertRaises(CommandError):
            run(t, r"subflows\switch_to\Sec")
        t.has_unsaved_changes = True
        with self.assertRaises(CommandError):
            run(t, r"subflows\switch_to\Lib")
        with self.assertRaises(CommandError):
            run(t, r"subflows\switch_to\Nothing")

    def test_going_back_from_a_subflow_of_the_project(self):
        t = CommandTarget([], [local_record("Mine")])
        t.has_unsaved_changes = True
        t.active_local_subflow = "Mine"
        self.assertEqual(run(t, r"subflows\switch_back"),
                         "Returned to the project.")
        self.assertEqual(t.returned, 1)
        t.active_local_subflow = ""
        with self.assertRaises(CommandError):
            run(t, r"subflows\switch_back")


class PaletteTest(unittest.TestCase):
    def palette(self):
        return SimpleNamespace(subflows=visible_subflows(
            [local_record("Mine", description="Mine!")],
            [{"id": "Lib", "name": "Lib", "path": "/x"},
             {"id": "Sec", "name": "Sec", "path": "/y",
              "subflow_protected": True}]))

    def test_open_lists_both_kinds_and_change_lists_the_projects(self):
        entries = subflow_choice_entries(self.palette(), "")
        self.assertEqual([e[0] for e in entries], ["Mine", "Lib"])
        self.assertEqual(entries[0][1], "Mine!")
        self.assertEqual(entries[1][1], "In the library")
        only = subflow_choice_entries(
            self.palette(), "", insert_separator=True, local_only=True)
        self.assertEqual([e[0] for e in only], ["Mine"])
        self.assertEqual(only[0][2], "Mine\\")
        self.assertEqual(subflow_choice_entries(self.palette(), "li")[0][0],
                         "Lib")

    def test_a_subflow_of_the_project_with_no_description_says_where(self):
        palette = SimpleNamespace(subflows=[local_record("Plain")])
        self.assertEqual(subflow_choice_entries(palette)[0][1],
                         "In this project")


class AgentTest(unittest.TestCase):
    def test_the_agent_may_use_the_new_commands(self):
        for command in ("subflows/new", "subflows/extract",
                        "subflows/rename", "subflows/delete"):
            self.assertIn(command, AGENT_COMMAND_IDS)

    def test_a_locked_project_allows_opening_but_not_changing(self):
        window = SimpleNamespace(is_running=False, project_locked=True)
        for command in ("subflows/switch_to", "subflows/switch_back"):
            _guard_writable(window, command)
        for command in ("subflows/new", "subflows/extract",
                        "subflows/rename", "subflows/delete"):
            with self.assertRaises(ToolError, msg=command):
                _guard_writable(window, command)

    def window(self):
        record = local_record(
            "Greet", [setv("m = hi")], {"who": "world"}, ["who"],
            "Says hello", {"who": "Whom"})
        return SimpleNamespace(
            subflows=visible_subflows([record], []),
            editor_context="project")

    def test_the_agent_sees_a_subflow_of_the_project(self):
        listing = _list_subflows(self.window())
        entry = listing["subflows"][0]
        self.assertEqual((entry["name"], entry["storage"]),
                         ("Greet", "project"))
        self.assertEqual([i["name"] for i in entry["inputs"]], ["who"])
        self.assertIn("subflows\\new", listing["hint"])
        self.assertIn("subflows\\extract", listing["hint"])

    def test_the_documentation_says_how_to_open_and_call_it(self):
        info = _get_subflow_documentation(self.window(), {"id": "greet"})
        self.assertEqual(info["storage"], "project")
        self.assertEqual(info["switch_command"], "subflows\\switch_to\\Greet")
        self.assertEqual(info["call_action"]["subflow"], "Greet")
        self.assertEqual(info["call_action"]["arguments"], "who=")
        self.assertIn("part of this project", info["notes"])

    def test_the_prompt_teaches_extract_new_and_the_open_subflow_rule(self):
        from webstudio.ai.agent.default_prompts import DEFAULT_BUILD_PROMPT
        text = DEFAULT_BUILD_PROMPT
        for phrase in (r"subflows\new\<name>",
                       r"subflows\extract\<name>\<first id>",
                       r"subflows\rename\<name>\<new name>",
                       "belongs to the project",
                       "goes into the subflow, not the project"):
            self.assertIn(phrase, text)


if __name__ == "__main__":
    unittest.main()
