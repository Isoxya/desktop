# -*- coding: utf-8 -*-
"""A hidden wire has one token at its visible midpoint."""

import unittest

from webstudio.graph.layout import hit_test, layout_level
from webstudio.graph.level import build_level
from webstudio.graph.model import IN, OUT, Port, build_graph
from webstudio.graph import wiring
from webstudio.variables import registry as reg


def make_scene():
    actions = [
        {"id": "a1", "name": "Set_Variable",
         "assignment": "__value_1 = 1"},
        {"id": "a2", "name": "Set_Variable",
         "assignment": "second = @__value_1"},
    ]
    registry = [reg.Variable("__value_1", hidden=True, generated=True,
                             type="string")]
    graph = build_graph(actions, {}, registry)
    level = build_level(graph)
    layout = layout_level(level)
    return level, layout


class HiddenTokenTest(unittest.TestCase):
    def test_token_exists_and_is_hittable(self):
        level, layout = make_scene()
        self.assertEqual(len(level.tokens), 1)
        token_id, point = next(iter(layout.tokens.items()))
        hit = hit_test(level, layout, point[0], point[1])
        self.assertIsNotNone(hit)
        self.assertEqual((hit.kind, hit.card), ("token", token_id))

    def test_auto_created_hidden_value_gets_a_midpoint_token(self):
        class Target:
            actions = [
                {"id": "a1", "name": "Get_Page_Title", "save_to": ""},
                {"id": "a2", "name": "Set_Variable",
                 "assignment": "copy = @x"},
            ]
            variable_meta = []
            variables = {}
            view_state = None

            def push_undo_state(self):
                pass

            def command_changed(self, variables=False):
                pass

        target = Target()
        out = Port(OUT, "title", (), params=["save_to"], owner="a1")
        inp = Port(IN, "x", (), params=["assignment"], owner="a2")
        name = wiring.connect_action_output(target, "a1", out, "a2", inp)
        graph = build_graph(target.actions, {}, target.variable_meta)
        level = build_level(graph)
        layout = layout_level(level)
        self.assertTrue(any(token.root == name for token in level.tokens))
        self.assertTrue(any(token_id.startswith(f"token:{name}")
                            for token_id in layout.tokens))

    def test_missing_edge_does_not_create_a_token(self):
        actions = [{"id": "a1", "name": "Set_Variable",
                    "assignment": "first = @__value_1"}]
        registry = [reg.Variable("__value_1", hidden=True)]
        graph = build_graph(actions, {}, registry)
        level = build_level(graph)
        self.assertEqual(level.tokens, [])


if __name__ == "__main__":
    unittest.main()
