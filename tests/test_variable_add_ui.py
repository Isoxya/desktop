# -*- coding: utf-8 -*-
"""The project library add flow and its panel placement."""

import unittest
from pathlib import Path

from tests.support import require_gtk

PACKAGE_ROOT = Path(__file__).resolve().parents[1] / "webstudio"


class VariableAddUiSourceTest(unittest.TestCase):
    def setUp(self):
        self.panel_source = (
            PACKAGE_ROOT / "ui" / "panels" / "variables.py"
        ).read_text(encoding="utf-8")
        self.dialog_source = (
            PACKAGE_ROOT / "actions" / "ui" / "variable_dialog.py"
        ).read_text(encoding="utf-8")
        self.selector_source = (
            PACKAGE_ROOT / "actions" / "ui" / "variable_selector.py"
        ).read_text(encoding="utf-8")
        self.sidebar_source = (
            PACKAGE_ROOT / "ui" / "shell" / "sidebar.py"
        ).read_text(encoding="utf-8")
        self.build_source = (
            PACKAGE_ROOT / "ui" / "shell" / "build.py"
        ).read_text(encoding="utf-8")

    def test_sidebar_add_button_sits_after_the_list_rows(self):
        self.assertNotIn("var_type_dropdown", self.panel_source)
        self.assertIn(
            'self.add_var_btn = Gtk.Button('
            'icon_name="list-add-symbolic")',
            self.panel_source)
        self.assertIn(
            "var_list_wrapper.append(self.var_list_box)",
            self.panel_source)
        self.assertIn(
            "var_list_wrapper.append(self.add_var_btn)",
            self.panel_source)
        self.assertNotIn(
            "side_content.append(self.add_var_btn)", self.panel_source)
        self.assertLess(
            self.panel_source.index(
                "var_list_wrapper.append(self.var_list_box)"),
            self.panel_source.index(
                "var_list_wrapper.append(self.add_var_btn)"))

    def test_empty_state_keeps_a_labelled_add_button(self):
        self.assertIn("self.empty_add_label", self.panel_source)
        self.assertIn("self.empty_add_var_btn", self.panel_source)
        self.assertIn(
            "self.var_empty_box.append(self.empty_add_var_btn)",
            self.panel_source)
        self.assertIn(
            "self.empty_add_label.set_visible(not bool(source_vars))",
            self.panel_source)

    def test_panel_is_named_project_library(self):
        # The header holds the Library | Subflows switcher; the panel's name
        # is on its window when detached and on the button that shows it.
        self.assertIn("set_title_widget(self.library_switcher)",
                      self.panel_source)
        self.assertIn(
            'set_title("Project Library")', self.sidebar_source)
        self.assertIn("set_title_widget(self.library_switcher)",
                      self.sidebar_source)
        self.assertIn(
            '"Show or Hide the Project Library"', self.build_source)

    def test_sidebar_add_opens_the_type_choosing_dialog(self):
        self.assertIn("allow_type_change=True", self.panel_source)
        self.assertIn("on_saved_type=on_var_saved", self.panel_source)

    def test_dialog_swaps_the_form_when_the_type_changes(self):
        self.assertIn("allow_type_change", self.dialog_source)
        self.assertIn("self.type_dropdown", self.dialog_source)
        self.assertIn("_on_type_selected", self.dialog_source)
        self.assertIn("_reset_type_form", self.dialog_source)
        self.assertIn("_build_type_form", self.dialog_source)

    def test_picker_uses_the_same_type_choosing_dialog(self):
        self.assertNotIn("var_type_dropdown", self.selector_source)
        self.assertIn("allow_type_change=True", self.selector_source)
        self.assertIn("on_saved_type=on_saved", self.selector_source)


@require_gtk
class VariableAddButtonStateTest(unittest.TestCase):
    def setUp(self):
        from gi.repository import Adw, Gtk

        from webstudio.ui.panels.variables import VariablePanelMixin

        class Panel(VariablePanelMixin):
            pass

        self.panel = Panel()
        self.panel.var_list_box = Gtk.ListBox()
        self.panel.var_stack = Gtk.Stack()
        self.panel.var_empty_page = Adw.StatusPage()
        self.panel.var_empty_box = Gtk.Box()
        self.panel.empty_add_label = Gtk.Label(label="Add Variable")
        self.panel.empty_add_var_btn = Gtk.Button()
        self.panel.var_empty_box.append(self.panel.empty_add_var_btn)
        self.panel.var_stack.add_named(self.panel.var_empty_box, "empty")
        self.panel.var_stack.add_named(Gtk.Box(), "list")
        self.panel.var_filter_text = ""
        self.panel.variable_drop_enabled = True

    def test_text_is_hidden_once_the_project_has_variables(self):
        from gi.repository import Gtk

        self.panel.var_list_box.append(Gtk.Label(label="row"))
        self.panel._sync_var_empty_state({"name": "value"})

        self.assertFalse(self.panel.empty_add_label.get_visible())
        self.assertEqual(
            self.panel.var_stack.get_visible_child_name(), "list")

    def test_text_is_visible_for_an_empty_project(self):
        self.panel._sync_var_empty_state({})

        self.assertTrue(self.panel.empty_add_label.get_visible())
        self.assertEqual(
            self.panel.var_stack.get_visible_child_name(), "empty")


if __name__ == "__main__":
    unittest.main()
