# -*- coding: utf-8 -*-
"""B6 headless CLI tests that do not require GTK/WebKit.

These tests exercise the CLI argument parsing and variable handling without
importing the GTK-dependent headless window.
"""

import unittest

from webstudio.cli import _parse_variables


class ParseVariablesTest(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(_parse_variables(None), {})
        self.assertEqual(_parse_variables([]), {})

    def test_single(self):
        self.assertEqual(_parse_variables(["name=value"]), {"name": "value"})

    def test_multiple(self):
        self.assertEqual(
            _parse_variables(["a=1", "b=2", "c=hello world"]),
            {"a": "1", "b": "2", "c": "hello world"})

    def test_value_with_equals(self):
        self.assertEqual(
            _parse_variables(["url=https://example.com?a=1&b=2"]),
            {"url": "https://example.com?a=1&b=2"})

    def test_missing_equals(self):
        with self.assertRaises(SystemExit):
            _parse_variables(["novALUE"])


if __name__ == "__main__":
    unittest.main()
