# -*- coding: utf-8 -*-
"""The project library add flow and its panel placement."""

import unittest
from pathlib import Path
from unittest.mock import patch

from tests.support import require_gtk

PACKAGE_ROOT = Path(__file__).resolve().parents[2] / "isoxya"


class VariableAddUiSourceTest(unittest.TestCase):
    def setUp(self):
        self.panel_source = (
            PACKAGE_ROOT / "ui" / "panels" / "variables.py"
        ).read_text(encoding="utf-8")
        self.dialog_source = (
            PACKAGE_ROOT / "ui" / "editor" / "dialogs" / "variable_dialog.py"
        ).read_text(encoding="utf-8")
        self.selector_source = (
            PACKAGE_ROOT / "ui" / "editor" / "dialogs" / "variable_selector.py"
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
            'self.add_var_btn = Gtk.Button(icon_name=Icon.ADD)',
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

    def test_picker_preselects_the_fields_accepted_variable_type(self):
        self.assertIn(
            "var_type_idx=variable_module.menu_index_for_types(",
            self.selector_source)
        self.assertIn("self.allowed_types", self.selector_source)

    def test_promote_opens_the_variable_dialog(self):
        graph_source = (
            PACKAGE_ROOT / "ui" / "graph" / "interaction.py"
        ).read_text(encoding="utf-8")
        start = graph_source.index("def _promote_transient_token")
        end = graph_source.index("    # -- wiring", start)
        block = graph_source[start:end]
        self.assertIn('getattr(self.host, "promote_transient"', block)
        self.assertNotIn("open_command_palette", block)
        self.assertIn("promote=True", self.panel_source)
        self.assertIn("promote=False", self.dialog_source)


@require_gtk
class PromoteVariableDialogTest(unittest.TestCase):
    def setUp(self):
        from isoxya.ui.editor.dialogs.variable_dialog import (
            AddOrEditVariableDialog,
        )
        from isoxya.variables import menu_index

        self.saved = []
        self.dialog = AddOrEditVariableDialog(
            None,
            menu_index("list"),
            var_name="__value_1",
            on_saved=lambda old, new, value: self.saved.append(
                (old, new, value)),
            promote=True,
        )
        self.addCleanup(self.dialog.destroy)

    def test_promote_dialog_only_asks_for_a_name(self):
        self.assertEqual(
            self.dialog.get_title(), "Promote Transient Value")
        self.assertIsNone(self.dialog.type_dropdown)
        self.assertIsNone(self.dialog.val_entry)
        self.assertEqual(self.dialog.name_entry.get_text(), "__value_1")

    def test_promote_dialog_reports_the_new_name(self):
        self.dialog.name_entry.set_text("meaningful")
        self.dialog.on_save_clicked(None)
        self.assertEqual(
            self.saved, [("__value_1", "meaningful", None)])


@require_gtk
class PromoteTransientPanelTest(unittest.TestCase):
    def test_panel_promotes_through_the_variable_dialog(self):
        from isoxya.command_engine.builders import (
            variable_promote_command,
        )
        from isoxya.ui.panels.variables import VariablePanelMixin
        from isoxya.variables import registry as variable_registry

        class Panel(VariablePanelMixin):
            def __init__(self):
                self.variables = {"list": []}
                self.variable_meta = [
                    variable_registry.Variable(
                        "__value_1", kind=variable_registry.TRANSIENT,
                        type="list"),
                    variable_registry.Variable("list", type="list"),
                ]
                self.is_running = False
                self.commands = []

            def refuse_edit(self):
                return False

            def run_variable_command(self, line):
                self.commands.append(line)
                return True

        created = []

        class Dialog:
            def __init__(self, *args, **kwargs):
                self.args = args
                self.kwargs = kwargs
                created.append(self)

            def present(self):
                self.presented = True

        panel = Panel()
        with patch(
                "isoxya.ui.panels.variables.AddOrEditVariableDialog",
                Dialog):
            panel.promote_transient("@__value_1")

        self.assertEqual(len(created), 1)
        dialog = created[0]
        self.assertTrue(dialog.kwargs["promote"])
        self.assertEqual(dialog.kwargs["var_name"], "__value_1")
        self.assertTrue(dialog.presented)
        self.assertFalse(dialog.kwargs["name_exists"]("__value_1"))
        self.assertTrue(dialog.kwargs["name_exists"]("list"))

        dialog.kwargs["on_saved"]("__value_1", "meaningful", None)
        self.assertEqual(
            panel.commands,
            [variable_promote_command("__value_1", "meaningful")])


@require_gtk
class VariableAddButtonStateTest(unittest.TestCase):
    def setUp(self):
        from gi.repository import Adw, Gtk

        from isoxya.ui.panels.variables import VariablePanelMixin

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
