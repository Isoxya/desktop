# -*- coding: utf-8 -*-
"""UX-16: File_Info documentation is visible and complete."""

import types
import unittest

from tests.support import require_gtk
from webstudio.actions.documentation import (
    documentation_entries, retry_documentation_entries,
)
from webstudio.actions.registry import ACTION_SPECS, get_spec


def _notes():
    return get_spec("File_Info").notes


def _descendants(widget):
    child = widget.get_first_child()
    while child is not None:
        yield child
        yield from _descendants(child)
        child = child.get_next_sibling()


class FileInfoNotesTest(unittest.TestCase):
    def test_notes_include_schema_keys_and_types(self):
        notes = _notes()
        for key in ("name", "size", "mime_type", "blob_id", "type"):
            self.assertIn(key, notes)
        self.assertIn("file_info", notes)
        self.assertIn("dictionary", notes.lower())
        self.assertIn("bytes", notes.lower())
        self.assertIn("string", notes.lower())

    def test_notes_include_an_example(self):
        notes = _notes()
        self.assertIn("{", notes)
        self.assertIn("report.pdf", notes)
        self.assertIn("application/pdf", notes)

    def test_notes_explain_blob_and_mime(self):
        notes = _notes()
        self.assertIn("blob_id", notes)
        self.assertIn("blob", notes.lower())
        self.assertIn("MIME", notes)
        self.assertIn("application/octet-stream", notes)
        self.assertIn("guess", notes.lower())

    def test_notes_explain_folders_and_that_bytes_are_not_read(self):
        notes = _notes()
        self.assertIn("folder", notes.lower())
        self.assertIn("not read", notes.lower())


class DocumentationEntriesTest(unittest.TestCase):
    def test_copy_variable_help_is_documented(self):
        entries = dict(documentation_entries(get_spec("Copy_Variable")))
        self.assertIn("Overview", entries)
        self.assertIn("Variable path to copy", entries["Source Variable"])
        self.assertIn("Variable path to write", entries["Destination Variable"])

    def test_every_action_has_documentation(self):
        for spec in ACTION_SPECS:
            self.assertTrue(documentation_entries(spec), spec.name)

    def test_retry_help_has_its_own_section(self):
        spec = get_spec("Copy_Variable")
        titles = [title for title, _text in documentation_entries(spec)]
        retry = dict(retry_documentation_entries(spec))
        self.assertNotIn("Retry Attempts", titles)
        self.assertIn("Retry Attempts", retry)
        self.assertIn("Retry Delay (seconds)", retry)
        self.assertIn("Retry Unsafe Actions", retry)


@require_gtk
class ActionDialogDocumentationTest(unittest.TestCase):
    def test_action_dialog_shows_documentation(self):
        from gi.repository import Adw, Gtk

        from webstudio.actions.ui.action_dialog import ActionDialog

        parent = types.SimpleNamespace(
            active_parent_list=None, webdriver_config={})
        dialog = ActionDialog(parent, {"name": "File_Info"})
        self.addCleanup(dialog.destroy)

        expanders = [
            widget for widget in _descendants(dialog.content)
            if isinstance(widget, Adw.ExpanderRow)
        ]
        documentation = [
            row for row in expanders
            if "Documentation" in (row.get_title() or "")
        ]
        self.assertTrue(documentation)
        labels = [
            widget for widget in _descendants(documentation[0])
            if isinstance(widget, Gtk.Label)
        ]
        text = "\n".join(label.get_text() for label in labels)
        self.assertIn("blob_id", text)
        self.assertIn("mime_type", text)

    def test_setting_help_is_only_in_documentation(self):
        from gi.repository import Adw, Gtk

        from webstudio.actions.ui.action_dialog import ActionDialog

        parent = types.SimpleNamespace(
            active_parent_list=None, webdriver_config={})
        dialog = ActionDialog(parent, {"name": "Copy_Variable"})
        self.addCleanup(dialog.destroy)

        source_row = dialog.views["source"].row
        destination_row = dialog.views["destination"].row
        self.assertFalse(source_row.get_subtitle())
        self.assertFalse(destination_row.get_subtitle())

        expanders = [
            widget for widget in _descendants(dialog.content)
            if isinstance(widget, Adw.ExpanderRow)
        ]
        documentation = next(
            row for row in expanders
            if "Documentation" in (row.get_title() or ""))
        self.assertFalse(documentation.get_expanded())
        text = "\n".join(
            label.get_text()
            for label in _descendants(documentation)
            if isinstance(label, Gtk.Label))
        self.assertIn("Variable path to copy", text)
        self.assertIn("Variable path to write", text)

    def test_blue_description_stays_outside_documentation(self):
        from gi.repository import Gtk

        from webstudio.actions.ui.action_dialog import ActionDialog

        parent = types.SimpleNamespace(
            active_parent_list=None, webdriver_config={})
        dialog = ActionDialog(parent, {"name": "Copy_Variable"})
        self.addCleanup(dialog.destroy)

        cards = [
            widget for widget in _descendants(dialog.content)
            if (hasattr(widget, "get_css_classes")
                and "action-dialog-description" in widget.get_css_classes())
        ]
        self.assertTrue(cards)
        text = "\n".join(
            label.get_text()
            for label in _descendants(cards[0])
            if isinstance(label, Gtk.Label))
        self.assertIn(dialog.spec.summary, text)

    def test_documentation_is_above_retry(self):
        from gi.repository import Adw

        from webstudio.actions.ui.action_dialog import ActionDialog

        parent = types.SimpleNamespace(
            active_parent_list=None, webdriver_config={})
        dialog = ActionDialog(parent, {"name": "Copy_Variable"})
        self.addCleanup(dialog.destroy)

        widgets = list(_descendants(dialog.content))
        documentation = next(
            widget for widget in widgets
            if isinstance(widget, Adw.ExpanderRow)
            and (widget.get_title() or "") == "Documentation")
        retry = next(
            widget for widget in widgets
            if isinstance(widget, Adw.ExpanderRow)
            and (widget.get_title() or "").startswith("Retry (optional)"))
        self.assertLess(widgets.index(documentation), widgets.index(retry))

    def test_retry_documentation_is_a_collapsed_subsection(self):
        from gi.repository import Adw, Gtk

        from webstudio.actions.ui.action_dialog import ActionDialog

        parent = types.SimpleNamespace(
            active_parent_list=None, webdriver_config={})
        dialog = ActionDialog(parent, {"name": "Copy_Variable"})
        self.addCleanup(dialog.destroy)

        widgets = list(_descendants(dialog.content))
        documentation = next(
            widget for widget in widgets
            if isinstance(widget, Adw.ExpanderRow)
            and (widget.get_title() or "") == "Documentation")
        retry = next(
            widget for widget in widgets
            if isinstance(widget, Adw.ExpanderRow)
            and (widget.get_title() or "") == "Retry settings")
        self.assertFalse(documentation.get_expanded())
        self.assertFalse(retry.get_expanded())
        self.assertIn(retry, list(_descendants(documentation)))

        text = "\n".join(
            label.get_text()
            for label in _descendants(retry)
            if isinstance(label, Gtk.Label))
        self.assertIn("Extra runs after the first failure", text)

    def test_subflow_documentation_is_below_selection(self):
        from webstudio.actions.ui.action_dialog import ActionDialog

        parent = types.SimpleNamespace(
            active_parent_list=None, webdriver_config={}, subflows=[])
        dialog = ActionDialog(parent, {"name": "Call_Subflow"})
        self.addCleanup(dialog.destroy)

        widgets = list(_descendants(dialog.content))
        selection = dialog.views["subflow"].row
        documentation = dialog.views["arguments"].docs_expander
        arguments = dialog.views["arguments"].row
        self.assertLess(widgets.index(selection), widgets.index(documentation))
        self.assertLess(widgets.index(documentation), widgets.index(arguments))


if __name__ == "__main__":
    unittest.main()
