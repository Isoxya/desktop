# -*- coding: utf-8 -*-
"""The variable picker shares the sidebar's nested variable browser."""

import unittest
from pathlib import Path

from tests.support import require_gtk

PACKAGE_ROOT = Path(__file__).resolve().parents[2] / "isoxya"


class VariableSelectorSharedCodeTest(unittest.TestCase):
    def setUp(self):
        self.selector_source = (
            PACKAGE_ROOT / "ui" / "editor" / "dialogs" / "variable_selector.py"
        ).read_text(encoding="utf-8")
        self.tree_source = (
            PACKAGE_ROOT / "ui" / "editor" / "variables.py"
        ).read_text(encoding="utf-8")

    def test_picker_uses_the_sidebar_content_widget(self):
        self.assertIn("VariablePanelMixin", self.selector_source)
        self.assertIn(
            "create_variables_content_widget", self.selector_source)
        self.assertIn("variable_select_mode = True", self.selector_source)
        self.assertNotIn("populate_list", self.selector_source)
        self.assertNotIn("_plain_row", self.selector_source)
        self.assertNotIn("variable_module.walk", self.selector_source)

    def test_picker_keeps_the_sidebar_nested_tree(self):
        self.assertIn("variable_select_mode", self.tree_source)
        self.assertIn("variable_top_level_only", self.tree_source)
        self.assertIn("configure_variable_row", self.tree_source)
        self.assertIn("revealer", self.tree_source)
        self.assertIn("toggle_var_collapse", self.tree_source)

    def test_select_mode_hides_editing_controls(self):
        self.assertIn("not select_mode", self.tree_source)
        self.assertIn("if not run_mode:", self.tree_source)


@require_gtk
class VariableSelectorTreeTest(unittest.TestCase):
    def setUp(self):
        from gi.repository import Adw

        from tests.support import FakeParentWindow
        from isoxya.ui.editor.dialogs.variable_selector import (
            VariableSelectorPopup,
        )

        self.parent = Adw.Window()
        self.parent.parent_window = FakeParentWindow(
            variables={
                "folder": {"child": "nested value"},
                "top_level": "plain value",
            })
        self.popup = VariableSelectorPopup(
            self.parent,
            allowed_types=None,
            on_variable_selected=lambda _name: None,
            on_variable_created=lambda _name, _value: None,
        )
        self.addCleanup(self.parent.destroy)
        self.addCleanup(self.popup.destroy)

    def _descendants(self, widget):
        child = widget.get_first_child()
        while child is not None:
            yield child
            yield from self._descendants(child)
            child = child.get_next_sibling()

    def _row(self, title):
        from gi.repository import Adw

        for widget in self._descendants(self.popup.var_list_box):
            if isinstance(widget, Adw.ActionRow) and widget.get_title() == title:
                return widget
        self.fail(f"no variable row titled {title!r}")

    def _row_buttons(self, row):
        from gi.repository import Gtk

        return [
            widget for widget in self._descendants(row)
            if isinstance(widget, Gtk.Button)
        ]

    def test_top_level_rows_are_collapsible(self):
        self.assertIn("folder", self.popup.collapsed_vars)
        folder = self._row("folder")
        collapse = next(
            button for button in self._row_buttons(folder)
            if button.get_icon_name() == "pan-end-symbolic")
        collapse.emit("clicked")
        self.assertNotIn("folder", self.popup.collapsed_vars)
        self._row("child")

    def test_selection_mode_has_no_edit_or_delete_controls(self):
        for title in ("folder", "top_level"):
            row = self._row(title)
            tooltips = {
                button.get_tooltip_text()
                for button in self._row_buttons(row)
            }
            self.assertNotIn("Delete variable", tooltips)
            self.assertNotIn("Add child item", tooltips)

    def test_only_top_level_entries_are_raised_cards(self):
        folder = self._row("folder")
        collapse = next(
            button for button in self._row_buttons(folder)
            if button.get_icon_name() == "pan-end-symbolic")
        collapse.emit("clicked")
        child = self._row("child")
        folder_card = folder.get_parent()
        self.assertTrue(folder_card.has_css_class("library-card"))
        self.assertIn(child, list(self._descendants(folder_card)))
        self.assertFalse(child.get_parent().has_css_class("library-card"))


@require_gtk
class VariableDropDeliveryTest(unittest.TestCase):
    def test_drop_in_the_lower_half_of_a_row_sends_move_under(self):
        import time

        from gi.repository import Adw, GLib, Gtk

        from isoxya.ui.editor.variables import (
            install_variable_list_drop, register_variable_drop,
            variable_entry,
        )

        calls = []
        row = Adw.ActionRow(title="target")
        entry = variable_entry(card=True)
        entry.append(row)
        outer = Gtk.ListBox()
        outer.set_vexpand(True)
        outer.append(entry)
        register_variable_drop(
            outer, row,
            lambda value, place: calls.append((value, place)) or True)
        install_variable_list_drop(outer)

        window = Gtk.Window()
        window.set_default_size(300, 160)
        window.set_child(outer)
        window.present()
        self.addCleanup(window.destroy)
        context = GLib.MainContext.default()
        end = time.monotonic() + 0.2
        while time.monotonic() < end:
            while context.pending():
                context.iteration(False)
            time.sleep(0.003)

        ok, rect = row.compute_bounds(outer)
        self.assertTrue(ok)
        target = next(
            controller for controller in outer.observe_controllers()
            if isinstance(controller, Gtk.DropTarget))
        self.assertTrue(target.emit(
            "drop", '["a"]', 0.0,
            float(rect.origin.y + rect.size.height * 0.75)))
        self.assertEqual(calls, [('["a"]', "under")])

    def test_drop_in_the_blank_space_after_the_last_row_sends_move_under(self):
        import time

        from gi.repository import Adw, GLib, Gtk

        from isoxya.ui.editor.variables import (
            install_variable_list_drop, register_variable_drop,
            variable_entry,
        )

        calls = []
        outer = Gtk.ListBox()
        outer.set_vexpand(True)
        rows = []
        for name in ("one", "two"):
            row = Adw.ActionRow(title=name)
            entry = variable_entry(card=True)
            entry.append(row)
            outer.append(entry)
            rows.append(row)

            def handler(value, place, at=name):
                calls.append((at, value, place))
                return True

            register_variable_drop(outer, row, handler)
        install_variable_list_drop(outer)

        window = Gtk.Window()
        window.set_default_size(300, 300)
        window.set_child(outer)
        window.present()
        self.addCleanup(window.destroy)
        context = GLib.MainContext.default()
        end = time.monotonic() + 0.2
        while time.monotonic() < end:
            while context.pending():
                context.iteration(False)
            time.sleep(0.003)

        ok, rect = rows[-1].compute_bounds(outer)
        self.assertTrue(ok)
        target = next(
            controller for controller in outer.observe_controllers()
            if isinstance(controller, Gtk.DropTarget))
        self.assertTrue(target.emit(
            "drop", '["a"]', 0.0, float(rect.origin.y + rect.size.height + 24)))
        self.assertEqual(calls, [("two", '["a"]', "under")])


if __name__ == "__main__":
    unittest.main()
