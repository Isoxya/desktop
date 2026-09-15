# -*- coding: utf-8 -*-
"""UX-13: variable settings accept a dynamic ``= expression`` path."""

import types
import unittest
import queue

from webstudio.actions.registry import (
    ACTION_SPECS, get_spec, normalize_action, validate_action,
)
from webstudio.actions.runtime.interpreter import execute_actions
from webstudio.actions.runtime.variable_paths import (
    is_dynamic_path, resolve_variable_params, resolve_variable_path,
    validate_variable_path_expression,
)
from webstudio.actions.spec import ParamType


class DynamicPathSpecTest(unittest.TestCase):
    def test_copy_and_move_allow_expressions(self):
        for name in ("Copy_Variable", "Move_Variable"):
            spec = get_spec(name)
            for key in ("source", "destination"):
                self.assertTrue(spec.param(key).allow_expression,
                                f"{name}.{key}")

    def test_output_save_to_allows_expressions(self):
        spec = get_spec("String_Operation")
        self.assertTrue(spec.param("save_to").allow_expression)

    def test_every_variable_setting_allows_expressions(self):
        for spec in ACTION_SPECS:
            for param in spec.params_with_retry:
                if param.type is ParamType.VARIABLE:
                    self.assertTrue(
                        param.allow_expression,
                        f"{spec.name}.{param.key}")


class DynamicPathNormalizationTest(unittest.TestCase):
    def test_expression_is_not_turned_into_a_reference(self):
        action = normalize_action({
            "name": "Copy_Variable",
            "source": "@draft",
            "destination": '= "item_" + @index',
        })
        self.assertEqual(action["destination"], '= "item_" + @index')
        self.assertEqual(action["source"], "@draft")

    def test_invalid_expression_is_a_validation_problem(self):
        action = normalize_action({
            "name": "Copy_Variable",
            "source": "@draft",
            "destination": '= "item_" +',
        })
        problems = validate_action(action)
        self.assertTrue(any("expression" in problem.lower()
                            for problem in problems), problems)


class DynamicPathResolutionTest(unittest.TestCase):
    def test_plain_paths_are_unchanged(self):
        self.assertEqual(resolve_variable_path("@items[0]", {}), "items[0]")
        self.assertFalse(is_dynamic_path("@items[0]"))

    def test_expression_resolves_to_a_path(self):
        variables = {"index": 2}
        self.assertEqual(
            resolve_variable_path('= "item_" + @index', variables),
            "item_2")
        self.assertTrue(is_dynamic_path('= "item_" + @index'))

    def test_invalid_expression_has_a_readable_error(self):
        with self.assertRaises(ValueError) as raised:
            resolve_variable_path('= "item_" +', {})
        self.assertIn("expression", str(raised.exception).lower())

    def test_empty_result_is_rejected(self):
        with self.assertRaises(ValueError) as raised:
            resolve_variable_path('= ""', {})
        self.assertIn("path", str(raised.exception).lower())

    def test_expression_syntax_validation(self):
        self.assertEqual(validate_variable_path_expression("@items"), "")
        self.assertEqual(
            validate_variable_path_expression('= "item_" + @index'), "")
        self.assertTrue(validate_variable_path_expression('= "item_" +'))


class VariableParameterResolutionTest(unittest.TestCase):
    def test_every_variable_parameter_is_resolved_before_the_action_runs(self):
        spec = get_spec("Call_Subflow")
        action = {
            "name": "Call_Subflow",
            "subflow": "Example",
            "arguments": "",
            "save_to": '= "output_" + @index',
        }
        resolved = resolve_variable_params(
            action, spec, {"index": 4}, None)
        self.assertEqual(resolved["save_to"], "output_4")
        self.assertEqual(action["save_to"], '= "output_" + @index')

    def test_plain_actions_are_reused(self):
        spec = get_spec("Delete_Variable")
        action = {"name": "Delete_Variable", "variable": "@items[0]"}
        self.assertIs(
            resolve_variable_params(action, spec, {}, None), action)

    def test_at_prefixed_variable_keeps_its_prefix(self):
        spec = get_spec("Delete_Variable")
        resolved = resolve_variable_params(
            {"name": "Delete_Variable", "variable": '= "items[0]"'},
            spec, {}, None)
        self.assertEqual(resolved["variable"], "@items[0]")


class _RunWindow:
    def __init__(self):
        self.webdriver_config = {"wait_timeout": 1}
        self.default_webdriver_config = {}
        self.ui_queue = queue.Queue()
        self.active_driver = None
        self.active_process = None
        self.stop_requested = False

    def check_pause_and_stop(self):
        return False


class DynamicPathInterpreterTest(unittest.TestCase):
    def test_interpreter_resolves_any_variable_setting(self):
        variables = {"items": ["a", "b"]}
        execute_actions(
            _RunWindow(),
            [{
                "name": "Delete_Variable",
                "variable": '= "items[" + "0" + "]"',
            }],
            variables,
            None,
        )
        self.assertEqual(variables["items"], ["b"])


class DynamicPathRuntimeTest(unittest.TestCase):
    def _ctx(self, action, variables):
        return types.SimpleNamespace(
            action=action,
            runtime_vars=variables,
            pw=None,
            notify=lambda: None,
        )

    def test_copy_writes_to_the_resolved_destination(self):
        from webstudio.actions.core_actions import _copy_variable

        variables = {"index": 1, "draft": "hello", "item_1": ""}
        ctx = self._ctx({
            "name": "Copy_Variable",
            "source": "@draft",
            "destination": '= "item_" + @index',
        }, variables)

        _copy_variable(ctx)

        self.assertEqual(variables["item_1"], "hello")

    def test_move_reads_from_the_resolved_source(self):
        from webstudio.actions.core_actions import _move_variable

        variables = {"index": 1, "item_1": "hello", "published": ""}
        ctx = self._ctx({
            "name": "Move_Variable",
            "source": '= "item_" + @index',
            "destination": "@published",
        }, variables)

        _move_variable(ctx)

        self.assertEqual(variables["published"], "hello")
        self.assertNotIn("item_1", variables)

    def test_output_save_to_resolves_a_dynamic_path(self):
        from webstudio.actions.runtime.values import set_variable_target

        variables = {"index": 2}
        set_variable_target(
            '= "result_" + @index', "done", variables, None,
            action_name="String Operation")
        self.assertEqual(variables["result_2"], "done")

    def test_action_context_output_resolves_a_dynamic_path(self):
        from webstudio.actions.runtime.context import ActionContext

        ctx = ActionContext(
            None, {"save_to": '= "result_" + @index'},
            {"index": 3}, types.SimpleNamespace())
        self.assertEqual(ctx.dest("save_to", "fallback"), "result_3")


if __name__ == "__main__":
    unittest.main()
