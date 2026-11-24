# -*- coding: utf-8 -*-
"""View state is cosmetic: bad entries are dropped, not fatal."""

import unittest

from isoxya.graph import view_state as vs


class ViewStateTest(unittest.TestCase):
    def test_invalid_cards_and_viewports_are_dropped(self):
        warnings = []
        state = vs.clean_document({
            "actions": {"positions": {
                "a1": [1, 2], "a2": [float("nan"), 0], "a3": [1e999, 0],
            }, "collapsed": ["a1", 4]},
            "graph": {
                "variable_cards": {"": [
                    {"id": "c1", "variable": "user", "position": [1, 2]},
                    {"id": "c2", "variable": "user", "position": [float("inf"), 0]},
                    {"id": "c1", "variable": "user", "position": [3, 4]},
                    {"id": "c3", "variable": "missing", "position": [1, 2]},
                ]},
                "port_bindings": {"": {"save_to": "c2", "other": "c1"}},
                "viewports": {"": [1.0, 0, 0], "bad": [float("nan"), 0, 0]},
                "expanded": {"": ["user.name", 3]},
            },
        }, variables={"user": ""}, warn=warnings.append)
        self.assertEqual(vs.positions_for(state), {"a1": [1.0, 2.0]})
        self.assertEqual(vs.collapsed_for(state), ["a1"])
        self.assertEqual(len(vs.cards_for(state)), 1)
        self.assertEqual(vs.bindings_for(state), {"other": "c1"})
        self.assertEqual(len(vs.viewport_for(state, "bad") or []), 0)
        self.assertEqual(vs.expanded_for(state), ["user.name"])
        self.assertTrue(warnings)

    def test_collecting_moves_cosmetic_keys_out_of_actions(self):
        actions = [{
            "id": "a1", "name": "Set_Variable", "assignment": "a = 1",
            "graph_pos": [4, 5], "collapsed": True,
            "children": [{"id": "a2", "name": "Comment", "graph_pos": "bad"}],
        }]
        state = vs.collect_action_view_state(actions, warn=lambda _m: None)
        self.assertNotIn("graph_pos", actions[0])
        self.assertNotIn("collapsed", actions[0])
        self.assertNotIn("graph_pos", actions[0]["children"][0])
        self.assertEqual(vs.positions_for(state), {"a1": [4.0, 5.0]})
        self.assertEqual(vs.collapsed_for(state), ["a1"])

    def test_renaming_a_variable_moves_cards_and_port_bindings(self):
        state = vs.empty_document()
        state["graph"]["variable_cards"][""] = [
            {"id": "c1", "variable": "old", "x": 0, "y": 0,
             "expanded_paths": []},
        ]
        wire_key = "wire:" + (
            '["in","old",[],"a1",["text"]]')
        state["graph"]["port_bindings"][""] = {
            wire_key: "c1",
            "in:old": "v:old",
            "out:other": "v:other",
        }
        vs.rename_variable(state, "old", "new")
        self.assertEqual(
            vs.cards_for(state)[0]["variable"], "new")
        self.assertEqual(vs.bindings_for(state), {
            'wire:["in","new",[],"a1",["text"]]': "c1",
            "in:new": "v:new",
            "out:other": "v:other",
        })


if __name__ == "__main__":
    unittest.main()
