# -*- coding: utf-8 -*-
"""UX-05 and UX-06: numeric chips and the running-row highlight."""

import copy
import unittest

from tests.support import require_gtk


class _FakeWrapper:
    def __init__(self, mapped=True):
        self.mapped = mapped

    def get_mapped(self):
        return self.mapped


def _make_window():
    from webstudio.ui.panels.actions import ActionPanelMixin

    class FakeWindow(ActionPanelMixin):
        is_running = False
        current_running_action = None
        current_running_widget = None
        flash_action = None
        last_focused_action = None
        action_row_widgets = None
        action_row_labels = None
        breakpoints = set()
        ui_preferences = {"debug_options": False}

        def edits_locked(self):
            return False

        def handle_drag_prepare(self, obj, lst):
            return None

        def handle_drop_center(self, obj, value):
            return False

        def handle_drop_below(self, lst, obj, value):
            return False

        def handle_drop_above(self, lst, obj, value):
            return False

        def copy_action_id(self, action_id):
            pass

        def open_edit_dialog(self, obj):
            pass

        def add_child_to_block(self, obj):
            pass

        def delete_action(self, lst, obj):
            pass

        def run_edit_command(self, line, context=None):
            pass

        def toggle_breakpoint(self, obj, ident, button):
            pass

        def toggle_collapse(self, obj, holder=None):
            pass

    return FakeWindow()


@require_gtk
class NumericChipTest(unittest.TestCase):
    def test_create_chip_accepts_int_float_bool(self):
        from webstudio.ui.editor.actions import create_chip

        for value in (3, 1.5, True, False):
            label = create_chip(value, "number")
            self.assertEqual(label.get_label(), str(value))

    def test_numeric_action_rows_build(self):
        from webstudio.ui.editor.actions import populate_action_level

        actions = [
            {"name": "Wait", "seconds": 1.5},
            {"name": "Repeat_Loop", "count": 3, "children": []},
            {"name": "Switch_Tab", "index": 2},
            {"name": "Wait_for_Element_Visible", "timeout": 10},
        ]
        window = _make_window()
        from gi.repository import Gtk

        container = Gtk.Box()
        populate_action_level(window, actions, container, level=0)
        self.assertIsNotNone(container.get_first_child())


@require_gtk
class ListBoxRowRemovalTest(unittest.TestCase):
    def _build(self):
        from gi.repository import Gtk
        from webstudio.ui.editor.actions import populate_action_level

        window = _make_window()
        window.actions = [
            {"name": "Wait", "seconds": 1, "id": "first"},
            {"name": "Wait", "seconds": 2, "id": "second"},
        ]
        window.action_row_widgets = {}
        window.action_row_labels = {}
        container = Gtk.ListBox()
        populate_action_level(window, window.actions, container, level=0)
        return window, container

    def test_delete_top_level_row_removes_wrapped_list_box_row(self):
        from gi.repository import Gtk

        window, container = self._build()
        first = window.actions[0]
        wrapper = window.action_row_widgets[id(first)][0]
        self.assertIsInstance(wrapper.get_parent().get_parent(), Gtk.ListBox)

        self.assertTrue(window._remove_action_row(first))

        remaining = container.get_first_child()
        self.assertIsNotNone(remaining)
        self.assertIsNone(remaining.get_next_sibling())
        self.assertNotIn(id(first), window.action_row_widgets)

    def test_refresh_top_level_row_replaces_its_wrapper(self):
        window, container = self._build()
        first = window.actions[0]
        old_wrapper = window.action_row_widgets[id(first)][0]
        window.actions[0]["seconds"] = 9

        self.assertTrue(window._refresh_action_row(first))

        self.assertIsNone(old_wrapper.get_parent())
        self.assertIsNot(window.action_row_widgets[id(first)][0], old_wrapper)
        self.assertIsNotNone(container.get_first_child())
        self.assertIsNotNone(container.get_first_child().get_next_sibling())

    def test_delete_action_restores_the_scroll_anchor(self):
        window, container = self._build()

        class Stack:
            def set_visible_child_name(self, _name):
                pass

        calls = []
        window.list_box = container
        window.main_stack = Stack()
        window.undo_stack = []
        window.push_undo_state = lambda: None
        window.save_app_state = lambda: None
        window.refuse_edit = lambda: False
        window._capture_action_scroll_anchor = (
            lambda: calls.append("capture") or "anchor")
        window._restore_action_scroll_anchor = (
            lambda anchor: calls.append(anchor))

        from webstudio.ui.panels.actions import ActionPanelMixin

        ActionPanelMixin.delete_action(
            window, window.actions, window.actions[0])

        self.assertEqual(calls, ["capture", "anchor"])


@require_gtk
class RunningHighlightTest(unittest.TestCase):
    def _build(self):
        from gi.repository import Gtk
        from webstudio.ui.editor.actions import populate_action_level

        window = _make_window()
        window.action_row_widgets = {}
        window.action_row_labels = {}
        actions = [{"name": "Wait", "seconds": 1, "id": "first"},
                   {"name": "Wait", "seconds": 2, "id": "second"}]
        window.actions = actions
        container = Gtk.Box()
        populate_action_level(window, actions, container, level=0)
        return window, actions, container

    def test_previous_running_row_cleared(self):
        window, actions, _container = self._build()
        first, second = actions

        window.current_running_action = first
        wrapper, row_box, title, base = window.action_row_widgets[id(first)]
        row_box.add_css_class("running-action")
        window.current_running_widget = row_box

        # Simulate a mapped row for the next action.
        real_entry = window.action_row_widgets[id(second)]
        window.action_row_widgets[id(second)] = (
            _FakeWrapper(True), *real_entry[1:])
        window.current_running_action = second
        window._highlight_action_row(second)

        self.assertFalse(row_box.has_css_class("running-action"))
        self.assertFalse(row_box._ws_running_icon.get_visible())
        second_row = window.action_row_widgets[id(second)][1]
        self.assertTrue(second_row.has_css_class("running-action"))
        self.assertTrue(second_row._ws_running_icon.get_visible())

    def test_deep_copied_run_action_finds_the_live_row(self):
        window, actions, _container = self._build()
        second = actions[1]
        run_copy = copy.deepcopy(second)

        real_entry = window.action_row_widgets[id(second)]
        window.action_row_widgets[id(second)] = (
            _FakeWrapper(True), *real_entry[1:])
        window.current_running_action = run_copy

        self.assertIs(window._live_action(run_copy), second)
        self.assertTrue(window._highlight_action_row(run_copy))
        self.assertTrue(
            window.action_row_widgets[id(second)][1].has_css_class(
                "running-action"))

    def test_row_matches_running_action_by_id_when_it_is_a_copy(self):
        from gi.repository import Gtk
        from webstudio.ui.editor.actions import populate_action_level

        window, actions, _container = self._build()
        window.current_running_action = copy.deepcopy(actions[0])
        window.action_row_widgets = {}
        container = Gtk.Box()
        populate_action_level(window, [actions[0]], container, level=0)

        row_box = window.action_row_widgets[id(actions[0])][1]
        self.assertTrue(row_box.has_css_class("running-action"))
        self.assertTrue(row_box._ws_running_icon.get_visible())

    def test_highlight_cleared_on_run_end(self):
        window, actions, _container = self._build()
        first = actions[0]
        window.current_running_action = first
        row_box = window.action_row_widgets[id(first)][1]
        row_box.add_css_class("running-action")
        row_box._ws_running_icon.set_visible(True)

        window.clear_running_highlight()

        for _wrapper, row_box, _title, _base in (
                window.action_row_widgets.values()):
            self.assertFalse(row_box.has_css_class("running-action"))
            self.assertFalse(row_box._ws_running_icon.get_visible())


if __name__ == "__main__":
    unittest.main()
