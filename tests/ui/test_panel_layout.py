# -*- coding: utf-8 -*-
"""Panel placement must not briefly force the window wider than it was."""

import unittest

from isoxya.ui.shell.layout import WindowLayoutMixin


class FakeSplit:
    """The two properties `_set_split_state` reads and writes."""

    def __init__(self, collapsed=False, shown=False):
        self.collapsed = bool(collapsed)
        self.shown = bool(shown)
        self.calls = []
        self.min_width = None
        self.max_width = None

    def get_collapsed(self):
        return self.collapsed

    def set_collapsed(self, collapsed):
        self.calls.append(("collapsed", bool(collapsed)))
        self.collapsed = bool(collapsed)

    def get_show_sidebar(self):
        return self.shown

    def set_show_sidebar(self, shown):
        self.calls.append(("show", bool(shown)))
        self.shown = bool(shown)

    def set_min_sidebar_width(self, width):
        self.min_width = width

    def set_max_sidebar_width(self, width):
        self.max_width = width


class SplitStateOrderTest(unittest.TestCase):
    def setUp(self):
        self.layout = WindowLayoutMixin()

    def test_closing_an_overlay_only_hides_it(self):
        split = FakeSplit(collapsed=True, shown=True)

        self.layout._set_split_state(split, shown=False, overlays=False)

        self.assertEqual(split.calls, [("show", False)])
        self.assertFalse(split.shown)
        self.assertTrue(split.collapsed)

    def test_opening_an_overlay_collapses_before_showing_it(self):
        split = FakeSplit(collapsed=False, shown=False)

        self.layout._set_split_state(split, shown=True, overlays=True)

        self.assertEqual(split.calls, [
            ("collapsed", True),
            ("show", True),
        ])
        self.assertTrue(split.shown)
        self.assertTrue(split.collapsed)

    def test_opening_beside_fixes_the_layout_before_showing(self):
        split = FakeSplit(collapsed=True, shown=False)

        self.layout._set_split_state(split, shown=True, overlays=False)

        self.assertEqual(split.calls, [
            ("collapsed", False),
            ("show", True),
        ])
        self.assertTrue(split.shown)
        self.assertFalse(split.collapsed)

    def test_variables_overlay_does_not_hold_the_window_open(self):
        self.layout.overlay_split_view = FakeSplit(
            collapsed=False, shown=False)
        self.layout.main_split_view = FakeSplit(
            collapsed=True, shown=True)

        self.layout._apply_panel_overlay_geometry()

        self.assertEqual(self.layout.main_split_view.min_width, 0)
        self.assertEqual(self.layout.main_split_view.max_width, 320.0)

    def test_hidden_variables_panel_does_not_hold_the_window_open(self):
        self.layout.overlay_split_view = FakeSplit(
            collapsed=False, shown=False)
        self.layout.main_split_view = FakeSplit(
            collapsed=True, shown=False)

        self.layout._apply_panel_overlay_geometry()

        self.assertEqual(self.layout.main_split_view.min_width, 0)

    def test_side_by_side_variables_panel_keeps_its_minimum_width(self):
        self.layout.overlay_split_view = FakeSplit(
            collapsed=False, shown=False)
        self.layout.main_split_view = FakeSplit(
            collapsed=False, shown=True)

        self.layout._apply_panel_overlay_geometry()

        self.assertEqual(self.layout.main_split_view.min_width, 320)
        self.assertEqual(self.layout.main_split_view.max_width, 320.0)

    def test_panel_sync_reapplies_browser_width_and_resize_handle(self):
        self.layout.overlay_split_view = FakeSplit(
            collapsed=False, shown=True)
        self.layout.main_split_view = FakeSplit(
            collapsed=False, shown=False)
        calls = []
        self.layout._apply_browser_sidebar_width = (
            lambda: calls.append("width"))
        self.layout._sync_browser_sidebar_resize_handle = (
            lambda: calls.append("handle"))

        self.layout._sync_sidebar_back_buttons()

        self.assertEqual(calls, ["width", "handle"])
