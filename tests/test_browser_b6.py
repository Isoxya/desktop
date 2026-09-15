# -*- coding: utf-8 -*-
"""B6 headless CLI tests that do not require GTK/WebKit.

These tests exercise the CLI argument parsing and variable handling without
importing the GTK-dependent headless window.
"""

import unittest

from webstudio.cli import _parse_assignments


class ParseVariablesTest(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(_parse_assignments(None), {})
        self.assertEqual(_parse_assignments([]), {})

    def test_single(self):
        self.assertEqual(_parse_assignments(["name=value"]), {"name": "value"})

    def test_multiple(self):
        self.assertEqual(
            _parse_assignments(["a=1", "b=2", "c=hello world"]),
            {"a": "1", "b": "2", "c": "hello world"})

    def test_value_with_equals(self):
        self.assertEqual(
            _parse_assignments(["url=https://example.com?a=1&b=2"]),
            {"url": "https://example.com?a=1&b=2"})

    def test_missing_equals(self):
        with self.assertRaises(ValueError):
            _parse_assignments(["novALUE"])


if __name__ == "__main__":
    unittest.main()
