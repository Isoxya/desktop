# -*- coding: utf-8 -*-
"""Malformed coordinates never reach the painter."""

import os
import tempfile
import unittest

from webstudio.actions.tree import ensure_action_ids
from webstudio.graph.edit import GraphEditError, set_position
from webstudio.graph.geometry import finite_point
from webstudio.graph.layout import stored_position
from webstudio.graph.level import START, build_level
from webstudio.graph.model import build_graph
from webstudio.project.persistence.project_file import (
    load_app_state, save_app_state,
)
from webstudio.settings.defaults import DEFAULT_PROJECT_CONFIG


class FakeTarget:
    def __init__(self, actions):
        self.actions = actions
        self.changes = 0
        self.undos = 0

    def edits_locked(self):
        return False

    def push_undo_state(self):
        self.undos += 1

    def command_changed(self, variables=False):
        self.changes += 1


class PositionValidationTest(unittest.TestCase):
    def test_finite_point_rejects_everything_unsafe(self):
        for value in (None, "1,2", (True, 0), (float("nan"), 0),
                      (float("inf"), 0), (0, -1e999), [1], (1, 2, 3)):
            self.assertIsNone(finite_point(value), value)
        self.assertEqual(finite_point((1.5, -2)), (1.5, -2.0))

    def test_stored_position_ignores_invalid_action_data(self):
        level = build_level(build_graph([{
            "id": "a1", "name": "Set_Variable", "assignment": "a = 1",
            "graph_pos": [float("nan"), 0],
        }]))
        self.assertIsNone(stored_position(level.cards["a1"]))

    def test_set_position_refuses_bad_coordinates(self):
        target = FakeTarget([{
            "id": "a1", "name": "Set_Variable", "assignment": "a = 1",
        }])
        with self.assertRaises(GraphEditError):
            set_position(target, "a1", float("inf"), 0)
        self.assertEqual(target.undos, 0)
        self.assertTrue(set_position(target, "a1", 10, 20))
        self.assertEqual(target.actions[0]["graph_pos"], [10, 20])

    def test_loading_a_project_drops_invalid_graph_pos(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "bad.webstudio")
            actions = [{
                "id": "a1", "name": "Set_Variable", "assignment": "a = 1",
                "graph_pos": [float("nan"), 4],
            }]
            self.assertTrue(save_app_state(path, actions, {},
                                           DEFAULT_PROJECT_CONFIG))
            loaded = load_app_state(path, {}, DEFAULT_PROJECT_CONFIG)[0]
            self.assertNotIn("graph_pos", loaded[0])


if __name__ == "__main__":
    unittest.main()
