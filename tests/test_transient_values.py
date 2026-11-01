# -*- coding: utf-8 -*-
"""Transient values are library entries until the user promotes them."""

import copy
import unittest

from webstudio.actions.tree import ensure_action_ids
from webstudio.command_engine.engine import carry_out
from webstudio.command_engine.language import CommandError
from webstudio.variables import library
from webstudio.variables import registry as variable_registry


class Target:
    def __init__(self, actions, variables=None):
        self.actions = actions
        self.variables = dict(variables or {})
        self.variable_meta = library.reconcile(
            actions, [], self.variables)
        self.undo_stack = []
        self.redo_stack = []
        self.history = []
        self.is_running = False
        self.locked = False
        self.prompts = []
        self.answer = True
        ensure_action_ids(self.actions)

    def edits_locked(self):
        return self.locked

    def push_undo_state(self):
        self.undo_stack.append(copy.deepcopy({
            "actions": self.actions, "variables": self.variables}))

    def command_changed(self, variables=False):
        ensure_action_ids(self.actions)
        self.variable_meta = library.reconcile(
            self.actions, self.variable_meta, self.variables)

    def confirm_transient_reuse(self, names):
        self.prompts.append(list(names))
        return self.answer

    def record_command_history(self, command, text, message, undo_before):
        self.history.append((command["id"], text, message, undo_before))


class TransientLibraryTest(unittest.TestCase):
    def test_a_typed_reference_is_registered_as_transient(self):
        target = Target([{"id": "a1", "name": "Assert_Value",
                          "expression": "@typed > 0"}])
        entry = variable_registry.find(target.variable_meta, "typed")
        self.assertIsNotNone(entry)
        self.assertTrue(entry.transient)
        self.assertFalse(entry.has_initial)
        self.assertNotIn("typed", target.variables)

    def test_xpath_at_id_is_not_a_transient_variable(self):
        target = Target([{
            "id": "a1", "name": "Press_Element",
            "locator_strategy": "XPath",
            "locator_value": "//button[@id='buy']",
        }])
        self.assertIsNone(variable_registry.find(target.variable_meta, "id"))
        self.assertEqual(list(target.variable_meta), [])

    def test_a_whole_value_locator_reference_is_transient(self):
        target = Target([{
            "id": "a1", "name": "Press_Element",
            "locator_strategy": "XPath",
            "locator_value": "@selector",
        }])
        entry = variable_registry.find(target.variable_meta, "selector")
        self.assertIsNotNone(entry)
        self.assertTrue(entry.transient)

    def test_screenshot_target_is_a_literal_locator(self):
        target = Target([{
            "id": "a1", "name": "Take_Screenshot",
            "target": "//div[@id='chart']",
            "target_by": "XPath",
        }])
        self.assertIsNone(variable_registry.find(target.variable_meta, "id"))
        self.assertEqual(list(target.variable_meta), [])

    def test_a_generated_name_is_an_ordinary_transient(self):
        target = Target([
            {"id": "a1", "name": "Get_Page_Title", "save_to": "__value_1"},
            {"id": "a2", "name": "String_Operation", "operation": "Length",
             "text": "@__value_1", "save_to": ""},
        ])
        entry = variable_registry.find(target.variable_meta, "__value_1")
        self.assertTrue(entry.transient)
        self.assertTrue(entry.generated)

    def test_a_direct_wire_asks_before_reusing_a_transient(self):
        from webstudio.graph import commands
        from webstudio.graph.model import IN, OUT, Port

        actions = [
            {"id": "a1", "name": "Get_Page_Title",
             "save_to": "__value_1"},
            {"id": "a2", "name": "String_Operation", "operation": "Length",
             "text": "@__value_1", "save_to": ""},
            {"id": "a3", "name": "Prompt_AI", "prompt": "",
             "save_to": "ai_response"},
        ]
        target = Target(actions)
        target.answer = True
        out = Port(OUT, "__value_1", (), params=["save_to"], owner="a1")
        inp = Port(IN, "~a3:prompt", (), params=["prompt"], owner="a3")
        name = commands.connect_action_output(target, "a1", out, "a3", inp)
        self.assertEqual(name, "__value_1")
        self.assertEqual(target.prompts, [["__value_1"]])
        entry = variable_registry.find(target.variable_meta, "__value_1")
        self.assertFalse(entry.transient)
        self.assertIn("__value_1", target.variables)
        self.assertEqual(actions[1]["text"], "@__value_1")
        self.assertEqual(actions[2]["prompt"], "@__value_1")

    def test_declining_the_prompt_keeps_the_direct_wire_off(self):
        from webstudio.graph import commands
        from webstudio.graph.model import IN, OUT, Port

        actions = [
            {"id": "a1", "name": "Get_Page_Title",
             "save_to": "__value_1"},
            {"id": "a2", "name": "String_Operation", "operation": "Length",
             "text": "@__value_1", "save_to": ""},
            {"id": "a3", "name": "Prompt_AI", "prompt": "",
             "save_to": "ai_response"},
        ]
        target = Target(actions)
        target.answer = False
        out = Port(OUT, "__value_1", (), params=["save_to"], owner="a1")
        inp = Port(IN, "~a3:prompt", (), params=["prompt"], owner="a3")
        with self.assertRaises(CommandError):
            commands.connect_action_output(target, "a1", out, "a3", inp)
        entry = variable_registry.find(target.variable_meta, "__value_1")
        self.assertTrue(entry.transient)
        self.assertEqual(actions[2]["prompt"], "")
        self.assertEqual(actions[1]["text"], "@__value_1")

    def test_a_loop_item_is_declared_by_its_loop_not_promoted(self):
        target = Target([{
            "id": "a1", "name": "For_Each", "source": "@items",
            "item_var": "item",
            "children": [
                {"id": "a2", "name": "Assert_Value",
                 "expression": "@item > 0"},
                {"id": "a3", "name": "Assert_Value",
                 "expression": "@item < 10"},
            ],
        }])
        entry = variable_registry.find(target.variable_meta, "item")
        self.assertIsNotNone(entry)
        self.assertFalse(entry.transient)
        self.assertEqual(entry.scope, "workflow")
        self.assertFalse(entry.has_initial)
        target.answer = True
        carry_out(target, "actions\\add\\Comment\\note=@item")
        self.assertEqual(target.prompts, [])
        target.actions = []
        target.variable_meta = library.reconcile(
            target.actions, target.variable_meta, target.variables)
        self.assertIsNone(
            variable_registry.find(target.variable_meta, "item"))

    def test_promote_command_renames_every_reader_and_declares_the_value(self):
        target = Target([
            {"id": "a1", "name": "Assert_Value", "expression": "@typed > 0"},
            {"id": "a2", "name": "Evaluate_Expression",
             "expression": "@typed + 1", "save_to": ""},
        ])
        target.answer = True
        carry_out(target, "variables\\promote\\typed\\rename=total")
        entry = variable_registry.find(target.variable_meta, "total")
        self.assertIsNotNone(entry)
        self.assertFalse(entry.transient)
        self.assertTrue(entry.has_initial)
        self.assertEqual(target.variables["total"], "")
        self.assertEqual(target.actions[0]["expression"], "@total > 0")
        self.assertEqual(target.actions[1]["expression"], "@total + 1")
        self.assertEqual(target.history[-1][0], "variables/promote")
        self.assertEqual(len(target.undo_stack), 1)

    def test_an_unsafe_rename_is_refused_before_anything_changes(self):
        target = Target([{"id": "a1", "name": "Assert_Value",
                          "expression": "@typed > 0"}])
        target.actions.append({
            "id": "a2", "name": "Run_Python_Code",
            "code": "print('@typed')",
        })
        with self.assertRaises(CommandError):
            carry_out(target, "variables\\promote\\typed\\rename=total")
        self.assertEqual(target.actions[0]["expression"], "@typed > 0")
        self.assertNotIn("total", target.variables)
        self.assertEqual(target.history, [])
        self.assertEqual(target.undo_stack, [])

    def test_a_second_reader_asks_before_the_action_is_added(self):
        target = Target([{"id": "a1", "name": "Assert_Value",
                          "expression": "@typed > 0"}])
        target.answer = True
        carry_out(
            target,
            "actions\\add\\Evaluate_Expression\\expression=@typed + 1"
            "\\save_to=")
        self.assertTrue(target.prompts)
        self.assertIn("typed", target.prompts[0])
        entry = variable_registry.find(target.variable_meta, "typed")
        self.assertFalse(entry.transient)
        self.assertIn("typed", target.variables)
        self.assertEqual(len(target.actions), 2)

    def test_an_unrelated_edit_does_not_prompt_for_an_old_reuse(self):
        target = Target([
            {"id": "a1", "name": "Assert_Value", "expression": "@typed > 0"},
            {"id": "a2", "name": "Evaluate_Expression",
             "expression": "@typed + 1", "save_to": ""},
        ])
        target.answer = True
        carry_out(target, "actions\\add\\Comment\\note=Unrelated")
        self.assertEqual(target.prompts, [])

    def test_touching_an_old_reuse_prompts_again(self):
        target = Target([
            {"id": "a1", "name": "Assert_Value", "expression": "@typed > 0"},
            {"id": "a2", "name": "Evaluate_Expression",
             "expression": "@typed + 1", "save_to": ""},
        ])
        target.answer = True
        carry_out(target, "actions\\add\\Comment\\note=@typed")
        self.assertTrue(target.prompts)
        entry = variable_registry.find(target.variable_meta, "typed")
        self.assertFalse(entry.transient)

    def test_refusing_the_prompt_cancels_the_action_edit(self):
        target = Target([{"id": "a1", "name": "Assert_Value",
                          "expression": "@typed > 0"}])
        target.answer = False
        with self.assertRaises(CommandError):
            carry_out(
                target,
                "actions\\add\\Evaluate_Expression\\expression=@typed + 1"
                "\\save_to=")
        self.assertEqual(len(target.actions), 1)
        self.assertNotIn("typed", target.variables)
        entry = variable_registry.find(target.variable_meta, "typed")
        self.assertTrue(entry.transient)

    def test_a_stale_declared_generated_value_heals_to_transient(self):
        actions = [
            {"id": "a1", "name": "Parse_JSON", "source": "",
             "path": "", "save_to": "__value_3"},
            {"id": "a2", "name": "File_Info",
             "variable": "@__value_3", "save_to": ""},
        ]
        registry = library.reconcile(actions, [
            variable_registry.Variable(
                "__value_3", kind=variable_registry.DECLARED,
                has_initial=False),
        ], {})
        entry = variable_registry.find(registry, "__value_3")
        self.assertTrue(entry.transient)
        self.assertTrue(entry.generated)

    def test_a_generated_name_with_a_project_value_stays_declared(self):
        actions = [
            {"id": "a1", "name": "Parse_JSON", "source": "",
             "path": "", "save_to": "__value_3"},
            {"id": "a2", "name": "File_Info",
             "variable": "@__value_3", "save_to": ""},
        ]
        registry = library.reconcile(actions, [
            variable_registry.Variable(
                "__value_3", kind=variable_registry.DECLARED,
                has_initial=True),
        ], {"__value_3": ""})
        entry = variable_registry.find(registry, "__value_3")
        self.assertFalse(entry.transient)
        self.assertTrue(entry.has_initial)

    def test_a_transient_wire_shows_even_when_the_reader_runs_first(self):
        from webstudio.graph.scene import build_scene

        actions = [
            {"id": "a4", "name": "File_Info",
             "variable": "@__value_3", "save_to": ""},
            {"id": "a5", "name": "Parse_JSON", "source": "",
             "path": "", "save_to": "__value_3"},
        ]
        scene = build_scene(actions, {}, registry=[], variable_cards=True)
        self.assertEqual(
            [(token.root, token.src, token.dst)
             for token in scene.level.tokens],
            [("__value_3", "a5", "a4")])
        self.assertEqual(
            [(edge.root, edge.src, edge.dst)
             for edge in scene.level.data_edges],
            [("__value_3", "a5", "a4")])
        self.assertEqual(scene.graph.unresolved, 0)

    def test_deleting_a_variable_drops_its_registry_entry(self):
        target = Target([], {"note": "hello"})
        carry_out(target, "variables\\delete\\note")
        self.assertNotIn("note", target.variables)
        self.assertIsNone(
            variable_registry.find(target.variable_meta, "note"))

    def test_deleting_a_used_variable_leaves_a_transient_not_a_stale_card(self):
        target = Target([
            {"id": "a1", "name": "Assert_Value", "expression": "@note"},
        ], {"note": "hello"})
        carry_out(target, "variables\\delete\\note")
        self.assertNotIn("note", target.variables)
        entry = variable_registry.find(target.variable_meta, "note")
        self.assertIsNotNone(entry)
        self.assertTrue(entry.transient)
        self.assertFalse(entry.has_initial)

    def test_an_unused_generated_declaration_is_forgotten(self):
        registry = library.reconcile([], [
            variable_registry.Variable(
                "__value_1", kind=variable_registry.DECLARED,
                has_initial=False),
        ], {})
        self.assertEqual(registry, [])


if __name__ == "__main__":
    unittest.main()
