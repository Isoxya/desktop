# -*- coding: utf-8 -*-
"""Extracting actions into a project subflow keeps what the workflow does."""

import copy
import unittest

from webstudio.actions.runtime.interpreter import execute_actions
from webstudio.actions.tree import ensure_action_ids
from webstudio.graph.edit import GraphEditError
from webstudio.graph.extract import ExtractError, extract_to_local, plan
from webstudio.project.local_subflows import find_local, visible_subflows
from tests.test_subflows import FakeWindow


def setv(text):
    return {"name": "Set_Variable", "assignment": text}


def calc(text):
    return {"name": "Math_Operation", "assignment": text}


def loop(*children, source="@rows"):
    return {"name": "For_Each", "source": source, "item_var": "row",
            "children": list(children)}


class Target:
    def __init__(self, actions, variables=None):
        self.actions = actions
        self.variables = variables if variables is not None else {}
        self.local_subflows = []
        self.undo = []
        self.changes = 0
        self.locked = False
        self.is_running = False
        ensure_action_ids(actions)

    def edits_locked(self):
        return self.locked

    def push_undo_state(self):
        self.undo.append((copy.deepcopy(self.actions),
                          copy.deepcopy(self.local_subflows)))

    def command_changed(self, variables=False):
        self.changes += 1
        ensure_action_ids(self.actions)
        for record in self.local_subflows:
            ensure_action_ids(record["actions"])


def run(actions, variables, local=()):
    window = FakeWindow(visible_subflows(list(local), []))
    values = copy.deepcopy(variables)
    execute_actions(window, copy.deepcopy(actions), values, None)
    return values


def names(actions):
    return [a.get("name") for a in actions]


class EquivalenceTest(unittest.TestCase):
    """The workflow ends with the same variables, whatever was extracted."""

    def check(self, actions, picked, variables=None, name="Step",
              inside=()):
        """``inside`` names values only the moved actions use; they stay in
        the subflow, so they are not compared."""
        variables = variables or {}
        before = run(actions, variables)
        target = Target(copy.deepcopy(actions), copy.deepcopy(variables))
        extract_to_local(target, picked, name)
        after = run(target.actions, variables, target.local_subflows)
        # The call's result variable is new; everything else must match.
        for key, value in before.items():
            if key not in inside:
                self.assertEqual(after.get(key), value, key)
        return target

    def test_values_flow_in_and_the_results_come_back(self):
        actions = [setv("a = 2"), calc("b = @a + 1"), calc("c = @b * 10"),
                   calc("d = @c + 5")]
        target = self.check(actions, ["a2", "a3"], inside=("b",))
        self.assertEqual(names(target.actions),
                         ["Set_Variable", "Call_Subflow", "Set_Variable",
                          "Math_Operation"])
        call = target.actions[1]
        self.assertEqual(call["subflow"], "Step")
        self.assertEqual(call["arguments"], "a=@a")
        self.assertEqual(call["save_to"], "step_result")
        self.assertEqual(target.actions[2]["assignment"],
                         "c = @step_result.c")

    def test_the_subflow_holds_the_actions_and_returns_what_is_needed(self):
        target = self.check(
            [setv("a = 2"), calc("b = @a + 1"), calc("c = @b * 10"),
             setv("d = @c")], ["a2", "a3"], inside=("b",))
        record = find_local(target.local_subflows, "Step")
        self.assertEqual(names(record["actions"]),
                         ["Math_Operation", "Math_Operation", "Return"])
        self.assertEqual(record["actions"][-1]["variables"], "c")
        self.assertEqual(record["subflow_inputs"], ["a"])
        self.assertEqual(set(record["variables"]), {"a", "c"})
        self.assertTrue(record["local"])
        self.assertEqual([a["id"] for a in record["actions"]],
                         ["a1", "a2", "a3"])

    def test_changing_a_variable_that_already_existed_is_kept(self):
        actions = [setv("total = 1"), calc("total = @total + 4"),
                   calc("total = @total * 2")]
        target = self.check(actions, ["a2", "a3"])
        self.assertEqual(target.actions[1]["arguments"], "total=@total")
        self.assertEqual(target.actions[2]["assignment"],
                         "total = @step_result.total")

    def test_a_project_variable_that_is_changed_is_passed_and_returned(self):
        actions = [calc("state.count = @state.count + 1"),
                   setv("flag = true")]
        self.check(actions, ["a1"], {"state": {"count": 4}, "flag": False})

    def test_a_loop_with_its_body_moves_as_one(self):
        actions = [setv("total = 0"),
                   loop(calc("total = @total + @row"), setv("last = @row")),
                   setv("out = @total")]
        target = self.check(actions, ["a2"], {"rows": [1, 2, 3]},
                            inside=("row", "last"))
        self.assertEqual(names(target.actions)[1], "Call_Subflow")
        record = find_local(target.local_subflows, "Step")
        self.assertEqual(record["actions"][0]["name"], "For_Each")

    def test_actions_that_use_nothing_and_give_nothing_make_a_plain_call(self):
        actions = [setv("a = 1"), {"name": "Wait", "seconds": "0"},
                   setv("b = 2")]
        target = self.check(actions, ["a2"])
        call = target.actions[1]
        self.assertEqual((call["arguments"], call["save_to"]), ("", ""))
        record = find_local(target.local_subflows, "Step")
        self.assertEqual(names(record["actions"]), ["Wait"])

    def test_an_if_with_its_else_moves_together(self):
        actions = [
            setv("x = 5"),
            {"name": "If_Condition", "condition": "@x > 3",
             "children": [setv("y = 1")]},
            {"name": "Else_Block", "children": [setv("y = 2")]},
            setv("z = @y")]
        target = self.check(actions, ["a2"])
        record = find_local(target.local_subflows, "Step")
        self.assertEqual(names(record["actions"]),
                         ["If_Condition", "Else_Block", "Return"])


class RefusalTest(unittest.TestCase):
    def target(self, *actions, variables=None):
        return Target(list(actions), variables)

    def test_a_return_a_break_and_a_loose_continue_are_refused(self):
        for bad in ({"name": "Return", "variables": ""},
                    {"name": "Break"}, {"name": "Continue"}):
            t = self.target(setv("a = 1"), bad)
            with self.assertRaises(ExtractError, msg=bad["name"]):
                extract_to_local(t, ["a2"], "X")
            self.assertEqual((t.undo, t.local_subflows), ([], []))

    def test_a_break_inside_a_chosen_loop_is_fine(self):
        t = self.target(loop({"name": "Break"}), variables={"rows": [1]})
        extract_to_local(t, ["a1"], "X")
        self.assertEqual(len(t.local_subflows), 1)

    def test_actions_must_be_together(self):
        t = self.target(setv("a = 1"), setv("b = 2"), setv("c = 3"))
        with self.assertRaises(ExtractError):
            extract_to_local(t, ["a1", "a3"], "X")

    def test_actions_must_share_a_list(self):
        t = self.target(setv("a = 1"), loop(setv("b = 2")))
        with self.assertRaises(ExtractError):
            extract_to_local(t, ["a1", "a3"], "X")

    def test_part_of_an_if_or_try_cannot_be_chosen_alone(self):
        t = self.target(
            {"name": "If_Condition", "condition": "@a", "children": []},
            {"name": "Else_Block", "children": []})
        with self.assertRaises(ExtractError):
            extract_to_local(t, ["a2"], "X")

    def test_names_must_be_valid_and_free(self):
        t = self.target(setv("a = 1"))
        for bad in ("", "a=b"):
            with self.assertRaises(ExtractError):
                extract_to_local(t, ["a1"], bad)
        extract_to_local(t, ["a1"], "Fine")
        t.actions.append(setv("b = 1"))
        ensure_action_ids(t.actions)
        with self.assertRaises(ExtractError):
            extract_to_local(t, ["a3"], "fine")
        with self.assertRaises(ExtractError):
            extract_to_local(t, ["a3"], "Lib", library_names=["lib"])

    def test_nothing_changes_when_locked_or_running(self):
        t = self.target(setv("a = 1"))
        t.locked = True
        with self.assertRaises(GraphEditError):
            extract_to_local(t, ["a1"], "X")
        t.locked = False
        t.is_running = True
        with self.assertRaises(GraphEditError):
            extract_to_local(t, ["a1"], "X")
        self.assertEqual((t.undo, t.local_subflows), ([], []))

    def test_unknown_or_no_ids_are_refused(self):
        t = self.target(setv("a = 1"))
        for ids in ([], ["a99"]):
            with self.assertRaises(GraphEditError):
                extract_to_local(t, ids, "X")


class PlanTest(unittest.TestCase):
    def test_planning_changes_nothing_and_says_what_would_happen(self):
        t = Target([setv("a = 1"), setv("b = @a"), setv("c = @b")])
        before = copy.deepcopy(t.actions)
        result, _ = plan(t, ["a2"], "Step")
        self.assertEqual((result.inputs, result.outputs, result.created),
                         (["a"], ["b"], ["b"]))
        self.assertEqual(t.actions, before)
        self.assertEqual(t.local_subflows, [])

    def test_python_code_gets_a_warning(self):
        t = Target([{"name": "Run_Python_Code", "code": "x = 1"}])
        result, _ = plan(t, ["a1"], "Step")
        self.assertTrue(result.warnings)

    def test_it_is_one_undo_step(self):
        t = Target([setv("a = 1"), setv("b = @a")])
        extract_to_local(t, ["a2"], "Step")
        self.assertEqual((len(t.undo), t.changes), (1, 1))
        actions, local = t.undo[0]
        self.assertEqual(names(actions), ["Set_Variable", "Set_Variable"])
        self.assertEqual(local, [])

    def test_the_result_variable_avoids_names_in_use(self):
        t = Target([setv("a = 1"), setv("b = @a"), setv("step_result = 0"),
                    setv("c = @b")])
        extract_to_local(t, ["a2"], "Step")
        self.assertEqual(t.actions[1]["save_to"], "step_result_2")


if __name__ == "__main__":
    unittest.main()
