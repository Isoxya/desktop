# -*- coding: utf-8 -*-
"""UX-21: insert an action above or below another row."""

import unittest

from tests.support import require_gtk
from webstudio.command_engine.handlers.actions import add_action


class _Target:
    def __init__(self, actions):
        self.actions = actions
        self.variables = {}
        self.subflows = []
        self.webdriver_config = {}
        self.undo_steps = 0
        self.changed = 0

    def edits_locked(self):
        return False

    def push_undo_state(self):
        self.undo_steps += 1

    def command_changed(self, variables=False):
        self.changed += 1


class AddWithoutSettingsTest(unittest.TestCase):
    def test_required_settings_may_be_missing_when_adding(self):
        target = _Target([])
        add_action(target, "Set_Variable")
        self.assertEqual(len(target.actions), 1)
        self.assertEqual(target.actions[0]["name"], "Set_Variable")
        self.assertNotIn("assignment", target.actions[0])

    def test_blank_required_setting_does_not_block_the_dialog(self):
        target = _Target([])
        add_action(target, r"Prompt_AI\prompt=", context={})
        self.assertEqual(len(target.actions), 1)
        self.assertEqual(target.actions[0]["name"], "Prompt_AI")

    def test_blank_required_setting_does_not_block_editing(self):
        target = _Target([{"id": "a1", "name": "String_Operation",
                           "text": "hello"}])
        from webstudio.command_engine.handlers.actions import edit_action
        edit_action(target, r"a1\text=", context={})
        self.assertEqual(target.actions[0]["text"], "")


class InsertIndexCommandTest(unittest.TestCase):
    def test_add_above_inserts_at_index(self):
        existing = {"name": "Wait", "id": "a"}
        target = _Target([existing])
        context = {"target_list": target.actions, "insert_index": 0}

        add_action(target, "Wait", context=context)

        self.assertEqual(len(target.actions), 2)
        self.assertEqual(target.actions[1], existing)

    def test_add_below_inserts_at_index(self):
        existing = {"name": "Wait", "id": "a"}
        target = _Target([existing])
        context = {"target_list": target.actions, "insert_index": 1}

        add_action(target, "Wait", context=context)

        self.assertIs(target.actions[0], existing)
        self.assertEqual(target.actions[1]["name"], "Wait")
        self.assertIsNot(target.actions[1], existing)

    def test_add_inside_block_still_works(self):
        children = []
        block = {"name": "Repeat_Loop", "id": "b", "children": children}
        target = _Target([block])
        context = {"target_list": children}

        add_action(target, "Wait", context=context)

        self.assertEqual(len(children), 1)
        self.assertEqual(children[0]["name"], "Wait")

    def test_insert_index_is_clamped(self):
        target = _Target([])
        add_action(target, "Wait",
                   context={"target_list": target.actions,
                            "insert_index": 99})
        add_action(target, "Wait",
                   context={"target_list": target.actions,
                            "insert_index": -5})

        self.assertEqual(len(target.actions), 2)


@require_gtk
class ActionRowButtonsTest(unittest.TestCase):
    def test_action_row_has_add_above_below(self):
        from gi.repository import Gtk

        from tests.test_editor_regressions import _make_window
        from webstudio.ui.editor.actions import populate_action_level

        window = _make_window()
        window.action_row_widgets = {}
        window.action_row_labels = {}
        action = {"name": "Wait", "seconds": 1}
        container = Gtk.Box()
        populate_action_level(window, [action], container, level=0)

        # The row's controls live in its "More Action Controls" menu, which
        # is filled when it is about to show.
        menu_btn = self._find_menu_button(container)
        self.assertIsInstance(menu_btn, Gtk.MenuButton)
        labels = self._menu_item_labels(menu_btn.get_popover())
        self.assertIn("Add Action Above", labels)
        self.assertIn("Add Action Below", labels)

    def test_hover_controls_use_action_menu(self):
        from gi.repository import Gtk

        from tests.test_editor_regressions import _make_window
        from webstudio.ui.editor.actions import populate_action_level

        window = _make_window()
        window.action_row_widgets = {}
        window.action_row_labels = {}
        actions = [{"name": "Wait", "seconds": 1, "id": "row-1"}]
        window.actions = actions
        container = Gtk.Box()
        populate_action_level(window, actions, container, level=0)

        menu_btn = self._find_menu_button(container)
        self.assertIsInstance(menu_btn, Gtk.MenuButton)
        self.assertEqual(menu_btn.get_tooltip_text(), "More Action Controls")
        self.assertIsNotNone(menu_btn.get_popover())

        labels = self._menu_item_labels(menu_btn.get_popover())
        self.assertEqual(labels, [
            "Add Action Above", "Add Action Below",
            "Copy Action", "Paste Action", "Extract to Subflow\u2026",
            "Pop Out of Execution Order",
        ])

        delete_btn = self._find_button(container, "Delete Action")
        self.assertIsInstance(delete_btn, Gtk.Button)
        self.assertNotIn(delete_btn, self._menu_buttons(menu_btn.get_popover()))

    def test_row_menus_are_built_only_when_opened(self):
        from gi.repository import Gtk

        from tests.test_editor_regressions import _make_window
        from webstudio.ui.editor.actions import populate_action_level

        window = _make_window()
        window.action_row_widgets = {}
        window.action_row_labels = {}
        actions = [{"name": "Wait", "seconds": 1, "id": "row-1"}]
        window.actions = actions
        container = Gtk.Box()
        populate_action_level(window, actions, container, level=0)

        menu_btn = self._find_menu_button(container)
        popover = menu_btn.get_popover()
        self.assertIsNone(popover.get_child().get_first_child())
        menu_btn.fill_menu()
        menu_btn.fill_menu()
        self.assertEqual(len(self._menu_buttons(popover)), 6)

    def test_menu_actions_target_their_own_row(self):
        from gi.repository import Gtk

        from tests.test_editor_regressions import _make_window
        from webstudio.ui.editor.actions import populate_action_level

        window = _make_window()
        window.action_row_widgets = {}
        window.action_row_labels = {}
        first = {"name": "Wait", "seconds": 1, "id": "first"}
        second = {"name": "Repeat_Loop", "count": 2, "id": "second",
                  "children": []}
        actions = [first, second]
        window.actions = actions
        container = Gtk.Box()
        populate_action_level(window, actions, container, level=0)

        calls = []
        window.delete_action = lambda lst, obj: calls.append(("delete", lst, obj))
        window.add_action_above = (
            lambda lst, obj: calls.append(("above", lst, obj)))
        window.add_action_below = (
            lambda lst, obj: calls.append(("below", lst, obj)))
        window.run_edit_command = (
            lambda line, context=None: calls.append(("command", line, context)))

        second_wrapper = window.action_row_widgets[id(second)][0]
        menu_btn = self._find_menu_button(second_wrapper)
        # Simulate another row having been focused before the menu is used.
        window.last_focused_action = first

        self._menu_button(menu_btn.get_popover(), "Copy Action").emit("clicked")
        self.assertEqual(calls[-1][1], "edit\\copy_to_clipboard\\second")
        self.assertIs(window.last_focused_action, second)

        self._menu_button(menu_btn.get_popover(), "Paste Action").emit("clicked")
        _kind, line, context = calls[-1]
        self.assertEqual(line, "edit\\paste")
        self.assertIs(context["target_list"], second["children"])
        self.assertIs(context["expand"], second)
        self.assertIs(window.last_focused_action, second)

        self._menu_button(menu_btn.get_popover(), "Add Action Above").emit("clicked")
        self.assertEqual(calls[-1][0], "above")
        self.assertIs(calls[-1][2], second)

        self._menu_button(menu_btn.get_popover(), "Add Action Below").emit("clicked")
        self.assertEqual(calls[-1][0], "below")
        self.assertIs(calls[-1][2], second)

        self._menu_button(
            menu_btn.get_popover(), "Pop Out of Execution Order").emit(
                "clicked")
        self.assertEqual(calls[-1][0], "command")
        self.assertEqual(calls[-1][1], "actions\\pop\\second")
        self.assertIs(window.last_focused_action, second)

        delete_btn = self._find_button(second_wrapper, "Delete Action")
        delete_btn.emit("clicked")
        self.assertEqual(calls[-1][0], "delete")
        self.assertIs(calls[-1][1], actions)
        self.assertIs(calls[-1][2], second)

    def test_every_row_of_a_list_has_its_own_full_menu(self):
        """A row's menu is built when opened, from that row's own values:
        the first rows of a list must not come up empty or act on the last
        row."""
        from gi.repository import Gtk

        from tests.test_editor_regressions import _make_window
        from webstudio.ui.editor.actions import populate_action_level

        window = _make_window()
        window.action_row_widgets = {}
        window.action_row_labels = {}
        actions = [{"name": "Wait", "seconds": n, "id": f"row-{n}"}
                   for n in range(1, 4)]
        window.actions = actions
        container = Gtk.Box()
        populate_action_level(window, actions, container, level=0)
        calls = []
        window.run_edit_command = (
            lambda line, context=None: calls.append(line))
        for action in actions:
            wrapper = window.action_row_widgets[id(action)][0]
            menu_btn = self._find_menu_button(wrapper)
            labels = self._menu_item_labels(menu_btn.get_popover())
            self.assertEqual(len(labels), 6, action["id"])
            self._menu_button(menu_btn.get_popover(),
                              "Copy Action").emit("clicked")
            self.assertEqual(
                calls[-1], "edit\\copy_to_clipboard\\" + action["id"])

    def test_add_below_remembers_scroll_before_opening_chooser(self):
        from unittest.mock import patch

        from webstudio.app.scroll_anchor import ScrollAnchor
        from webstudio.ui.panels import actions as actions_module

        anchor = ScrollAnchor("row", -4.0, 120.0)

        class FakeDialog:
            def __init__(self, parent, on_action_selected):
                self.presented = False

            def present(self):
                self.presented = True

        class Host(actions_module.ActionPanelMixin):
            is_running = False

            def refuse_edit(self):
                return False

            def _capture_action_scroll_anchor(self):
                return anchor

            def _restore_action_scroll_anchor(self, value):
                self.restored = value

        actions = [{"name": "Wait", "id": "row"}]
        host = Host()
        host.actions = actions
        with patch.object(actions_module, "AddActionDialog", FakeDialog):
            host.add_action_below(actions, actions[0])

        self.assertEqual(host.active_insert_index, 1)
        self.assertIs(host._pending_add_scroll_anchor, anchor)
        self.assertIs(host.restored, anchor)

    def test_hovering_a_row_only_reveals_its_own_controls(self):
        from gi.repository import Gtk

        from tests.test_editor_regressions import _make_window
        from webstudio.ui.editor.actions import populate_action_level

        window = _make_window()
        window.action_row_widgets = {}
        window.action_row_labels = {}
        first = {"name": "Wait", "seconds": 1, "id": "first"}
        second = {"name": "Wait", "seconds": 2, "id": "second"}
        actions = [first, second]
        window.actions = actions
        container = Gtk.Box()
        populate_action_level(window, actions, container, level=0)

        first_wrapper, first_row_box, _title, _base = (
            window.action_row_widgets[id(first)])
        second_wrapper = window.action_row_widgets[id(second)][0]
        first_revealer = self._find_widget(first_wrapper, Gtk.Revealer)
        second_revealer = self._find_widget(second_wrapper, Gtk.Revealer)
        motion = next(
            controller for controller in first_row_box.observe_controllers()
            if isinstance(controller, Gtk.EventControllerMotion))

        motion.emit("enter", 0.0, 0.0)
        self.assertTrue(first_revealer.get_reveal_child())
        self.assertFalse(second_revealer.get_reveal_child())

        motion.emit("leave")
        self.assertFalse(first_revealer.get_reveal_child())

    @classmethod
    def _find_widget(cls, root, widget_type):
        stack = [root]
        while stack:
            widget = stack.pop()
            if isinstance(widget, widget_type):
                return widget
            child = widget.get_first_child()
            while child is not None:
                stack.append(child)
                child = child.get_next_sibling()
        return None

    @classmethod
    def _find_menu_button(cls, root):
        from gi.repository import Gtk

        stack = [root]
        while stack:
            widget = stack.pop()
            if (isinstance(widget, Gtk.MenuButton)
                    and widget.get_tooltip_text() == "More Action Controls"):
                return widget
            child = widget.get_first_child()
            while child is not None:
                stack.append(child)
                child = child.get_next_sibling()
        return None

    @classmethod
    def _find_button(cls, root, tooltip):
        from gi.repository import Gtk

        stack = [root]
        while stack:
            widget = stack.pop()
            if (isinstance(widget, Gtk.Button)
                    and widget.get_tooltip_text() == tooltip):
                return widget
            child = widget.get_first_child()
            while child is not None:
                stack.append(child)
                child = child.get_next_sibling()
        return None

    @staticmethod
    def _menu_buttons(popover):
        from gi.repository import Gtk

        buttons = []
        # The menu is filled the first time it is about to show.
        fill = getattr(popover.get_parent(), "fill_menu", None)
        if fill is not None:
            fill()
        child = popover.get_child().get_first_child()
        while child is not None:
            if isinstance(child, Gtk.Button):
                buttons.append(child)
            child = child.get_next_sibling()
        return buttons

    @classmethod
    def _menu_item_labels(cls, popover):
        return [cls._button_label(button)
                for button in cls._menu_buttons(popover)]

    @classmethod
    def _menu_button(cls, popover, label):
        for button in cls._menu_buttons(popover):
            if cls._button_label(button) == label:
                return button
        return None

    @staticmethod
    def _button_label(button):
        from gi.repository import Gtk

        stack = [button]
        while stack:
            widget = stack.pop()
            if isinstance(widget, Gtk.Label):
                return widget.get_text()
            child = widget.get_first_child()
            while child is not None:
                stack.append(child)
                child = child.get_next_sibling()
        return None


if __name__ == "__main__":
    unittest.main()
