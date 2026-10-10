# -*- coding: utf-8 -*-
"""The action loop and the split action modules, without a browser."""

import contextlib
import io
import os
import queue
import tempfile
import unittest
from unittest import mock

from webstudio.actions.registry import (
    _REGISTERED, action, new_action, validate_action,
)
from webstudio.actions.runtime import interpreter as interpreter_module
from webstudio.actions.runtime.browser import DEFAULT_TIMEOUT, get_timeout
from webstudio.actions.runtime.errors import ControlFlow
from webstudio.actions.runtime.execution.errors import ActionError
from webstudio.actions.runtime.interpreter import (
    execute_actions, execute_skipped_action,
)
from webstudio.actions.spec import ActionSpec


class FakeWindow:
    def __init__(self):
        self.webdriver_config = {"wait_timeout": 1}
        self.default_webdriver_config = {"max_loop_iterations": 10000}
        self.ui_queue = queue.Queue()
        self.active_driver = None
        self.active_process = None
        self.stop_requested = False

    def check_pause_and_stop(self):
        return self.stop_requested



def make(name, **settings):
    action = new_action(name)
    action.update(settings)
    return action


def _stop_now(ctx):
    ctx.pw.stop_requested = True
    return ControlFlow.STOP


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
        with self.assertRaises(ActionError) as raised:
            self.run_actions([
                make("Assert_Value", expression="false",
                     message="not there"),
            ])
        self.assertEqual(raised.exception.code, "assertion_failed")
        self.assertEqual(str(raised.exception), "not there")

    def test_loop_guard_stops_an_infinite_while(self):
        # Execution limits come from the application settings, not the project.
        self.window.webdriver_config["max_loop_iterations"] = 0
        self.window.default_webdriver_config["max_loop_iterations"] = 3
        with self.assertRaises(ActionError) as raised:
            self.run_actions([
                make("While_Loop", condition="true", children=[]),
            ])
        self.assertEqual(raised.exception.code, "runtime_error")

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
                make("List_Operation", list="@items", operation="Remove At", index="0"),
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
        self.assertNotIn("error_code", self.variables)
        self.assertNotIn("error_details", self.variables)

    def test_try_catch_records_structured_error(self):
        self.variables = {"items": []}
        self.run_actions([
            make("Try_Catch", save_to="problem",
                 save_error_code="problem_code",
                 save_error_details="problem_details", children=[
                     make("List_Operation", list="@items", operation="Remove At", index="0"),
                 ]),
            make("Catch_Block", children=[
                make("Set_Variable", assignment="caught = yes"),
            ]),
        ])
        self.assertEqual(self.variables["problem_code"],
                         "index_out_of_range")
        details = self.variables["problem_details"]
        self.assertEqual(details["action"], "List_Operation")
        self.assertEqual(details["index"], 0)

    def test_catch_filter_by_error_code(self):
        self.variables = {"items": []}
        self.run_actions([
            make("Try_Catch", children=[
                make("List_Operation", list="@items", operation="Remove At", index="0"),
            ]),
            make("Catch_Block", error_code="index_out_of_range", children=[
                make("Set_Variable", assignment="caught = yes"),
            ]),
            make("Finally_Block", children=[
                make("Set_Variable", assignment="finished = yes"),
            ]),
        ])
        self.assertEqual(self.variables["caught"], "yes")
        self.assertEqual(self.variables["finished"], "yes")

    def test_catch_filter_skips_other_codes_and_finally_still_runs(self):
        self.variables = {"items": []}
        with self.assertRaises(ActionError) as raised:
            self.run_actions([
                make("Try_Catch", children=[
                    make("List_Operation", list="@items", operation="Remove At", index="0"),
                ]),
                make("Catch_Block", error_code="timeout", children=[
                    make("Set_Variable", assignment="caught = yes"),
                ]),
                make("Finally_Block", children=[
                    make("Set_Variable", assignment="finished = yes"),
                ]),
            ])
        self.assertEqual(raised.exception.code, "index_out_of_range")
        self.assertEqual(self.variables["finished"], "yes")
        self.assertNotIn("caught", self.variables)

    def test_catch_filter_by_message_pattern(self):
        self.variables = {"items": []}
        self.run_actions([
            make("Try_Catch", children=[
                make("List_Operation", list="@items", operation="Remove At", index="0"),
            ]),
            make("Catch_Block", message_pattern="out of range", children=[
                make("Set_Variable", assignment="caught = yes"),
            ]),
        ])
        self.assertEqual(self.variables["caught"], "yes")

    def test_finally_runs_on_break(self):
        self.run_actions([
            make("Repeat_Loop", count="3", children=[
                make("Try_Catch", children=[make("Break")]),
                make("Finally_Block", children=[
                    make("Set_Variable", assignment="finished = yes"),
                ]),
            ]),
            make("Set_Variable", assignment="after = yes"),
        ])
        self.assertEqual(self.variables["finished"], "yes")
        self.assertEqual(self.variables["after"], "yes")

    def test_finally_runs_on_continue(self):
        self.run_actions([
            make("Set_Variable", assignment="n = 0"),
            make("Repeat_Loop", count="3", children=[
                make("Try_Catch", children=[make("Continue")]),
                make("Finally_Block", children=[
                    make("Math_Operation", assignment="n = @n + 1"),
                ]),
            ]),
        ])
        self.assertEqual(self.variables["n"], 3)

    def test_finally_runs_on_return(self):
        _, flow = self.run_actions([
            make("Try_Catch", children=[make("Return")]),
            make("Finally_Block", children=[
                make("Set_Variable", assignment="finished = yes"),
            ]),
            make("Set_Variable", assignment="after = yes"),
        ])
        self.assertIsNotNone(flow)
        self.assertIs(flow.kind, ControlFlow.RETURN)
        self.assertEqual(self.variables["finished"], "yes")
        self.assertNotIn("after", self.variables)

    def test_finally_runs_on_stop_with_a_bounded_cleanup(self):
        action(ActionSpec("Test_Stop", "Test", "Request stop"), run=_stop_now)
        self.addCleanup(lambda: _REGISTERED.pop("Test_Stop", None))
        _, flow = self.run_actions([
            make("Try_Catch", children=[make("Test_Stop")]),
            make("Finally_Block", children=[
                make("Set_Variable", assignment="finished = yes"),
            ]),
            make("Set_Variable", assignment="after = yes"),
        ])
        self.assertIsNotNone(flow)
        self.assertIs(flow.kind, ControlFlow.STOP)
        self.assertEqual(self.variables["finished"], "yes")
        self.assertNotIn("after", self.variables)

    def test_rethrow_reaches_the_outer_catch(self):
        self.variables = {"items": []}
        self.run_actions([
            make("Try_Catch", children=[
                make("Try_Catch", children=[
                    make("List_Operation", list="@items", operation="Remove At", index="0"),
                ]),
                make("Catch_Block", children=[make("Rethrow")]),
                make("Finally_Block", children=[
                    make("Set_Variable", assignment="inner_finished = yes"),
                ]),
            ]),
            make("Catch_Block", children=[
                make("Set_Variable", assignment="outer_caught = yes"),
            ]),
            make("Finally_Block", children=[
                make("Set_Variable", assignment="outer_finished = yes"),
            ]),
        ])
        self.assertEqual(self.variables["inner_finished"], "yes")
        self.assertEqual(self.variables["outer_caught"], "yes")
        self.assertEqual(self.variables["outer_finished"], "yes")

    def test_rethrow_outside_a_catch_reports_an_action_error(self):
        with self.assertRaises(ActionError) as raised:
            self.run_actions([make("Rethrow")])
        self.assertIn("outside a Catch Block", str(raised.exception))

    def test_catch_pattern_is_validated(self):
        problems = validate_action(make("Catch_Block", message_pattern="["))
        self.assertTrue(any("regular expression" in problem
                            for problem in problems))

    def test_standalone_catch_and_finally_warn(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.run_actions([
                make("Catch_Block"),
                make("Finally_Block"),
            ])
        warnings = [line for line in output.getvalue().splitlines()
                    if "no preceding" in line]
        self.assertEqual(len(warnings), 2)

    def test_organization_between_try_and_catch_still_runs(self):
        self.variables = {"items": []}
        self.run_actions([
            make("Try_Catch", children=[
                make("List_Operation", list="@items", operation="Remove At", index="0"),
            ]),
            make("Action_Group", children=[
                make("Set_Variable", assignment="between = yes"),
            ]),
            make("Catch_Block", children=[
                make("Set_Variable", assignment="caught = yes"),
            ]),
            make("Finally_Block", children=[
                make("Set_Variable", assignment="finished = yes"),
            ]),
        ])
        self.assertEqual(self.variables["between"], "yes")
        self.assertEqual(self.variables["caught"], "yes")
        self.assertEqual(self.variables["finished"], "yes")

    def test_start_index_resumes_in_the_middle(self):
        actions = [
            make("Math_Operation", assignment="n = @n + 1"),
            make("Math_Operation", assignment="n = @n + 1"),
            make("Math_Operation", assignment="n = @n + 1"),
        ]
        self.variables = {"n": 0}
        execute_actions(
            self.window, actions, self.variables, None, start_index=1)
        self.assertEqual(self.variables["n"], 2)

    def test_recovery_snapshot_precedes_the_failed_action(self):
        actions = [
            make("Set_Variable", assignment="step = one"),
            make("Set_Variable", assignment="partial = yes"),
            make("Assert_Value", expression="false", message="boom"),
            make("Set_Variable", assignment="after = yes"),
        ]
        with self.assertRaises(ActionError) as raised:
            execute_actions(
                self.window, actions, self.variables, None,
                track_recovery=True)
        error = raised.exception
        self.assertEqual(error.top_index, 2)
        self.assertEqual(error.pre_snapshot,
                         {"step": "one", "partial": "yes"})
        self.assertNotIn("after", self.variables)

    def test_recovery_reports_the_top_level_index_for_a_nested_failure(self):
        actions = [
            make("Set_Variable", assignment="step = one"),
            make("Action_Group", children=[
                make("Assert_Value", expression="false", message="inner"),
            ]),
        ]
        with self.assertRaises(ActionError) as raised:
            execute_actions(
                self.window, actions, self.variables, None,
                track_recovery=True)
        self.assertEqual(raised.exception.top_index, 1)
        self.assertEqual(raised.exception.pre_snapshot, {"step": "one"})

    def test_recovery_reuses_each_post_action_snapshot(self):
        actions = [
            make("Set_Variable", assignment="n = 1"),
            make("Set_Variable", assignment="n = 2"),
            make("Set_Variable", assignment="n = 3"),
        ]
        with mock.patch(
                "webstudio.actions.runtime.interpreter._recovery_snapshot",
                wraps=interpreter_module._recovery_snapshot) as snapshot:
            execute_actions(
                self.window, actions, self.variables, None,
                track_recovery=True)
        # One snapshot before the first action and one after each action,
        # rather than taking the same state again at the next loop head.
        self.assertEqual(snapshot.call_count, len(actions) + 1)

    def test_skipping_a_plain_action_advances_without_running_it(self):
        actions = [
            make("Set_Variable", assignment="first = yes"),
            make("Set_Variable", assignment="second = yes"),
        ]
        driver, next_index = execute_skipped_action(
            self.window, actions, 0, self.variables)
        self.assertIsNone(driver)
        self.assertEqual(next_index, 1)
        self.assertNotIn("first", self.variables)

    def test_skipping_a_try_catch_still_runs_its_finally(self):
        actions = [
            make("Try_Catch", children=[
                make("Set_Variable", assignment="body = yes"),
            ]),
            make("Catch_Block", children=[
                make("Set_Variable", assignment="caught = yes"),
            ]),
            make("Finally_Block", children=[
                make("Set_Variable", assignment="finished = yes"),
            ]),
            make("Set_Variable", assignment="after = yes"),
        ]
        error = ActionError("boom", code="runtime_error")
        driver, next_index = execute_skipped_action(
            self.window, actions, 0, self.variables, error=error)
        self.assertIsNone(driver)
        self.assertEqual(next_index, 3)
        self.assertNotIn("body", self.variables)
        self.assertNotIn("caught", self.variables)
        self.assertEqual(self.variables["finished"], "yes")

    def test_dictionary_actions_still_run(self):
        self.variables["data"] = {}
        self.run_actions([
            make("Set_Variable", assignment='@data["a"] = 1'),
            make("Dictionary_Operation", dictionary="@data", operation="Get",
                 key="a", save_to="item"),
        ])
        self.assertEqual(self.variables["data"], {"a": 1})
        self.assertEqual(self.variables["item"], 1)

    def test_scripting_and_file_actions(self):
        self.run_actions([
            make("Run_Python_Code", code="variables['made'] = 41 + 1"),
            make("RegEx", operation="Extract group", pattern=r"(\d+)",
                 text="item 42", group="1", save_to="number"),
        ])
        self.assertEqual(self.variables["made"], 42)
        self.assertEqual(self.variables["number"], "42")

        with tempfile.TemporaryDirectory(dir=os.path.expanduser("~")) as folder:
            source = os.path.join(folder, "note.txt")
            with open(source, "w", encoding="utf-8") as handle:
                handle.write("hello")
            self.run_actions([
                make("Load_from_Disk", path=source, save_to="text"),
            ])
            self.assertEqual(self.variables["text"], "hello")

    def test_no_run_handler_warns_instead_of_raising(self):
        # A legacy/unknown name skips with a warning, as the old executor did.
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.run_actions([{"name": "Not_An_Action"}])
        self.assertIn("not implemented", output.getvalue())


class ConcurrentTopLevelTest(unittest.TestCase):
    """Two runs in two threads each count as the top level of their own run."""

    def test_a_run_started_mid_action_is_still_top_level(self):
        import threading

        seen = {}
        entered = threading.Event()
        release = threading.Event()

        def fake(parent, actions, runtime_vars, *args, **kwargs):
            name = threading.current_thread().name
            seen[name] = kwargs.get("top_level")
            if name == "run-a":
                entered.set()
                release.wait(5)
            return (None, None)

        with mock.patch.object(
                interpreter_module, "_execute_actions_impl", fake), \
                mock.patch.object(interpreter_module, "_sync_profiles"):
            thread = threading.Thread(
                target=execute_actions, args=(None, [], {}), name="run-a")
            thread.start()
            self.assertTrue(entered.wait(5))
            execute_actions(None, [], {})
            release.set()
            thread.join(5)

        self.assertTrue(seen["run-a"])
        self.assertTrue(seen["MainThread"])
        self.assertEqual(interpreter_module._exec_depth(), 0)

    def test_a_resumed_continuation_is_still_top_level_for_its_thread(self):
        import threading

        seen = {}

        def continuation(driver, caught):
            seen["depth"] = interpreter_module._exec_depth()
            return "done"

        with mock.patch.object(interpreter_module, "_sync_profiles"):
            from webstudio.actions.runtime.interpreter import resume_actions

            resume_actions(continuation)
        self.assertEqual(seen["depth"], 1)
        self.assertEqual(interpreter_module._exec_depth(), 0)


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
