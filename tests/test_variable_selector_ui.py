# -*- coding: utf-8 -*-
"""The variable picker shares the sidebar's nested variable browser."""

import unittest
from pathlib import Path

from tests.support import require_gtk

PACKAGE_ROOT = Path(__file__).resolve().parents[1] / "webstudio"


class VariableSelectorSharedCodeTest(unittest.TestCase):
    def setUp(self):
        self.selector_source = (
            PACKAGE_ROOT / "actions" / "ui" / "variable_selector.py"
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
        self.assertIn("if not select_mode:", self.tree_source)
        self.assertIn("if not run_mode:", self.tree_source)


@require_gtk
class VariableSelectorTreeTest(unittest.TestCase):
    def setUp(self):
        from gi.repository import Adw

        from tests.support import FakeParentWindow
        from webstudio.actions.ui.variable_selector import (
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


if __name__ == "__main__":
    unittest.main()
