# -*- coding: utf-8 -*-
"""Opt-in GTK test for the inline automatic-run trigger editor."""

import unittest
from unittest import mock

from tests.support import require_gtk
from isoxya.settings.triggers import (
    TRIGGER_DAILY, TRIGGER_FILE_CHANGE, TRIGGER_INTERVAL, TRIGGER_WEBHOOK,
    new_trigger,
)


@require_gtk
class InlineTriggerEditorTest(unittest.TestCase):
    def make_editor(self, triggers=None):
        from gi.repository import Adw
        from isoxya.ui.settings.forms.browser_profile.triggers import (
            InlineTriggerEditor,
        )

        saved = []

        def on_save(values):
            saved.append(values)
            return True

        group = Adw.PreferencesGroup()
        editor = InlineTriggerEditor(
            None, group, triggers or [], 8765, on_save=on_save)
        return editor, saved

    def test_rows_can_be_added_edited_disabled_removed_and_saved(self):
        editor, saved = self.make_editor([new_trigger(TRIGGER_INTERVAL)])
        self.assertEqual(len(editor.trigger_rows), 1)

        editor.add_trigger(TRIGGER_DAILY)
        self.assertEqual(len(editor.trigger_rows), 2)
        row = editor.trigger_rows[-1]
        row._set("time", "09:15")
        self.assertEqual(row.row.get_subtitle(), "Every day at 09:15")
        row.switch.set_active(False)
        self.assertFalse(row.trigger["enabled"])
        self.assertTrue(row.row.get_subtitle().startswith("Off · "))
        self.assertTrue(editor.flush())

        editor.remove_trigger(editor.trigger_rows[0])
        self.assertEqual(len(editor.trigger_rows), 1)
        self.assertTrue(editor.flush())

        self.assertGreaterEqual(len(saved), 2)
        self.assertEqual(saved[-1][0]["kind"], TRIGGER_DAILY)
        self.assertEqual(saved[-1][0]["time"], "09:15")
        self.assertFalse(saved[-1][0]["enabled"])

    def test_a_file_trigger_needs_a_path_before_it_can_be_enabled(self):
        editor, _saved = self.make_editor([new_trigger(TRIGGER_FILE_CHANGE)])
        row = editor.trigger_rows[0]
        row.switch.set_active(True)
        self.assertTrue(editor.status_row.get_visible())
        self.assertIn("file or folder", editor.status_row.get_subtitle())
        self.assertFalse(row.trigger["enabled"])
        self.assertFalse(row.switch.get_active())

    def test_save_rejects_an_enabled_file_trigger_without_a_path(self):
        trigger = new_trigger(TRIGGER_FILE_CHANGE)
        trigger["enabled"] = True
        editor, saved = self.make_editor([])
        editor.triggers.append(trigger)
        editor._rebuild_rows()
        editor.trigger_changed(None)
        with mock.patch.object(editor, "show_error") as shown:
            self.assertFalse(editor.flush())
        self.assertTrue(shown.called)
        self.assertEqual(saved, [])

    def test_discard_cancels_a_pending_save(self):
        editor, saved = self.make_editor()
        editor.add_trigger(TRIGGER_DAILY)
        self.assertTrue(editor.discard())
        self.assertTrue(editor.flush())
        self.assertEqual(saved, [])

    def test_hiding_a_status_removes_its_timeout(self):
        from gi.repository import GLib

        editor, _saved = self.make_editor()
        removed = []
        original = GLib.source_remove

        def record(source):
            removed.append(source)
            return original(source)

        with mock.patch.object(GLib, "source_remove", side_effect=record):
            editor.show_toast("Saved")
            source = editor._status_timeout_id
            editor._hide_status()
        self.assertIn(source, removed)

    def test_external_changes_are_mirrored_when_there_are_no_local_edits(self):
        editor, _saved = self.make_editor([new_trigger(TRIGGER_INTERVAL)])
        editor.sync([new_trigger(TRIGGER_DAILY)])
        self.assertEqual(len(editor.trigger_rows), 1)
        self.assertEqual(editor.trigger_rows[0].trigger["kind"], TRIGGER_DAILY)

    def test_external_changes_do_not_overwrite_a_local_edit(self):
        editor, _saved = self.make_editor([new_trigger(TRIGGER_INTERVAL)])
        editor.trigger_rows[0]._set("every_minutes", 15)
        editor.sync([new_trigger(TRIGGER_DAILY)])
        self.assertEqual(len(editor.trigger_rows), 1)
        self.assertEqual(editor.trigger_rows[0].trigger["kind"],
                         TRIGGER_INTERVAL)
        self.assertTrue(editor.discard())

    def test_the_webhook_endpoint_follows_the_preferences_port(self):
        editor, _saved = self.make_editor([new_trigger(TRIGGER_WEBHOOK)])
        endpoint = editor.trigger_rows[0].endpoint_entry
        self.assertIn(":8765/hooks/", endpoint.get_text())
        editor.set_port(9000)
        self.assertIn(":9000/hooks/", endpoint.get_text())


if __name__ == "__main__":
    unittest.main()
