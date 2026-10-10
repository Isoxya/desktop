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


@require_gtk
class ActionPagingTest(unittest.TestCase):
    """Long lists build a first page, a tail and a pager in between."""

    window = ActionRowIdentityTest.window

    def long_window(self, count=1000):
        actions = [action(f"a{index}") for index in range(count)]
        return self.window(actions), actions

    @staticmethod
    def page(window, actions):
        from webstudio.ui.editor.action_pages import page_for

        return page_for(window, actions)

    def test_a_long_list_builds_only_a_page_and_a_tail(self):
        from webstudio.ui.editor.action_pages import PAGE_SIZE, TAIL_SIZE

        window, actions = self.long_window(1000)
        self.assertEqual(
            len(window.action_row_widgets), PAGE_SIZE + TAIL_SIZE)
        page = self.page(window, actions)
        self.assertEqual(page.hidden, 1000 - PAGE_SIZE - TAIL_SIZE)
        self.assertIn(id(actions[0]), window.action_row_widgets)
        self.assertIn(id(actions[-1]), window.action_row_widgets)
        self.assertNotIn(id(actions[500]), window.action_row_widgets)
        self.assertIsNotNone(page.pager.get_parent())

    def test_a_short_list_is_built_completely_without_a_pager(self):
        window, actions = self.long_window(130)
        self.assertEqual(len(window.action_row_widgets), 130)
        self.assertIsNone(self.page(window, actions))

    def test_show_more_builds_the_next_page_in_order(self):
        from webstudio.ui.editor.action_pages import PAGE_SIZE, load_more

        window, actions = self.long_window(1000)
        page = self.page(window, actions)
        load_more(window, page)
        self.assertEqual(page.prefix, 2 * PAGE_SIZE)
        self.assertIn(id(actions[PAGE_SIZE]), window.action_row_widgets)
        self.assertIn(id(actions[2 * PAGE_SIZE - 1]),
                      window.action_row_widgets)
        # The new rows sit before the pager and the tail follows it.
        order = []
        child = window.list_box.get_first_child()
        while child is not None:
            order.append(child)
            child = child.get_next_sibling()
        pager_row = page.pager.get_parent()
        last_new = window.action_row_widgets[id(actions[2 * PAGE_SIZE - 1])][0]
        first_tail = window.action_row_widgets[id(actions[page.tail_start])][0]
        self.assertLess(order.index(last_new.get_parent()),
                        order.index(pager_row))
        self.assertLess(order.index(pager_row),
                        order.index(first_tail.get_parent()))

    def test_showing_everything_removes_the_pager(self):
        from webstudio.ui.editor.action_pages import load_more

        window, actions = self.long_window(400)
        page = self.page(window, actions)
        load_more(window, page, everything=True)
        self.assertEqual(len(window.action_row_widgets), 400)
        self.assertIsNone(self.page(window, actions))

    def test_a_rebuild_keeps_what_the_user_revealed(self):
        from webstudio.ui.editor.action_pages import PAGE_SIZE, load_more

        window, actions = self.long_window(1000)
        load_more(window, self.page(window, actions))
        window.rebuild_list_box()
        self.assertEqual(self.page(window, actions).prefix, 2 * PAGE_SIZE)
        window.rebuild_list_box(preserve_scroll=False)
        self.assertEqual(self.page(window, actions).prefix, PAGE_SIZE)

    def test_an_action_added_at_the_end_is_visible(self):
        window, actions = self.long_window(1000)
        page = self.page(window, actions)
        hidden = page.hidden
        added = action("new")
        actions.append(added)
        window.refresh_action_tree()
        self.assertIn(id(added), window.action_row_widgets)
        self.assertEqual(self.page(window, actions).hidden, hidden)

    def test_an_action_added_in_the_hidden_part_only_changes_the_count(self):
        window, actions = self.long_window(1000)
        hidden = self.page(window, actions).hidden
        built = len(window.action_row_widgets)
        added = action("middle")
        actions.insert(500, added)
        window.refresh_action_tree()
        self.assertNotIn(id(added), window.action_row_widgets)
        self.assertEqual(len(window.action_row_widgets), built)
        self.assertEqual(self.page(window, actions).hidden, hidden + 1)

    def test_an_action_added_below_the_last_visible_one_shows_up(self):
        from webstudio.ui.editor.action_pages import PAGE_SIZE

        window, actions = self.long_window(1000)
        added = action("below-last-visible")
        actions.insert(PAGE_SIZE, added)
        window.refresh_action_tree()
        self.assertIn(id(added), window.action_row_widgets)
        self.assertEqual(self.page(window, actions).prefix, PAGE_SIZE + 1)

    def test_removing_visible_and_hidden_actions_keeps_the_count_right(self):
        window, actions = self.long_window(1000)
        page = self.page(window, actions)
        hidden = page.hidden
        visible = actions.pop(3)
        window.refresh_action_tree()
        self.assertNotIn(id(visible), window.action_row_widgets)
        self.assertEqual(self.page(window, actions).hidden, hidden)
        actions.pop(500)
        window.refresh_action_tree()
        self.assertEqual(self.page(window, actions).hidden, hidden - 1)

    def test_editing_a_hidden_action_does_not_rebuild(self):
        window, actions = self.long_window(1000)
        before = dict(window.action_row_widgets)
        actions[500]["assignment"] = "changed"
        window.refresh_action_tree()
        self.assertEqual(window.action_row_widgets, before)

    def test_the_running_highlight_builds_a_hidden_row(self):
        from webstudio.ui.editor.action_pages import PAGE_SIZE

        window, actions = self.long_window(1000)
        target = actions[PAGE_SIZE + 5]
        self.assertNotIn(id(target), window.action_row_widgets)
        window._build_hidden_row(target)
        self.assertIn(id(target), window.action_row_widgets)
        self.assertEqual(self.page(window, actions).prefix, PAGE_SIZE + 100)

    def test_a_running_rebuild_reveals_the_running_action(self):
        window, actions = self.long_window(1000)
        target = actions[450]
        window.is_running = True
        window.current_running_action = target
        window.rebuild_list_box()
        self.assertIn(id(target), window.action_row_widgets)

    def test_long_child_lists_are_paged_too(self):
        from webstudio.ui.editor.action_pages import PAGE_SIZE, TAIL_SIZE

        children = [action(f"c{index}") for index in range(500)]
        block = action("block", "Action_Group", children)
        window = self.window([block])
        self.assertEqual(
            len(window.action_row_widgets), 1 + PAGE_SIZE + TAIL_SIZE)
        self.assertIsNotNone(self.page(window, children))

    def test_a_long_rebuild_stays_within_budget(self):
        start = time.monotonic()
        window, _actions = self.long_window(5000)
        window.rebuild_list_box(preserve_scroll=False)
        self.assertLess(time.monotonic() - start, 5.0)


if __name__ == "__main__":
    unittest.main()
