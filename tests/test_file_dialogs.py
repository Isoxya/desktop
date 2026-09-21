# -*- coding: utf-8 -*-
"""UX-01: every chooser goes through the portal-aware helper."""

import unittest
from pathlib import Path

from tests.support import REPO_ROOT, require_gtk


class PortalConfigurationTest(unittest.TestCase):
    def test_manifest_enables_gtk_portal(self):
        manifest = (
            REPO_ROOT / "com.github.allaeddineomc.webstudio.yml"
        ).read_text(encoding="utf-8")
        self.assertIn("--env=GTK_USE_PORTAL=1", manifest)

    def test_main_sets_portal_before_gtk_import(self):
        source = (REPO_ROOT / "webstudio" / "main.py").read_text(
            encoding="utf-8")
        portal_at = source.index("GTK_USE_PORTAL")
        # The first import of gi must come after the environment is set.
        gi_at = source.index("import gi")
        self.assertLess(portal_at, gi_at)

    def test_no_direct_file_dialog_outside_helper(self):
        offenders = []
        for path in sorted((REPO_ROOT / "webstudio").rglob("*.py")):
            if path.name == "file_dialogs.py":
                continue
            if "Gtk.FileDialog" in path.read_text(encoding="utf-8"):
                offenders.append(str(path.relative_to(REPO_ROOT)))
        self.assertEqual(offenders, [])


class GtkHelperTest(unittest.TestCase):
    @require_gtk
    def test_open_save_folder_helpers_use_filters(self):
        from unittest import mock

        from webstudio.ui import file_dialogs

        class FakeFile:
            def __init__(self, path):
                self._path = path

            def get_path(self):
                return self._path

        created = []

        class FakeDialog:
            def __init__(self):
                self.title = None
                self.filters = None
                self.default_filter = None
                self.initial_name = None
                self.callback = None
                created.append(self)

            def set_title(self, title):
                self.title = title

            def set_filters(self, filters):
                self.filters = filters

            def set_default_filter(self, value):
                self.default_filter = value

            def set_initial_name(self, value):
                self.initial_name = value

            def open(self, parent, cancellable, callback):
                self.callback = callback

            def save(self, parent, cancellable, callback):
                self.callback = callback

            def select_folder(self, parent, cancellable, callback):
                self.callback = callback

            def open_finish(self, result):
                return FakeFile("/tmp/opened.webstudio")

            def save_finish(self, result):
                return FakeFile("/tmp/saved.webstudio")

            def select_folder_finish(self, result):
                return FakeFile("/tmp/folder")

        picked = []
        with mock.patch.object(
                file_dialogs.Gtk, "FileDialog", FakeDialog):
            dialog = file_dialogs.open_file(
                None, "Open It", filters=file_dialogs.project_filter(),
                on_picked=picked.append)
            fake_filter = dialog.default_filter
            self.assertEqual(dialog.title, "Open It")
            self.assertIsNotNone(dialog.filters)
            self.assertIsNotNone(fake_filter)
            dialog.callback(dialog, None)

            saved = file_dialogs.save_file(
                None, "Save It", initial_name="x.webstudio")
            self.assertEqual(saved.initial_name, "x.webstudio")

            folder = file_dialogs.select_folder(None, "Pick Folder")
            folder.callback(folder, None)

        self.assertEqual(picked, ["/tmp/opened.webstudio", "/tmp/folder"])


if __name__ == "__main__":
    unittest.main()
