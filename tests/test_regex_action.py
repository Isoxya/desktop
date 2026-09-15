# -*- coding: utf-8 -*-
"""UX-15: the RegEx action operations and flags."""

import re
import types
import unittest

from webstudio.actions.registry import (
    ACTION_SCHEMA, get_spec, normalize_action,
)


def _resolve(value, variables):
    text = str(value or "")
    if text.startswith("@"):
        return variables.get(text[1:], "")
    return text


def _ctx(action, variables):
    def res(value):
        return _resolve(value, variables)

    def dest(key, default):
        return str(action.get(key) or default).strip().lstrip("@")

    return types.SimpleNamespace(
        action=action,
        runtime_vars=variables,
        res=res,
        dest=dest,
        to_int=lambda value: int(value or 0),
        notify=lambda: None,
    )


class RegExSpecTest(unittest.TestCase):
    def test_catalog_name(self):
        self.assertIn("RegEx", ACTION_SCHEMA)
        self.assertNotIn("RegEx_Match_Extract", ACTION_SCHEMA)

    def test_operations_and_flags(self):
        spec = get_spec("RegEx")
        options = spec.param("operation").options
        for operation in (
                "Match first", "Match all", "Extract group",
                "Extract all groups", "Replace", "Split", "Test", "Count",
                "Escape"):
            self.assertIn(operation, options)
        for flag in ("ignore_case", "multiline", "dotall", "verbose"):
            self.assertIs(spec.param(flag).type.value, "boolean")

    def test_operation_specific_fields_are_visible(self):
        spec = get_spec("RegEx")

        def visible(key, operation):
            return any(
                control == "operation" and operation in allowed
                for control, allowed in spec.param(key).visible_when)

        for operation in ("Extract group", "Extract all groups"):
            self.assertTrue(visible("group", operation))
        self.assertFalse(visible("group", "Match first"))
        self.assertTrue(visible("replacement", "Replace"))
        self.assertFalse(visible("replacement", "Split"))
        self.assertTrue(visible("count", "Replace"))
        self.assertTrue(visible("count", "Split"))
        self.assertFalse(visible("count", "Match first"))


class RegExRunTest(unittest.TestCase):
    def _run(self, action, variables=None):
        from webstudio.actions.scripting.regex_match_extract import run

        variables = variables or {}
        action = {"save_to": "result", **action}
        run(_ctx(action, variables))
        return variables["result"]

    def test_match_first(self):
        self.assertEqual(
            self._run({"operation": "Match first", "pattern": r"\d+",
                       "text": "a1 b2"}),
            "1")

    def test_match_all(self):
        self.assertEqual(
            self._run({"operation": "Match all", "pattern": r"\d+",
                       "text": "a1 b2"}),
            ["1", "2"])

    def test_extract_group(self):
        self.assertEqual(
            self._run({"operation": "Extract group",
                       "pattern": r"a(\d+)", "text": "a1 b2",
                       "group": "1"}),
            "1")

    def test_extract_all_groups(self):
        self.assertEqual(
            self._run({"operation": "Extract all groups",
                       "pattern": r"[ab](\d+)", "text": "a1 b2",
                       "group": "1"}),
            ["1", "2"])

    def test_replace_and_count(self):
        self.assertEqual(
            self._run({"operation": "Replace", "pattern": r"\d+",
                       "text": "a1 b2", "replacement": "X"}),
            "aX bX")
        self.assertEqual(
            self._run({"operation": "Replace", "pattern": r"\d+",
                       "text": "a1 b2", "replacement": "X", "count": "1"}),
            "aX b2")

    def test_split(self):
        self.assertEqual(
            self._run({"operation": "Split", "pattern": r"\s+",
                       "text": "a1 b2"}),
            ["a1", "b2"])

    def test_test_and_count(self):
        self.assertIs(
            self._run({"operation": "Test", "pattern": r"\d+",
                       "text": "a1"}),
            True)
        self.assertIs(
            self._run({"operation": "Test", "pattern": r"\d+",
                       "text": "ab"}),
            False)
        self.assertEqual(
            self._run({"operation": "Count", "pattern": r"\d+",
                       "text": "a1 b2"}),
            2)

    def test_escape(self):
        self.assertEqual(
            self._run({"operation": "Escape", "text": "a.b"}),
            re.escape("a.b"))

    def test_ignore_case_flag(self):
        self.assertEqual(
            self._run({"operation": "Match first", "pattern": "hello",
                       "text": "HELLO", "ignore_case": True}),
            "HELLO")


if __name__ == "__main__":
    unittest.main()
