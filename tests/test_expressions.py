# -*- coding: utf-8 -*-
"""The safe expression language: precedence, coercion, and errors."""

import unittest

from webstudio.actions.runtime.expressions import (
    ExpressionError, ExpressionSyntaxError, evaluate_expression,
    parse_expression, validate_expression,
)
from webstudio.actions.runtime.expressions.nodes import Binary, Literal


class ExpressionTest(unittest.TestCase):
    def setUp(self):
        self.variables = {
            "count": 5,
            "name": "  Alice  ",
            "active": True,
            "items": ["first", "second"],
            "data": {"role": "admin", "nested": {"n": 2}},
            "text": "hello world",
        }

    def evaluate(self, text):
        return evaluate_expression(text, self.variables)

    def test_precedence_and_parentheses(self):
        self.assertEqual(self.evaluate("1 + 2 * 3"), 7)
        self.assertEqual(self.evaluate("(1 + 2) * 3"), 9)
        self.assertEqual(self.evaluate("10 - 2 - 3"), 5)
        self.assertEqual(self.evaluate("7 % 4"), 3)
        self.assertEqual(self.evaluate("7 / 2"), 3.5)

    def test_boolean_logic_short_circuits(self):
        self.assertTrue(self.evaluate("@count == 5 and @active"))
        self.assertFalse(self.evaluate("@count == 5 and not @active"))
        self.assertTrue(self.evaluate("false or @count == 5"))
        self.assertTrue(self.evaluate("!false"))

        calls = []

        def fail():
            calls.append(True)
            return True

        # The parser does not expose function definitions, so use a missing
        # function on the right to prove short-circuiting skips evaluation.
        self.assertFalse(self.evaluate("false and no_such_function()"))
        self.assertEqual(calls, [])

    def test_references_and_container_paths(self):
        self.assertEqual(self.evaluate("@items[0]"), "first")
        self.assertEqual(self.evaluate("@data['role']"), "admin")
        self.assertEqual(self.evaluate("@data.nested.n"), 2)

    def test_comparison_coercion_keeps_old_conditions(self):
        self.assertTrue(self.evaluate("@count == '5'"))
        self.assertTrue(self.evaluate("@count > 3"))
        self.assertTrue(self.evaluate("@name == Alice"))
        self.assertTrue(self.evaluate("@active == true"))
        self.assertTrue(self.evaluate("@active == 'true'"))

    def test_string_and_list_operators(self):
        self.assertTrue(self.evaluate("@text contains 'world'"))
        self.assertTrue(self.evaluate("@text startsWith 'hello'"))
        self.assertTrue(self.evaluate("@text endsWith 'world'"))
        self.assertTrue(self.evaluate("@text matches 'h.llo'"))
        self.assertTrue(self.evaluate("'first' in @items"))
        self.assertTrue(self.evaluate("@data contains 'role'"))

    def test_functions(self):
        self.assertEqual(self.evaluate("len(@items)"), 2)
        self.assertEqual(self.evaluate("upper(@name)"), "  ALICE  ")
        self.assertEqual(self.evaluate("trim(@name)"), "Alice")
        self.assertEqual(self.evaluate("int('42')"), 42)
        self.assertEqual(self.evaluate("json('{\"a\": 1}')")["a"], 1)
        self.assertTrue(self.evaluate("matches(@text, 'world')"))

    def test_missing_variable_is_an_error_when_strict(self):
        with self.assertRaises(ExpressionError):
            evaluate_expression("@missing == 1", {}, strict=True)

    def test_missing_variable_keeps_legacy_condition_behavior(self):
        self.assertFalse(self.evaluate("@missing == 1"))

    def test_division_by_zero_is_reported(self):
        with self.assertRaises(ExpressionError) as caught:
            self.evaluate("1 / 0")
        self.assertIn("Division by zero", str(caught.exception))

    def test_syntax_error_points_at_the_bad_token(self):
        with self.assertRaises(ExpressionSyntaxError) as caught:
            parse_expression("@count >")
        self.assertIsNotNone(caught.exception.position)
        self.assertIn("character", str(caught.exception))

    def test_validate_expression_returns_a_message(self):
        self.assertIsNone(validate_expression("@count > 1"))
        self.assertIn("incomplete", validate_expression("@count >"))

    def test_ast_nodes_are_data_only(self):
        tree = parse_expression("1 + 2")
        self.assertIsInstance(tree, Binary)
        self.assertIsInstance(tree.left, Literal)


if __name__ == "__main__":
    unittest.main()
