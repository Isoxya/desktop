# -*- coding: utf-8 -*-
"""The fast project-data copy must behave like a deep copy."""

import copy
import unittest

from webstudio.app.clone import clone_data


class _Custom:
    def __init__(self, value):
        self.value = value


class _Dict(dict):
    pass


class CloneDataTest(unittest.TestCase):
    def test_a_nested_copy_shares_nothing_with_the_original(self):
        original = [{"id": "a", "settings": {"x": [1, 2, {"y": 3}]},
                     "children": [{"id": "b", "children": None}]}]
        copied = clone_data(original)
        self.assertEqual(copied, original)
        copied[0]["settings"]["x"][2]["y"] = 9
        copied[0]["children"][0]["id"] = "changed"
        self.assertEqual(original[0]["settings"]["x"][2]["y"], 3)
        self.assertEqual(original[0]["children"][0]["id"], "b")

    def test_other_types_are_copied_like_deepcopy_does(self):
        custom = _Custom([1, 2])
        subclass = _Dict(a=[1])
        original = {"custom": custom, "sub": subclass, "tuple": (1, [2]),
                    "set": {1, 2}}
        copied = clone_data(original)
        self.assertIsNot(copied["custom"], custom)
        self.assertEqual(copied["custom"].value, [1, 2])
        self.assertIsNot(copied["custom"].value, custom.value)
        self.assertIsInstance(copied["sub"], _Dict)
        self.assertIsNot(copied["sub"]["a"], subclass["a"])
        self.assertEqual(copied["tuple"], (1, [2]))
        self.assertEqual(copied["set"], {1, 2})

    def test_it_matches_deepcopy_on_plain_data(self):
        data = {"a": [1, 2.5, "x", None, True], "b": {"c": {"d": []}}}
        self.assertEqual(clone_data(data), copy.deepcopy(data))


if __name__ == "__main__":
    unittest.main()
