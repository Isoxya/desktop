# -*- coding: utf-8 -*-
"""UX-01: every chooser goes through the portal-aware helper."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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


class DocumentPortalPathTest(unittest.TestCase):
    @require_gtk
    def test_remaps_between_document_mount_roots(self):
        from webstudio.ui import file_dialogs

        with tempfile.TemporaryDirectory() as tmp:
            old_root = Path(tmp) / "old"
            new_root = Path(tmp) / "new"
            target = new_root / "doc-id" / "project.webstudio"
            target.parent.mkdir(parents=True)
            target.write_text("project", encoding="utf-8")
            with mock.patch.object(
                    file_dialogs, "_document_roots",
                    return_value=[str(old_root), str(new_root)]):
                picked = file_dialogs.resolve_picked_path(
                    str(old_root / "doc-id" / "project.webstudio"),
                    retry=False)
        self.assertEqual(picked, str(target))

    @require_gtk
    def test_remaps_into_the_by_app_view(self):
        from webstudio.ui import file_dialogs

        app_id = "com.example.App"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "by-app" / app_id / "doc-id" / "project.webstudio"
            target.parent.mkdir(parents=True)
            target.write_text("project", encoding="utf-8")
            with mock.patch.object(
                    file_dialogs, "_document_roots",
                    return_value=[str(root)]), mock.patch.dict(
                        os.environ, {"FLATPAK_ID": app_id}):
                picked = file_dialogs.resolve_picked_path(
                    str(root / "doc-id" / "project.webstudio"),
                    retry=False)
        self.assertEqual(picked, str(target))

    @require_gtk
    def test_waits_for_the_document_mount_to_appear(self):
        from webstudio.ui import file_dialogs

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "doc-id" / "project.webstudio"
            with mock.patch.object(
                    file_dialogs, "_document_roots",
                    return_value=[str(root)]), mock.patch.dict(
                        os.environ, {"FLATPAK_ID": ""}), mock.patch.object(
                        file_dialogs.os.path, "exists",
                        side_effect=[False, True]), mock.patch.object(
                        file_dialogs.time, "sleep") as sleep:
                picked = file_dialogs.resolve_picked_path(
                    str(target), retry=True)
        self.assertEqual(picked, str(target))
        sleep.assert_called_once_with(0.025)

    @require_gtk
    def test_save_path_is_kept_when_nothing_exists_yet(self):
        from webstudio.ui import file_dialogs

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "doc-id" / "new.webstudio"
            with mock.patch.object(
                    file_dialogs, "_document_roots",
                    return_value=[str(root)]), mock.patch.dict(
                        os.environ, {"FLATPAK_ID": ""}):
                picked = file_dialogs.resolve_picked_path(
                    str(target), require_exists=False)
        self.assertEqual(picked, str(target))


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
            @classmethod
            def new(cls):
                return cls()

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

            folder = file_dialogs.select_folder(
                None, "Pick Folder", on_picked=picked.append)
            folder.callback(folder, None)

        self.assertEqual(picked, ["/tmp/opened.webstudio", "/tmp/folder"])


if __name__ == "__main__":
    unittest.main()
