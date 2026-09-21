# -*- coding: utf-8 -*-
"""UX-20: dragging near an edge scrolls the list."""

import unittest

from tests.support import require_gtk
from webstudio.ui.autoscroll import (
    EDGE_ZONE, autoscroll_speed, clamped_scroll_value,
)


class AutoscrollMathTest(unittest.TestCase):
    def test_autoscroll_clamps_to_adjustment(self):
        # Above the lower bound and below the upper bound are both clamped.
        self.assertEqual(
            clamped_scroll_value(-50, 0, 1000, 100), 0)
        self.assertEqual(
            clamped_scroll_value(5000, 0, 1000, 100), 900)

    def test_speed_is_zero_outside_the_edges(self):
        self.assertEqual(autoscroll_speed(200, 400), 0)
        self.assertLess(autoscroll_speed(EDGE_ZONE - 1, 400), 0)
        self.assertGreater(autoscroll_speed(400 - EDGE_ZONE + 1, 400), 0)


@require_gtk
class AutoscrollWidgetTest(unittest.TestCase):
    def _scroller(self):
        from gi.repository import Gtk

        window = Gtk.Window()
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_child(Gtk.Label(label="row"))
        scrolled.set_size_request(200, 300)
        window.set_child(scrolled)
        window.present()
        while window.get_width() <= 0:
            from gi.repository import GLib

            GLib.main_context_default().iteration(False)
        adjustment = scrolled.get_vadjustment()
        adjustment.set_upper(1000)
        adjustment.set_page_size(300)
        adjustment.set_value(300)
        return window, scrolled, adjustment

    def test_action_drag_edge_autoscroll(self):
        from webstudio.ui.dnd import EdgeAutoscroll

        window, scrolled, adjustment = self._scroller()
        try:
            autoscroll = EdgeAutoscroll(scrolled)
            start = adjustment.get_value()
            autoscroll.motion(5)
            self.assertNotEqual(autoscroll.tick(), False)
            self.assertLess(adjustment.get_value(), start)
        finally:
            window.destroy()

    def test_variable_drag_edge_autoscroll(self):
        from webstudio.ui.dnd import EdgeAutoscroll

        window, scrolled, adjustment = self._scroller()
        try:
            autoscroll = EdgeAutoscroll(scrolled)
            start = adjustment.get_value()
            autoscroll.motion(scrolled.get_height() - 2)
            autoscroll.tick()
            self.assertGreater(adjustment.get_value(), start)
        finally:
            window.destroy()

    def test_autoscroll_stops_on_drop_and_leave(self):
        from webstudio.ui.dnd import EdgeAutoscroll

        window, scrolled, adjustment = self._scroller()
        try:
            autoscroll = EdgeAutoscroll(scrolled)
            autoscroll.motion(5)
            self.assertIsNotNone(autoscroll._source)
            autoscroll.leave()
            self.assertIsNone(autoscroll._source)
            self.assertIsNone(autoscroll.y)
        finally:
            window.destroy()


if __name__ == "__main__":
    unittest.main()
