# -*- coding: utf-8 -*-
"""A scene is applied as one consistent unit."""

import unittest
from unittest import mock

from webstudio.graph.scene import SceneError, build_scene


def action(action_id="a1", name="Set_Variable", assignment="a = 1"):
    return {"id": action_id, "name": name, "assignment": assignment}


class SceneTest(unittest.TestCase):
    def test_scene_has_matching_level_and_layout(self):
        actions = [action(), action("a2", assignment="b = @a")]
        scene = build_scene(actions, {"a": 1})
        self.assertEqual(set(scene.level.cards), set(scene.layout.boxes))
        self.assertEqual(scene.graph.nodes["a1"].action, actions[0])

    def test_layout_failure_becomes_scene_error(self):
        with mock.patch("webstudio.graph.scene.layout_level",
                        side_effect=ValueError("layout broke")):
            with self.assertRaises(SceneError):
                build_scene([action()], {})

    def test_build_scene_does_not_mutate_actions(self):
        actions = [{"name": "Set_Variable", "assignment": "a = 1"}]
        before = [dict(item) for item in actions]
        build_scene(actions, {})
        self.assertEqual(actions, before)


if __name__ == "__main__":
    unittest.main()
