# -*- coding: utf-8 -*-
"""Transient-value circles are placed and moved like variable cards."""

import unittest

from webstudio.graph import edit
from webstudio.graph import view_state as vs
from webstudio.graph.layout import hit_test, layout_level
from webstudio.graph.scene import build_scene


def actions():
    return [
        {"id": "a1", "name": "Set_Variable",
         "assignment": "scratch = 1"},
        {"id": "a2", "name": "Set_Variable",
         "assignment": "result = @scratch"},
    ]


class Target:
    def __init__(self, state=None):
        self.actions = actions()
        self.view_state = state or vs.empty_document()
        self.changes = 0
        self.undos = 0
        self.is_running = False

    def edits_locked(self):
        return False

    def push_undo_state(self):
        self.undos += 1

    def command_changed(self):
        self.changes += 1


class TransientTokenLayoutTest(unittest.TestCase):
    def test_a_circle_takes_the_variable_column_after_its_writer(self):
        scene = build_scene(actions(), {})
        self.assertEqual(len(scene.level.tokens), 1)
        token = scene.level.tokens[0]
        self.assertEqual(token.grid, (0, 1))
        point = scene.layout.tokens[token.id]
        writer = scene.layout.boxes["a1"]
        reader = scene.layout.boxes["a2"]
        self.assertGreater(point[0], writer.right)
        self.assertLess(point[0], reader.x)

    def test_a_transient_has_only_one_circle(self):
        scene = build_scene([
            {"id": "a1", "name": "Set_Variable",
             "assignment": "scratch = 1"},
            {"id": "a2", "name": "Set_Variable",
             "assignment": "one = @scratch"},
            {"id": "a3", "name": "Set_Variable",
             "assignment": "two = @scratch"},
        ], {})
        self.assertEqual(len(scene.level.tokens), 1)

    def test_a_transient_wire_goes_through_its_circle(self):
        scene = build_scene(actions(), {})
        token = scene.level.tokens[0]
        edge = next(edge for edge in scene.level.data_edges
                    if edge.root == token.root)
        points = scene.layout.data_wire(edge)
        self.assertEqual(len(points), 3)
        self.assertEqual(points[0], scene.layout.anchor(
            edge.src, edge.src_key))
        self.assertEqual(points[1], scene.layout.tokens[token.id])
        self.assertEqual(points[2], scene.layout.anchor(
            edge.dst, edge.dst_key))

    def test_a_saved_circle_position_wins_over_automatic_placement(self):
        first = build_scene(actions(), {})
        token_id = first.level.tokens[0].id
        state = vs.empty_document()
        state["actions"]["positions"][token_id] = [1200, 900]
        scene = build_scene(actions(), {}, view_state=state)
        self.assertEqual(scene.layout.tokens[token_id], (1200, 900))
        hit = hit_test(scene.level, scene.layout, 1200, 900)
        self.assertEqual((hit.kind, hit.card), ("token", token_id))

    def test_auto_arrange_makes_a_dragged_circle_automatic_again(self):
        first = build_scene(actions(), {})
        token_id = first.level.tokens[0].id
        state = vs.empty_document()
        state["actions"]["positions"][token_id] = [1200, 900]
        target = Target(state)
        self.assertGreater(edit.clear_all_positions(target), 0)
        self.assertEqual(state["actions"]["positions"], {})
        scene = build_scene(actions(), {}, view_state=state)
        self.assertNotEqual(scene.layout.tokens[token_id], (1200, 900))

    def test_setting_a_circle_position_is_cosmetic(self):
        target = Target()
        token_id = "token:scratch:a1:a2"
        self.assertTrue(edit.set_token_position(
            target, token_id, 10.4, 20.6))
        self.assertEqual(
            target.view_state["actions"]["positions"][token_id], [10, 21])
        self.assertEqual(target.changes, 1)
        self.assertEqual(target.undos, 0)
        self.assertFalse(edit.set_token_position(
            target, token_id, 10.4, 20.6))


class DragTarget(Target):
    def __init__(self, state):
        super().__init__(state)


class DragView:
    """The parts of the gesture mixin a circle drag needs."""

    def __init__(self, scene, target):
        self.layout = scene.layout
        self.level = scene.level
        self.target = target
        self.overlay = type("Overlay", (), {
            "moving_token": scene.level.tokens[0].id,
            "moving_token_offset": (30.0, 20.0),
        })()
        self._moving_token = self.overlay.moving_token
        self.rebuilt = 0

    def _try(self, operation, *args):
        return operation(self.target, *args)

    def _rebuild_current(self):
        self.rebuilt += 1


class DraggingTest(unittest.TestCase):
    def test_dropping_a_circle_saves_where_it_was_left(self):
        from webstudio.ui.graph.gestures import GraphGestures

        state = vs.empty_document()
        scene = build_scene(actions(), {}, view_state=state)
        target = DragTarget(state)
        view = DragView(scene, target)
        token_id = view._moving_token
        before = scene.layout.tokens[token_id]
        GraphGestures._drop_token(view)
        saved = state["actions"]["positions"][token_id]
        self.assertEqual(saved, [round(before[0] + 30),
                                 round(before[1] + 20)])
        self.assertEqual(view.rebuilt, 1)


if __name__ == "__main__":
    unittest.main()
