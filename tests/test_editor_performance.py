# -*- coding: utf-8 -*-
"""Editing one action must not rebuild every row in the action list."""

import time
import unittest

from tests.support import require_gtk
from webstudio.actions.render_state import (
    action_signature, diff_render_state, render_state,
)


def action(action_id, name="Set_Variable", children=None, **settings):
    item = {
        "id": action_id,
        "name": name,
        "children": children,
        "collapsed": False,
    }
    item.update(settings)
    return item


class RenderStateTest(unittest.TestCase):
    def test_one_edited_action_is_the_only_difference(self):
        before = render_state([
            action("a1", assignment="x = 1"),
            action("a2", assignment="y = 2"),
        ])
        after = render_state([
            action("a1", assignment="x = 1"),
            action("a2", assignment="y = 3"),
        ])
        diff = diff_render_state(before, after)
        self.assertEqual(diff.edited, ["a2"])
        self.assertEqual(diff.added, [])
        self.assertEqual(diff.removed, [])
        self.assertFalse(diff.structure_changed)

    def test_adding_one_action_does_not_count_as_a_move(self):
        before = render_state([action("a1")])
        after = render_state([action("a1"), action("a2")])
        diff = diff_render_state(before, after)
        self.assertEqual(diff.added, ["a2"])
        self.assertFalse(diff.structure_changed)

    def test_removing_one_action_does_not_count_as_a_move(self):
        before = render_state([action("a1"), action("a2"), action("a3")])
        after = render_state([action("a1"), action("a3")])
        diff = diff_render_state(before, after)
        self.assertEqual(diff.removed, ["a2"])
        self.assertFalse(diff.structure_changed)

    def test_moving_an_action_is_a_structural_change(self):
        before = render_state([action("a1"), action("a2")])
        after = render_state([action("a2"), action("a1")])
        self.assertTrue(diff_render_state(before, after).structure_changed)

    def test_a_child_edit_does_not_edit_its_block(self):
        before = render_state([
            action("block", "Action_Group", [
                action("child", assignment="x = 1"),
            ]),
        ])
        after = render_state([
            action("block", "Action_Group", [
                action("child", assignment="x = 2"),
            ]),
        ])
        self.assertEqual(diff_render_state(before, after).edited, ["child"])

    def test_signature_ignores_children_contents(self):
        first = action_signature(action(
            "block", "Action_Group", [action("a", assignment="x = 1")]))
        second = action_signature(action(
            "block", "Action_Group", [action("a", assignment="x = 2")]))
        self.assertEqual(first, second)


@require_gtk
class ActionRowIdentityTest(unittest.TestCase):
    def window(self, actions):
        from gi.repository import Gtk
        from webstudio.ui.panels.actions import ActionPanelMixin

        class FakeWindow(ActionPanelMixin):
            def edits_locked(self):
                return False

            def refuse_edit(self):
                return False

            def copy_action_id(self, _action_id):
                pass

            def run_edit_command(self, *_args, **_kwargs):
                return True

        window = FakeWindow()
        window.actions = actions
        window.is_running = False
        window.subflows = []
        window.current_running_action = None
        window.last_focused_action = None
        window.ui_preferences = {}
        window.breakpoints = set()
        window.flash_action = None
        window.list_box = Gtk.ListBox()
        window.list_scrolled = None
        window.action_row_widgets = {}
        window.action_row_labels = {}
        window.action_children_widgets = {}
        window.rebuild_list_box(preserve_scroll=False)
        return window

    def test_edit_does_not_rebuild_all_rows(self):
        actions = [action("a1"), action("a2"), action("a3")]
        window = self.window(actions)
        before = {
            id(item): window.action_row_widgets[id(item)][0]
            for item in actions
        }

        actions[1]["assignment"] = "changed = yes"
        window.refresh_action_tree()

        self.assertIsNot(
            window.action_row_widgets[id(actions[1])][0], before[id(actions[1])])
        self.assertIs(
            window.action_row_widgets[id(actions[0])][0], before[id(actions[0])])
        self.assertIs(
            window.action_row_widgets[id(actions[2])][0], before[id(actions[2])])

    def test_collapsed_large_project_build_budget(self):
        children = [action(f"child-{index}") for index in range(50)]
        actions = [
            action(f"group-{index}", "Action_Group", children, collapsed=True)
            for index in range(100)
        ]
        start = time.monotonic()
        window = self.window(actions)
        elapsed = time.monotonic() - start

        self.assertLess(elapsed, 5.0)
        # A collapsed block only builds its own row.
        self.assertEqual(len(window.action_row_widgets), 100)

    def test_large_list_scroll_frame_budget(self):
        actions = [action(f"action-{index}") for index in range(1000)]
        window = self.window(actions)
        start = time.monotonic()
        for _ in range(10):
            window.rebuild_list_box(preserve_scroll=False)
        self.assertLess(time.monotonic() - start, 10.0)


if __name__ == "__main__":
    unittest.main()
