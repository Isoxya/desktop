# -*- coding: utf-8 -*-
"""Graph gestures are ordinary commands over one setting at a time."""

import unittest

from webstudio.actions.registry import get_spec
from webstudio.graph import binding, commands
from webstudio.graph.model import IN, OUT, Port
from webstudio.graph.scene import build_scene
from webstudio.variables import registry as reg


class Target:
    def __init__(self, actions):
        self.actions = actions
        self.variables = {}
        self.variable_meta = []
        self.view_state = None
        self.is_running = False
        self.undo_stack = []
        self.undos = 0
        self.saves = 0
        self.hist = []

    def record_command_history(self, *args):
        self.hist.append(args[1])

    def push_undo_state(self):
        self.undos += 1

    def command_changed(self, variables=False):
        self.saves += 1

    def edits_locked(self):
        return False

    def begin_command_batch(self):
        pass

    def end_command_batch(self):
        pass


class CommandTest(unittest.TestCase):
    def test_binding_is_an_actions_edit_command(self):
        actions = [{"id": "a1", "name": "Get_Page_Title",
                    "save_to": "page_title"}]
        target = Target(actions)
        port = Port(IN, "text", (), params=["text"], owner="a1")
        # Reuse the action's own schema so the command can be built.
        actions[0] = {"id": "a1", "name": "String_Operation",
                      "operation": "Length", "text": "", "save_to": ""}
        commands.bind_input(target, "a1", port, "page_title")
        self.assertEqual(actions[0]["text"], "@page_title")
        self.assertEqual(target.undos, 1)

    def test_dropping_an_output_on_its_variable_again_breaks_the_wire(self):
        actions = [{"id": "a1", "name": "API_Call", "url": "x",
                    "save_headers_to": "@d"}]
        target = Target(actions)
        port = Port(OUT, "d", (), params=["save_headers_to"], owner="a1")
        commands.set_output_to_variable(target, "a1", port, "d")
        self.assertEqual(actions[0]["save_headers_to"], "")
        self.assertIn("actions\\edit\\a1\\save_headers_to=", target.hist[-1])

    def test_unbind_touches_only_one_setting(self):
        actions = [{"id": "a1", "name": "String_Operation",
                    "operation": "Trim", "text": "@d", "search": "@d",
                    "replace": "@d", "save_to": ""}]
        target = Target(actions)
        port = Port(IN, "d", (), params=["text"], owner="a1")
        commands.unbind(target, "a1", port, "d")
        self.assertEqual(actions[0]["text"], "")
        self.assertEqual(actions[0]["search"], "@d")
        self.assertEqual(actions[0]["replace"], "@d")

    def test_connect_reuses_a_named_output_and_creates_one_undo_step(self):
        actions = [
            {"id": "a1", "name": "Get_Page_Title", "save_to": "title"},
            {"id": "a2", "name": "String_Operation", "operation": "Length",
             "text": "", "save_to": ""},
        ]
        target = Target(actions)
        out = Port(OUT, "title", (), params=["save_to"], owner="a1")
        inp = Port(IN, "text", (), params=["text"], owner="a2")
        name = commands.connect_action_output(target, "a1", out, "a2", inp)
        self.assertEqual(name, "title")
        self.assertEqual(actions[1]["text"], "@title")
        self.assertEqual(target.undos, 1)

    def test_a_declared_output_can_feed_a_second_reader(self):
        actions = [
            {"id": "a1", "name": "Get_Page_Title", "save_to": "title"},
            {"id": "a2", "name": "String_Operation", "operation": "Length",
             "text": "@title", "save_to": ""},
            {"id": "a3", "name": "String_Operation", "operation": "Trim",
             "text": "", "save_to": ""},
        ]
        target = Target(actions)
        target.variable_meta = reg.from_values({"title": ""})
        out = Port(OUT, "title", (), params=["save_to"], owner="a1")
        inp = Port(IN, "~a3:text", (), params=["text"], owner="a3")
        name = commands.connect_action_output(target, "a1", out, "a3", inp)
        self.assertEqual(name, "title")
        self.assertEqual(actions[1]["text"], "@title")
        self.assertEqual(actions[2]["text"], "@title")

    def test_generated_registry_follows_the_actions(self):
        actions = [
            {"id": "a1", "name": "Get_Page_Title", "save_to": "__value_1"},
            {"id": "a2", "name": "String_Operation", "operation": "Length",
             "text": "@__value_1", "save_to": ""},
        ]
        scene = build_scene(actions, {}, registry=[])
        self.assertEqual([v.root for v in scene.level.tokens], ["__value_1"])
        # A write with no reader has no wire, but the generated value is still
        # referenced by the project and belongs in the library as transient.
        actions[1]["text"] = ""
        scene = build_scene(actions, {}, registry=[])
        self.assertEqual(scene.level.tokens, [])
        self.assertEqual([item.name for item in scene.graph.registry],
                         ["__value_1"])
        self.assertTrue(scene.graph.registry[0].transient)

    def test_types_decide_what_can_connect(self):
        dest = {"id": "a1", "name": "Get_Page_Title", "save_to": ""}
        spec = get_spec("Get_Page_Title")
        param = spec.param("save_to")
        self.assertEqual(param.accepts, (str,))
        self.assertTrue(binding.can_connect("text", dest, "save_to"))
        self.assertFalse(binding.can_connect("dict", dest, "save_to"))
        self.assertTrue(binding.can_connect("any", dest, "save_to"))

    def test_literal_input_is_replaced_with_the_source_reference(self):
        action = {"id": "a1", "name": "Set_Variable",
                  "assignment": "copy = old"}
        self.assertEqual(
            binding.insert_reference(action, "assignment", "source"),
            "copy = @source")
        action = {"id": "a1", "name": "String_Operation",
                  "operation": "Length", "text": "literal", "save_to": ""}
        self.assertEqual(
            binding.insert_reference(action, "text", "source"),
            "@source")

    def test_promoting_a_generated_value_uses_project_commands(self):
        actions = [
            {"id": "a1", "name": "Get_Page_Title", "save_to": "__value_1"},
            {"id": "a2", "name": "String_Operation", "operation": "Length",
             "text": "@__value_1", "save_to": ""},
        ]
        target = Target(actions)
        target.view_state = {"graph": {"variable_cards": {}},
                             "actions": {"positions": {}}}
        commands.promote_hidden(target, "__value_1", "title", (10, 20), "")
        self.assertEqual(actions[0]["save_to"], "title")
        self.assertEqual(actions[1]["text"], "@title")
        self.assertIn("title", target.variables)
        cards = target.view_state["graph"]["variable_cards"][""]
        self.assertEqual(cards[0]["variable"], "title")
        self.assertEqual(cards[0]["id"], "card_title")

    def test_invariant_checker_flags_half_wires(self):
        from webstudio.graph.wiring import validate_bindings
        actions = [
            {"id": "a1", "name": "Get_Page_Title", "save_to": "__value_1"},
            {"id": "a2", "name": "String_Operation", "operation": "Length",
             "text": "@__value_1", "save_to": ""},
        ]
        self.assertEqual(validate_bindings(actions), [])
        actions[1]["text"] = ""
        self.assertTrue(any("no reader" in item
                            for item in validate_bindings(actions)))

    def test_unknown_kind_is_a_wildcard(self):
        dest = {"id": "a1", "name": "Prompt_AI", "prompt": ""}
        self.assertTrue(binding.can_connect("any", dest, "prompt"))


if __name__ == "__main__":
    unittest.main()
