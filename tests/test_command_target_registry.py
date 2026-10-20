# -*- coding: utf-8 -*-
"""Hidden values written through the command target live on the document."""

import unittest

from webstudio.app.session import WindowCommandTarget
from webstudio.graph.model import IN, OUT, Port
from webstudio.graph import wiring
from webstudio.graph.scene import build_scene


class FakeWindow:
    def __init__(self, actions):
        self.actions = actions
        self.variables = {}
        self.variable_meta = None
        self.view_state = None
        self.changes = 0
        self._command_batch_depth = 0

    def edits_locked(self):
        return False

    def push_undo_state(self):
        pass

    def command_changed(self, variables=False):
        self.changes += 1

    def begin_command_batch(self):
        self._command_batch_depth += 1

    def end_command_batch(self):
        self._command_batch_depth -= 1

    def record_command_history(self, *args):
        pass


class CommandTargetRegistryTest(unittest.TestCase):
    def test_hidden_value_is_visible_to_the_graph_and_the_document(self):
        actions = [
            {"id": "a1", "name": "Get_Page_Title", "save_to": "page_title"},
            {"id": "a2", "name": "String_Operation",
             "operation": "Length", "text": "", "save_to": ""},
        ]
        window = FakeWindow(actions)
        target = WindowCommandTarget(window)
        out = Port(OUT, "page_title", (), params=["save_to"], owner="a1")
        inp = Port(IN, "text", (), params=["text"], owner="a2")
        name = wiring.connect_action_output(target, "a1", out, "a2", inp)

        self.assertIsNotNone(window.variable_meta)
        self.assertEqual([item.name for item in window.variable_meta], [name])
        self.assertTrue(window.variable_meta[0].hidden)

        scene = build_scene(
            actions, window.variables, registry=window.variable_meta)
        self.assertEqual([token.root for token in scene.level.tokens], [name])

    def test_direct_wire_survives_the_two_command_batch(self):
        from webstudio.graph import commands

        actions = [
            {"id": "a1", "name": "Get_Page_Title", "save_to": "page_title"},
            {"id": "a2", "name": "String_Operation",
             "operation": "Length", "text": "", "save_to": ""},
        ]
        window = FakeWindow(actions)
        target = WindowCommandTarget(window)
        out = Port(OUT, "page_title", (), params=["save_to"], owner="a1")
        inp = Port(IN, "text", (), params=["text"], owner="a2")
        name = commands.connect_action_output(target, "a1", out, "a2", inp)

        self.assertEqual(name, "__value_1")
        self.assertEqual(actions[0]["save_to"], "__value_1")
        self.assertEqual(actions[1]["text"], "@__value_1")
        self.assertEqual([item.name for item in window.variable_meta], [name])
        self.assertTrue(window.variable_meta[0].transient)
        scene = build_scene(
            actions, window.variables, registry=window.variable_meta)
        self.assertEqual([token.root for token in scene.level.tokens], [name])
        self.assertEqual(len(scene.level.data_edges), 1)

    def test_view_state_is_shared_with_the_window(self):
        window = FakeWindow([])
        target = WindowCommandTarget(window)
        from webstudio.graph import view_state as vs
        self.assertIsInstance(target.view_state, dict)
        self.assertIs(target.view_state, window.view_state)
        self.assertIsInstance(window.view_state, dict)
        self.assertIsNotNone(vs.cards_for(window.view_state))


if __name__ == "__main__":
    unittest.main()
