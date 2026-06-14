# -*- coding: utf-8 -*-
"""UX-14: multi-operation action dialogs show only relevant fields."""

import types
import unittest

from webstudio.actions.registry import get_spec, new_action
from webstudio.command_engine.builders import action_with_settings


def visible_for(spec, key, operation):
    param = spec.param(key)
    return any(
        control == "operation" and operation in allowed
        for control, allowed in param.visible_when
    )


class MultiOperationVisibilityTest(unittest.TestCase):
    def test_string_operation_fields(self):
        spec = get_spec("String_Operation")
        self.assertTrue(visible_for(spec, "search", "Replace"))
        self.assertTrue(visible_for(spec, "search", "Split"))
        self.assertFalse(visible_for(spec, "search", "Trim"))
        self.assertTrue(visible_for(spec, "replace", "Replace"))
        self.assertFalse(visible_for(spec, "replace", "Split"))
        self.assertTrue(visible_for(spec, "separator", "Join"))
        self.assertTrue(visible_for(spec, "separator", "Split"))
        self.assertFalse(visible_for(spec, "separator", "Trim"))
        self.assertTrue(visible_for(spec, "start", "Substring"))
        self.assertTrue(visible_for(spec, "length", "Substring"))
        self.assertFalse(visible_for(spec, "start", "Trim"))
        self.assertTrue(visible_for(spec, "width", "Pad Left"))
        self.assertTrue(visible_for(spec, "width", "Pad Right"))
        self.assertTrue(visible_for(spec, "padding", "Pad Right"))
        self.assertFalse(visible_for(spec, "width", "Trim"))

    def test_list_operation_fields(self):
        spec = get_spec("List_Operation")
        for operation in ("Append", "Insert", "Remove Value", "Contains",
                          "Index Of"):
            self.assertTrue(visible_for(spec, "value", operation))
        self.assertFalse(visible_for(spec, "value", "Length"))
        self.assertTrue(visible_for(spec, "index", "Insert"))
        self.assertTrue(visible_for(spec, "index", "Remove At"))
        self.assertFalse(visible_for(spec, "index", "Append"))
        self.assertTrue(visible_for(spec, "start", "Slice"))
        self.assertTrue(visible_for(spec, "end", "Slice"))
        self.assertFalse(visible_for(spec, "start", "Sort"))
        self.assertTrue(visible_for(spec, "descending", "Sort"))
        self.assertFalse(visible_for(spec, "descending", "Length"))

    def test_dictionary_operation_fields(self):
        spec = get_spec("Dictionary_Operation")
        self.assertTrue(visible_for(spec, "key", "Get"))
        self.assertTrue(visible_for(spec, "key", "Has Key"))
        self.assertFalse(visible_for(spec, "key", "Keys"))
        self.assertTrue(visible_for(spec, "other", "Merge"))
        self.assertFalse(visible_for(spec, "other", "Get"))

    def test_date_time_fields(self):
        spec = get_spec("Date_Time")
        self.assertFalse(visible_for(spec, "value", "Now"))
        self.assertTrue(visible_for(spec, "value", "Format"))
        self.assertTrue(visible_for(spec, "input_format", "Parse"))
        self.assertFalse(visible_for(spec, "input_format", "Now"))
        self.assertTrue(visible_for(spec, "output_format", "Now"))
        self.assertTrue(visible_for(spec, "output_format", "Add"))
        self.assertFalse(visible_for(spec, "output_format", "Difference"))
        self.assertTrue(visible_for(spec, "amount", "Add"))
        self.assertTrue(visible_for(spec, "amount", "Subtract"))
        self.assertFalse(visible_for(spec, "amount", "Format"))
        self.assertTrue(visible_for(spec, "unit", "Add"))
        self.assertFalse(visible_for(spec, "unit", "Format"))

    def test_hidden_values_survive_edit(self):
        action = new_action("String_Operation")
        action.update(operation="Replace", text="a-b", search="-",
                      replace="+")
        edited = action_with_settings(
            types.SimpleNamespace(webdriver_config={}),
            action, {"operation": "Uppercase"})
        self.assertEqual(edited["operation"], "Uppercase")
        self.assertEqual(edited["search"], "-")
        self.assertEqual(edited["replace"], "+")


if __name__ == "__main__":
    unittest.main()
