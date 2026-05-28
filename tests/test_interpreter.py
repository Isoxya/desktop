# -*- coding: utf-8 -*-
"""The action loop and the split action modules, without a browser."""

import os
import queue
import tempfile
import unittest

from webstudio.actions.registry import new_action
from webstudio.actions.runtime.browser import DEFAULT_TIMEOUT, get_timeout
from webstudio.actions.runtime.interpreter import execute_actions


class FakeWindow:
    def __init__(self):
        self.webdriver_config = {"wait_timeout": 1}
        self.ui_queue = queue.Queue()
        self.active_driver = None
        self.active_process = None
        self.stop_requested = False
        self.messages = []

    def check_pause_and_stop(self):
        return self.stop_requested

    def log_message(self, message):
        self.messages.append(message)


def make(name, **settings):
    action = new_action(name)
    action.update(settings)
    return action


class InterpreterTest(unittest.TestCase):
    def setUp(self):
        self.window = FakeWindow()
        self.variables = {}

    def run_actions(self, actions):
        return execute_actions(self.window, actions, self.variables, None)

    def test_set_math_and_copy(self):
        self.run_actions([
            make("Set_Variable", assignment="count = 5"),
            make("Set_Variable", assignment="flag = true"),
            make("Math_Operation", assignment="total = @count + 3"),
            make("Set_Variable", assignment="copy = @flag"),
        ])
        self.assertEqual(self.variables["count"], 5)
        self.assertIs(self.variables["flag"], True)
        self.assertEqual(self.variables["total"], 8)
        self.assertIs(self.variables["copy"], True)

    def test_if_else_runs_one_branch(self):
        self.run_actions([
            make("Set_Variable", assignment="count = 5"),
            make("If_Condition", condition="@count == 5", children=[
                make("Set_Variable", assignment="branch = yes"),
            ]),
            make("Else_Block", children=[
                make("Set_Variable", assignment="branch = no"),
            ]),
        ])
        self.assertEqual(self.variables["branch"], "yes")

        self.variables = {}
        self.run_actions([
            make("Set_Variable", assignment="count = 1"),
            make("If_Condition", condition="@count == 5", children=[
                make("Set_Variable", assignment="branch = yes"),
            ]),
            make("Else_Block", children=[
                make("Set_Variable", assignment="branch = no"),
            ]),
        ])
        self.assertEqual(self.variables["branch"], "no")

    def test_repeat_and_while_loop(self):
        self.run_actions([
            make("Set_Variable", assignment="n = 0"),
            make("Repeat_Loop", count="3", children=[
                make("Math_Operation", assignment="n = @n + 1"),
            ]),
            make("While_Loop", condition="@n < 5", children=[
                make("Math_Operation", assignment="n = @n + 1"),
            ]),
        ])
        self.assertEqual(self.variables["n"], 5)

    def test_else_if_chain_runs_only_the_first_true_branch(self):
        self.run_actions([
            make("Set_Variable", assignment="count = 2"),
            make("If_Condition", condition="@count == 1", children=[
                make("Set_Variable", assignment="branch = one"),
            ]),
            make("Else_If", condition="@count == 2", children=[
                make("Set_Variable", assignment="branch = two"),
            ]),
            make("Else_If", condition="@count == 3", children=[
                make("Set_Variable", assignment="branch = three"),
            ]),
            make("Else_Block", children=[
                make("Set_Variable", assignment="branch = other"),
            ]),
        ])
        self.assertEqual(self.variables["branch"], "two")

    def test_continue_skips_the_rest_of_the_iteration(self):
        self.run_actions([
            make("Set_Variable", assignment="n = 0"),
            make("Set_Variable", assignment="seen = ''"),
            make("Repeat_Loop", count="4", children=[
                make("Math_Operation", assignment="n = @n + 1"),
                make("If_Condition", condition="@n == 2", children=[
                    make("Continue"),
                ]),
                make("Math_Operation", assignment="seen = @seen + x"),
            ]),
        ])
        self.assertEqual(self.variables["n"], 4)
        self.assertEqual(self.variables["seen"], "xxx")

    def test_for_each_over_list_dictionary_and_range(self):
        self.variables = {
            "items": ["a", "b"],
            "data": {"one": 1, "two": 2},
            "total": 0,
        }
        self.run_actions([
            make("For_Each", source="@items", item_var="item",
                 index_var="index", children=[
                     make("Set_Variable", assignment="last = @item"),
                     make("Set_Variable", assignment="last_index = @index"),
                 ]),
            make("For_Each", source="@data", mode="Dictionary values",
                 item_var="value", key_var="key", children=[
                     make("Math_Operation", assignment="total = @total + @value"),
                 ]),
            make("For_Each", source="1..3", mode="Number range",
                 item_var="number", children=[
                     make("Math_Operation", assignment="total = @total + @number"),
                 ]),
        ])
        self.assertEqual(self.variables["last"], "b")
        self.assertEqual(self.variables["last_index"], 1)
        self.assertEqual(self.variables["key"], "two")
        self.assertEqual(self.variables["total"], 9)

    def test_assert_value_stops_on_false(self):
        with self.assertRaises(AssertionError):
            self.run_actions([
                make("Assert_Value", expression="false",
                     message="not there"),
            ])

    def test_loop_guard_stops_an_infinite_while(self):
        self.window.webdriver_config["max_loop_iterations"] = 3
        with self.assertRaises(RuntimeError):
            self.run_actions([
                make("While_Loop", condition="true", children=[]),
            ])

    def test_break_leaves_only_the_loop(self):
        self.run_actions([
            make("Set_Variable", assignment="n = 0"),
            make("Repeat_Loop", count="10", children=[
                make("Math_Operation", assignment="n = @n + 1"),
                make("Break"),
            ]),
            make("Set_Variable", assignment="after = yes"),
        ])
        self.assertEqual(self.variables["n"], 1)
        self.assertEqual(self.variables["after"], "yes")

    def test_try_catch_and_finally(self):
        self.variables = {"items": []}
        self.run_actions([
            make("Try_Catch", save_to="problem", children=[
                make("Get_List_Item_by_Index", list="@items", index="0"),
            ]),
            make("Catch_Block", children=[
                make("Set_Variable", assignment="caught = yes"),
            ]),
            make("Finally_Block", children=[
                make("Set_Variable", assignment="finished = yes"),
            ]),
        ])
        self.assertEqual(self.variables["caught"], "yes")
        self.assertEqual(self.variables["finished"], "yes")
        self.assertIn("problem", self.variables)
        self.assertIn("out of range", self.variables["problem"])

    def test_legacy_dictionary_actions_still_run(self):
        self.variables["data"] = {}
        self.run_actions([
            make("Update_Dictionary_Item", dictionary="@data", key="a", value="1"),
            make("Get_Dictionary_Item", dictionary="@data", key="a",
                 save_to="item"),
        ])
        self.assertEqual(self.variables["data"], {"a": 1})
        self.assertEqual(self.variables["item"], 1)

    def test_scripting_and_file_actions(self):
        self.run_actions([
            make("Run_Python_Code", code="variables['made'] = 41 + 1"),
            make("RegEx_Match_Extract", pattern=r"(\d+)", text="item 42",
                 group="1", save_to="number"),
        ])
        self.assertEqual(self.variables["made"], 42)
        self.assertEqual(self.variables["number"], "42")

        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "note.txt")
            with open(source, "w", encoding="utf-8") as handle:
                handle.write("hello")
            self.run_actions([
                make("Open_File", path=source, save_to="text"),
            ])
            self.assertEqual(self.variables["text"], "hello")

    def test_no_run_handler_warns_instead_of_raising(self):
        # A legacy/unknown name skips with a warning, as the old executor did.
        self.run_actions([{"name": "Not_An_Action"}])
        self.assertTrue(any("not implemented" in message
                            for message in self.window.messages))


class BrowserTimeoutTest(unittest.TestCase):
    def test_wait_timeout_comes_from_the_project_config(self):
        window = FakeWindow()
        self.assertEqual(get_timeout(window), 1.0)
        window.webdriver_config = {}
        self.assertEqual(get_timeout(window), DEFAULT_TIMEOUT)
        window.webdriver_config = None
        self.assertEqual(get_timeout(window), DEFAULT_TIMEOUT)
        window.webdriver_config = {"wait_timeout": "not-a-number"}
        self.assertEqual(get_timeout(window), DEFAULT_TIMEOUT)


if __name__ == "__main__":
    unittest.main()
