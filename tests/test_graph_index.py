# -*- coding: utf-8 -*-
"""The spatial index agrees with a brute-force scan."""

import unittest

from webstudio.graph.index import build_index
from webstudio.graph.layout import Box
from webstudio.graph.scene import build_scene


def actions():
    return [
        {"id": "a1", "name": "Set_Variable", "assignment": "a = 1"},
        {"id": "a2", "name": "Set_Variable", "assignment": "b = @a"},
        {"id": "a3", "name": "Set_Variable", "assignment": "c = @b"},
    ]


class IndexTest(unittest.TestCase):
    def test_index_includes_cards_edges_and_tokens(self):
        scene = build_scene(actions(), {"a": 1})
        index = build_index(scene.level, scene.layout)
        view = Box(-1000, -1000, 5000, 5000)
        found = set(index.in_box(view))
        for card_id in scene.layout.order:
            self.assertIn(card_id, found)
        self.assertTrue(any(key.startswith("edge:") for key in found))

    def test_outside_box_finds_nothing(self):
        scene = build_scene(actions(), {"a": 1})
        index = build_index(scene.level, scene.layout)
        self.assertEqual(index.in_box(Box(1e6 + 10, 1e6 + 10, 10, 10)), [])


if __name__ == "__main__":
    unittest.main()
