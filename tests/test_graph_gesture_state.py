# -*- coding: utf-8 -*-
"""A rebuild drops any gesture that might still hold a stale card."""

import unittest

from webstudio.ui.graph.interaction import GraphInput
from webstudio.ui.graph.view import GraphView


class FakeOverlay:
    def __init__(self):
        self.moving = "a1"
        self.moving_cards = ("a1", "a2")
        self.marquee = (0, 0, 10, 10)
        self.wire = ("start", "end", "x", None)
        self.hover = "hit"


class FakeView(GraphInput):
    def __init__(self):
        self.overlay = FakeOverlay()
        self._mode = "wire"
        self._source = {"card": "a1"}
        self._press = "hit"
        self._move_box = object()
        self._moved = True
        self._extend = True
        self._drag_anchor = object()
        self._moving_cards = ("a1", "a2")
        self._move_boxes = {"a1": object()}
        self._marquee = (1, 2)
        self._popover = None

    def _close_popover(self):
        self._popover = None


class GestureTest(unittest.TestCase):
    def test_cancel_clears_every_gesture_field(self):
        view = FakeView()
        view._cancel_gesture()
        self.assertIsNone(view._mode)
        self.assertIsNone(view._source)
        self.assertIsNone(view._press)
        self.assertIsNone(view._move_box)
        self.assertIsNone(view._drag_anchor)
        self.assertFalse(view._moved)
        self.assertFalse(view._extend)
        self.assertEqual(view.overlay.moving, "")
        self.assertIsNone(view.overlay.wire)
        self.assertIsNone(view.overlay.hover)
        self.assertEqual(view.overlay.moving_cards, ())
        self.assertIsNone(view.overlay.marquee)
        self.assertEqual(view._moving_cards, ())
        self.assertEqual(view._move_boxes, {})
        self.assertIsNone(view._marquee)

    def test_cancel_does_not_close_an_open_menu(self):
        # Showing a popover grabs the pointer and cancels the canvas drag.
        # Cancelling the drag must not dismiss the menu whose button is about
        # to handle the click.
        view = FakeView()
        popover = object()
        view._popover = popover
        view._cancel_gesture()
        self.assertIs(view._popover, popover)

    def test_marquee_selects_cards_it_touches(self):
        from webstudio.graph.layout import Box

        class Card:
            movable = True

        view = FakeView()
        view.overlay.marquee = (0, 0, 20, 20)
        view.selection = {"old"}
        view.state = type("State", (), {"selected": "old"})()
        view.layout = type("Layout", (), {
            "order": ["a1", "a2"],
            "boxes": {"a1": Box(0, 0, 10, 10),
                      "a2": Box(60, 60, 10, 10)}})()
        view.level = type("Level", (), {
            "cards": {"a1": Card(), "a2": Card()}})()
        view._extend = False
        view.invalidate_selection = lambda: None
        view._finish_marquee()
        self.assertEqual(view.selection, {"a1"})
        self.assertEqual(view.state.selected, "a1")
        self.assertIsNone(view.overlay.marquee)

    def test_shift_click_extends_the_selection(self):
        from gi.repository import Gdk

        view = FakeView()
        view.area = type("Area", (), {"grab_focus": lambda self: None})()
        view.graph_tool = "select"
        view.tx = view.ty = 0.0
        view.hit_at = lambda x, y: None
        view.to_graph = lambda x, y: (x, y)
        gesture = type("Gesture", (), {
            "get_current_event_state": lambda self:
            Gdk.ModifierType.SHIFT_MASK})()
        view._on_drag_begin(gesture, 0, 0)
        self.assertTrue(view._extend)

    def test_shift_click_adds_a_card_to_the_selection(self):
        class Card:
            movable = True
            variable = ""
            action = None

        hit = type("Hit", (), {"kind": "card", "card": "a2"})()
        view = FakeView()
        view.state = type("State", (), {"selected": "a1"})()
        view.selection = {"a1"}
        view.level = type("Level", (), {
            "cards": {"a1": Card(), "a2": Card()}})()
        view.invalidate_selection = lambda: None
        view._click(hit)
        self.assertEqual(view.selection, {"a1", "a2"})
        self.assertEqual(view.state.selected, "a2")

    def test_control_marquee_adds_to_the_selection(self):
        from webstudio.graph.layout import Box

        class Card:
            movable = True

        view = FakeView()
        view.overlay.marquee = (0, 0, 20, 20)
        view.selection = {"a2"}
        view.state = type("State", (), {"selected": "a2"})()
        view.layout = type("Layout", (), {
            "order": ["a1", "a2"],
            "boxes": {"a1": Box(0, 0, 10, 10),
                      "a2": Box(60, 60, 10, 10)}})()
        view.level = type("Level", (), {
            "cards": {"a1": Card(), "a2": Card()}})()
        view._extend = True
        view.invalidate_selection = lambda: None
        view._finish_marquee()
        self.assertEqual(view.selection, {"a1", "a2"})

    def test_selection_changes_the_tile_cache_key(self):
        first = GraphView._tile_key_for(
            1.0, 3, 2, frozenset({"a1"}), frozenset({"a1", "a2"}))
        second = GraphView._tile_key_for(
            1.0, 3, 2, frozenset({"a2"}), frozenset({"a2", "a3"}))
        self.assertNotEqual(first, second)


if __name__ == "__main__":
    unittest.main()
