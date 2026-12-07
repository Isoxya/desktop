# -*- coding: utf-8 -*-
"""Action modules own their specs, defaults, validation and create hooks."""

import unittest

from isoxya.actions.registry import (
    ACTION_SCHEMA, get_definition, new_action, validate_action,
)
from isoxya.command_engine.builders import action_with_settings
from isoxya.command_engine.checks.actions import check_action_settings


class FakeWindow:
    ai_config = {"provider": "google", "model": "gemini"}
    webdriver_config = {"default_selector": "CSS Selector"}


class NewActionTest(unittest.TestCase):
    def test_leaf_defaults_are_filled_from_the_spec(self):
        action = new_action("Wait")
        self.assertEqual(action["name"], "Wait")
        self.assertEqual(action["seconds"], "1")
        self.assertIsNone(action["children"])

    def test_block_defaults_get_a_children_list(self):
        action = new_action("If_Condition")
        self.assertEqual(action["children"], [])

    def test_project_selector_is_used_when_creating_an_element_action(self):
        action = new_action("Press_Element", FakeWindow())
        self.assertEqual(action["locator_strategy"], "CSS Selector")

    def test_prompt_ai_starts_from_the_application_ai_settings(self):
        action = new_action("Prompt_AI", FakeWindow())
        self.assertEqual(action["provider"], "google")
        self.assertEqual(action["model"], "gemini")
        self.assertEqual(action["save_to"], "ai_response")
        self.assertEqual(action["files"], [])

    def test_extract_fields_gets_a_source_and_field_list(self):
        action = new_action("Extract_Fields_with_AI", FakeWindow())
        self.assertEqual(action["source"], "page")
        self.assertEqual(action["save_to"], "ai_fields")
        self.assertEqual(action["fields"], [])

    def test_command_locator_aliases_use_the_schema_keys(self):
        check_action_settings(
            "Press_Element", {"by": "css", "selector": "#submit"})
        action = action_with_settings(
            FakeWindow(), {"name": "Press_Element"},
            {"by": "css", "selector": "#submit"})
        self.assertEqual(action["locator_strategy"], "CSS Selector")
        self.assertEqual(action["locator_value"], "#submit")
        self.assertNotIn("by", action)
        self.assertNotIn("selector", action)


class ActionTreeTest(unittest.TestCase):
    def setUp(self):
        self.child = {"id": "a2", "name": "Wait", "children": None}
        self.block = {"id": "a1", "name": "If_Condition",
                      "children": [self.child], "collapsed": False}
        self.other = {"id": "a3", "name": "Wait", "children": None}
        self.actions = [self.block, self.other]

    def test_paths_and_walks_follow_children(self):
        from isoxya.actions.tree import action_path, walk_actions
        path, action = action_path(self.actions, "a2")
        self.assertEqual(path, [1, 1])
        self.assertIs(action, self.child)
        self.assertEqual(
            [(item["id"], parent["id"] if parent else None, depth)
             for item, parent, depth in walk_actions(self.actions)],
            [("a1", None, 0), ("a2", "a1", 1), ("a3", None, 0)])

    def test_placement_separates_settings_from_parent_under_and_above(self):
        from isoxya.actions.tree import (
            action_placement_target, split_action_placement,
        )
        settings, placement = split_action_placement(
            {"url": "x", "parent": "a1"})
        self.assertEqual(settings, {"url": "x"})
        self.assertEqual(placement, {"parent": "a1"})

        kind, holder = action_placement_target(self.actions, placement)
        self.assertEqual(kind, "parent")
        self.assertIs(holder, self.block)

        kind, destination, index = action_placement_target(
            self.actions, {"above": "a3"})
        self.assertEqual((kind, destination, index), ("sibling", self.actions, 1))

    def test_holds_finds_only_children(self):
        from isoxya.actions.tree import holds
        self.assertTrue(holds(self.block, self.child))
        self.assertFalse(holds(self.block, self.other))


class ValidationTest(unittest.TestCase):
    def test_extract_fields_needs_content_for_a_variable_source(self):
        action = new_action("Extract_Fields_with_AI")
        action["source"] = "variable"
        self.assertTrue(validate_action(action, only={"content"}))
        action["content"] = "page_text"
        self.assertEqual(validate_action(action, only={"content"}), [])

    def test_extract_fields_normalization_clears_hidden_content(self):
        action = new_action("Extract_Fields_with_AI")
        action["source"] = "page"
        action["content"] = "unused"
        from isoxya.actions.registry import normalize_action
        self.assertEqual(normalize_action(action)["content"], "")

    def test_math_checks_the_target_type(self):
        action = new_action("Math_Operation")
        action["assignment"] = "name = @name + 1"
        problems = validate_action(
            action, only={"assignment"}, variables={"name": "text"})
        self.assertEqual(problems, [])

        action["assignment"] = "items = @items + 1"
        problems = validate_action(
            action, only={"assignment"}, variables={"items": []})
        self.assertTrue(any("text, whole number" in problem
                            for problem in problems))

    def test_one_spec_per_catalog_action(self):
        self.assertEqual(len(ACTION_SCHEMA), 100)
        self.assertIsNotNone(get_definition("Save_as_JSON"))
        self.assertIsNotNone(get_definition("Open_New_Tab"))
        self.assertIsNone(get_definition("Not_An_Action"))


if __name__ == "__main__":
    unittest.main()
