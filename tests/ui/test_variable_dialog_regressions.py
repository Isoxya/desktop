# -*- coding: utf-8 -*-
"""UX-12: file variable editor previews content and replaces the file."""

import unittest
from pathlib import Path

from tests.support import require_gtk


class FilePickerHelperTest(unittest.TestCase):
    def test_file_variable_replace_uses_portal_helper(self):
        source = (
            Path(__file__).resolve().parents[2]
            / "isoxya" / "ui" / "editor" / "dialogs" / "variable_dialog.py"
        ).read_text(encoding="utf-8")
        self.assertIn("file_dialogs.open_file", source)
        self.assertNotIn("Gtk.FileDialog", source)
        self.assertNotIn("Gtk.FileChooserNative", source)


@require_gtk
class FileVariableDialogTest(unittest.TestCase):
    def setUp(self):
        from isoxya.ui.editor.dialogs.variable_dialog import (
            AddOrEditVariableDialog,
        )
        from isoxya.variables import FileValue, menu_index

        self.value = FileValue.from_text("notes.txt", "hello from a text file")
        self.dialog = AddOrEditVariableDialog(
            None, menu_index("file"), "notes", self.value)
        self.addCleanup(self.dialog.destroy)

    def _descendants(self, widget):
        child = widget.get_first_child()
        while child is not None:
            yield child
            yield from self._descendants(child)
            child = child.get_next_sibling()

    def _labels(self):
        from gi.repository import Gtk

        return [
            widget for widget in self._descendants(self.dialog)
            if isinstance(widget, Gtk.Label)
        ]

    def test_file_variable_shows_preview(self):
        text = "\n".join(label.get_text() for label in self._labels())
        self.assertIn("hello from a text file", text)
        self.assertIn("notes.txt", text)
        self.assertIn("text/plain", text)

    def test_file_variable_has_replace_button(self):
        self.assertEqual(
            self.dialog.replace_file_btn.get_label(), "Load another file…")

    def test_file_variable_has_no_path_entry(self):
        from gi.repository import Gtk

        entries = [
            widget for widget in self._descendants(self.dialog)
            if isinstance(widget, Gtk.Entry)
        ]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].get_text(), "notes")


@require_gtk
class VariableTypeSelectionDialogTest(unittest.TestCase):
    def setUp(self):
        from isoxya.ui.editor.dialogs.variable_dialog import (
            AddOrEditVariableDialog,
        )

        self.dialog = AddOrEditVariableDialog(
            None, 0, allow_type_change=True)
        self.addCleanup(self.dialog.destroy)

    def test_switching_type_rebuilds_the_type_specific_form(self):
        from isoxya import variables as variable_module

        self.assertIsNotNone(self.dialog.type_dropdown)
        self.assertIsNotNone(self.dialog.val_entry)

        self.dialog.type_dropdown.set_selected(
            variable_module.menu_index("boolean"))
        self.assertIsNotNone(self.dialog.bool_dropdown)
        self.assertIsNone(self.dialog.val_entry)

        self.dialog.type_dropdown.set_selected(
            variable_module.menu_index("dictionary"))
        self.assertIsNotNone(self.dialog.dict_rows_container)
        self.assertIsNone(self.dialog.bool_dropdown)

        self.dialog.type_dropdown.set_selected(
            variable_module.menu_index("file"))
        self.assertIsNotNone(self.dialog.replace_file_btn)
        self.assertIsNone(self.dialog.dict_rows_container)

    def test_editing_an_existing_variable_keeps_its_type(self):
        from isoxya.ui.editor.dialogs.variable_dialog import (
            AddOrEditVariableDialog,
        )

        dialog = AddOrEditVariableDialog(
            None, 0, "existing", "value")
        self.addCleanup(dialog.destroy)
        self.assertIsNone(dialog.type_dropdown)
        self.assertIsNotNone(dialog.val_entry)


if __name__ == "__main__":
    unittest.main()
