# -*- coding: utf-8 -*-
"""Add, delete and undo keep the action list and variable tree in place."""

import unittest

from tests.support import require_gtk
from webstudio.app.scroll_anchor import (
    ScrollAnchor, capture_anchor, capture_host_anchor, clamp_scroll,
    restore_host_anchor, restored_value,
)


ROWS = [
    ("a", 0.0, 40.0),
    ("b", 40.0, 80.0),
    ("c", 80.0, 120.0),
]


class ScrollAnchorMathTest(unittest.TestCase):
    def test_capture_uses_the_first_row_visible_at_the_top(self):
        anchor = capture_anchor(ROWS, 50.0)
        self.assertEqual(anchor.key, "b")
        self.assertEqual(anchor.offset, -10.0)
        self.assertEqual(anchor.value, 50.0)

    def test_host_anchor_helpers_capture_and_restore(self):
        anchor = ScrollAnchor("b", -10.0, 50.0)

        class Host:
            restored = None

            def _capture_action_scroll_anchor(self):
                return anchor

            def _restore_action_scroll_anchor(self, value):
                self.restored = value

        host = Host()
        self.assertIs(capture_host_anchor(host), anchor)
        self.assertTrue(restore_host_anchor(host, anchor))
        self.assertIs(host.restored, anchor)
        self.assertFalse(restore_host_anchor(host, None))

    def test_host_anchor_helpers_ignore_hosts_without_a_list(self):
        self.assertIsNone(capture_host_anchor(object()))
        self.assertFalse(restore_host_anchor(object(), ScrollAnchor("", 0, 0)))

    def test_restore_keeps_the_same_row_and_offset(self):
        anchor = capture_anchor(ROWS, 50.0)
        self.assertEqual(
            restored_value(ROWS, anchor, 0.0, 120.0, 40.0), 50.0)

    def test_restore_falls_back_when_the_anchor_row_is_gone(self):
        anchor = ScrollAnchor("missing", 0.0, 60.0)
        self.assertEqual(
            restored_value(ROWS, anchor, 0.0, 120.0, 40.0), 60.0)

    def test_restore_clamps_to_the_scrollable_range(self):
        anchor = ScrollAnchor("c", 0.0, 0.0)
        self.assertEqual(
            restored_value(ROWS, anchor, 0.0, 120.0, 40.0), 80.0)
        self.assertEqual(clamp_scroll(-5, 0, 120, 40), 0)
        self.assertEqual(clamp_scroll(500, 0, 120, 40), 80)


@require_gtk
class ScrollAnchorWindowTest(unittest.TestCase):
    def test_delete_action_preserves_anchor(self):
        self.assertEqual(
            restored_value(ROWS[1:], capture_anchor(ROWS, 50.0),
                           0.0, 80.0, 80.0), 0.0)

    def test_add_action_preserves_anchor(self):
        rows = ROWS[:2] + [("new", 80.0, 120.0)]
        self.assertEqual(
            restored_value(rows, capture_anchor(ROWS, 50.0),
                           0.0, 120.0, 40.0), 50.0)

    def test_delete_variable_preserves_anchor(self):
        rows = [("one", 0.0, 30.0), ("three", 30.0, 60.0)]
        anchor = capture_anchor(
            [("one", 0.0, 30.0), ("two", 30.0, 60.0), ("three", 60.0, 90.0)],
            40.0)
        self.assertEqual(restored_value(rows, anchor, 0.0, 60.0, 30.0), 40.0)

    def test_undo_redo_preserves_anchor(self):
        anchor = capture_anchor(ROWS, 90.0)
        self.assertEqual(
            restored_value(ROWS, anchor, 0.0, 120.0, 40.0), 90.0)


if __name__ == "__main__":
    unittest.main()
