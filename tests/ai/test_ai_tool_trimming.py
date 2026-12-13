# -*- coding: utf-8 -*-
"""Large AI tool results stay valid JSON and inside the context budget."""

import json
import unittest

from isoxya.ai.agent.tools.common import (
    _json_result, _trim_overview_result, _trim_tree_result,
)


def _count_nodes(node):
    if not isinstance(node, dict):
        return 0
    children = node.get("children")
    return 1 + sum(
        _count_nodes(child) for child in (children or []))


def _tree(depth, breadth=2):
    node = {"tag": "div", "text": "node " * 4}
    if depth > 0:
        children = [_tree(depth - 1, breadth) for _ in range(breadth)]
        if children:
            node["children"] = children
    return node


class OverviewTrimTest(unittest.TestCase):
    def _result(self, action_count=30, variable_count=30):
        return {
            "actions": [
                {"id": f"action-{index}", "name": "a" * 40}
                for index in range(action_count)
            ],
            "variables": [
                {"path": f"variable-{index}", "value": "v" * 40}
                for index in range(variable_count)
            ],
        }

    def test_small_result_is_returned_unchanged(self):
        result = self._result(1, 1)
        self.assertIs(_trim_overview_result(result, 4000), result)

    def test_large_result_keeps_actions_first(self):
        result = self._result()
        trimmed = _trim_overview_result(result, 400)
        self.assertTrue(trimmed["truncated"])
        self.assertLessEqual(len(json.dumps(trimmed)), 400)
        self.assertEqual(trimmed["total_actions"], 30)
        self.assertEqual(trimmed["total_variables"], 30)
        self.assertEqual(
            trimmed["returned_actions"], len(trimmed["actions"]))
        self.assertEqual(
            trimmed["returned_variables"], len(trimmed["variables"]))
        self.assertLess(trimmed["returned_actions"], 30)
        self.assertEqual(trimmed["returned_variables"], 0)
        self.assertIn("inspect", trimmed["hint"])

    def test_variables_appear_only_after_every_action_fits(self):
        result = self._result(action_count=3, variable_count=30)
        trimmed = _trim_overview_result(result, 1000)
        self.assertTrue(trimmed["truncated"])
        self.assertLessEqual(len(json.dumps(trimmed)), 1000)
        self.assertEqual(trimmed["returned_actions"], 3)
        self.assertGreater(trimmed["returned_variables"], 0)
        self.assertLess(trimmed["returned_variables"], 30)

    def test_truncated_result_is_valid_json(self):
        trimmed = _trim_overview_result(self._result(), 300)
        self.assertEqual(json.loads(json.dumps(trimmed))["truncated"], True)


class JsonResultFormatTest(unittest.TestCase):
    def test_small_result_is_indented(self):
        text = _json_result({"action": {"name": "Open_URL"}})
        self.assertIn("\n  \"action\": {", text)
        self.assertEqual(json.loads(text)["action"]["name"], "Open_URL")

    def test_oversized_result_is_truncated(self):
        value = {"items": ["x" * 50 for _ in range(100)]}
        text = _json_result(value, limit=200)
        parsed = json.loads(text)
        self.assertTrue(parsed["truncated"])
        self.assertLessEqual(len(text), 400)


class TreeTrimTest(unittest.TestCase):
    def test_small_tree_is_returned_unchanged(self):
        result = {"nodes": _tree(1), "url": "https://example.com"}
        self.assertIs(_trim_tree_result(result, 4000), result)

    def test_large_tree_drops_whole_nodes(self):
        result = {"nodes": _tree(4), "url": "https://example.com"}
        total = _count_nodes(result["nodes"])
        trimmed = _trim_tree_result(result, 500)
        self.assertTrue(trimmed["truncated"])
        self.assertLessEqual(len(json.dumps(trimmed)), 500)
        returned = _count_nodes(trimmed["nodes"])
        self.assertEqual(trimmed["returned_nodes"], returned)
        self.assertEqual(
            returned + trimmed["truncated_nodes"], total)
        self.assertLess(returned, total)
        self.assertGreaterEqual(returned, 1)

    def test_truncated_tree_keeps_valid_parent_links(self):
        result = {"nodes": _tree(4), "url": "https://example.com"}
        trimmed = _trim_tree_result(result, 500)

        def check(node):
            self.assertIsInstance(node, dict)
            for child in node.get("children") or []:
                check(child)

        check(trimmed["nodes"])
        self.assertEqual(json.loads(json.dumps(trimmed))["truncated"], True)


if __name__ == "__main__":
    unittest.main()
