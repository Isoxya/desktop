# -*- coding: utf-8 -*-
"""Phase 7 project library and settings/module layout."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.support import PACKAGE_ROOT, REPO_ROOT, python_files
from webstudio.project import subflows as subflow_library
from webstudio.project.archive import read_archive
from webstudio.projects import library, recent
from webstudio.settings import storage
from webstudio.settings.defaults import DEFAULT_PROJECT_CONFIG


class ProjectsLibraryTest(unittest.TestCase):
    def test_project_paths_and_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = library.project_path("demo", tmp)
            self.assertEqual(path, os.path.join(tmp, "demo.webstudio"))
            self.assertEqual(library.project_name(path), "demo")
            self.assertEqual(library.project_name("a.webstudio.bak"), "a.webstudio.bak")

    def test_project_search_matches_name_or_path(self):
        path = "/tmp/My_Project.webstudio"
        self.assertTrue(library.project_matches(path, ""))
        self.assertTrue(library.project_matches(path, "my_pro"))
        self.assertTrue(library.project_matches(path, "MY_PROJECT"))
        self.assertTrue(library.project_matches(path, "/tmp/"))
        self.assertTrue(library.project_matches(path, "  my_project  "))
        self.assertFalse(library.project_matches(path, "another"))

    def test_list_export_import_rename_delete(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source.webstudio")
            Path(source).write_text('{"actions": []}', encoding="utf-8")
            self.assertEqual(library.list_projects(tmp), [source])

            exported = library.export_project(source, os.path.join(tmp, "out"))
            self.assertTrue(exported.endswith(".webstudio"))
            self.assertTrue(os.path.isfile(exported))

            imported = library.import_project(source, os.path.join(tmp, "in.webstudio"))
            self.assertTrue(os.path.isfile(imported))

            renamed = library.rename_project(imported, "renamed")
            self.assertEqual(renamed, os.path.join(tmp, "renamed.webstudio"))
            self.assertTrue(os.path.isfile(renamed))

            library.delete_project(renamed)
            self.assertFalse(os.path.exists(renamed))

    def test_create_project_writes_empty_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = library.project_path("new", tmp)
            self.assertTrue(library.create_project(path, [], {}))
            data, _manifest = read_archive(path)
            self.assertEqual(data["actions"], [])
            self.assertEqual(data["variables"], {})
            self.assertEqual(data["webdriver_config"]["browser"], "Builtin")

    def test_new_project_defaults_to_builtin_browser_and_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = library.project_path("new", tmp)
            self.assertTrue(library.create_project(
                path, [], DEFAULT_PROJECT_CONFIG))
            data, _manifest = read_archive(path)
            config = data["webdriver_config"]
            self.assertEqual(config["browser"], "Builtin")
            self.assertEqual(config["browser_type"], "builtin")
            self.assertEqual(config["builtin_profile"], "Default")
            self.assertNotIn("profile", config)
            self.assertNotIn("max_loop_iterations", config)

    def test_unsafe_names_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("", "..", "a/b", "a\\b", ".hidden"):
                with self.assertRaises(ValueError):
                    library.project_path(name, tmp)


class RecentProjectsTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = self.directory.name
        self.settings_path = os.path.join(self.root, "app_settings.json")
        self.settings_patch = patch.object(
            storage, "APP_SETTINGS_PATH", self.settings_path)
        self.settings_patch.start()
        self.addCleanup(self.settings_patch.stop)

        self.subflow_dir = os.path.join(self.root, "subflows")
        os.makedirs(self.subflow_dir)
        self.subflow_patch = patch.object(
            subflow_library, "SUBFLOW_LIBRARY_DIR", self.subflow_dir)
        self.subflow_patch.start()
        self.addCleanup(self.subflow_patch.stop)

    def _write(self, name, directory=None):
        path = os.path.join(directory or self.root, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        Path(path).write_text("{}", encoding="utf-8")
        return path

    def test_recent_projects_are_newest_first_and_exclude_subflows(self):
        first = self._write("first.webstudio")
        second = self._write("second.webstudio")
        managed = self._write(
            "managed.webstudio", os.path.join(self.root, "projects"))
        hidden = self._write("hidden.webstudio", self.subflow_dir)

        self.assertTrue(recent.remember_project(first))
        self.assertTrue(recent.remember_project(second))
        self.assertFalse(recent.remember_project(hidden))

        self.assertEqual(recent.recent_projects(), [second, first])
        self.assertEqual(
            recent.visible_projects(os.path.join(self.root, "projects")),
            [second, first, managed])

        os.remove(first)
        self.assertEqual(recent.recent_projects(), [second])
        self.assertNotIn(hidden, recent.recent_projects())

    def test_recent_projects_ignore_stale_and_subflow_paths(self):
        visible = self._write("visible.webstudio")
        hidden = self._write("hidden.webstudio", self.subflow_dir)
        missing = os.path.join(self.root, "missing.webstudio")
        data = {
            "recent_projects": [hidden, missing, visible],
            "unrelated": {"kept": True},
        }
        Path(self.settings_path).write_text(
            json.dumps(data), encoding="utf-8")

        self.assertEqual(recent.recent_projects(), [visible])
        self.assertTrue(recent.forget_project(visible))
        self.assertEqual(recent.recent_projects(), [])
        saved = json.loads(Path(self.settings_path).read_text(encoding="utf-8"))
        self.assertEqual(saved["unrelated"], {"kept": True})


class SettingsModuleLayoutTest(unittest.TestCase):
    def test_dialogs_monolith_is_gone(self):
        self.assertFalse((PACKAGE_ROOT / "ui" / "dialogs.py").exists())

    def test_old_action_ui_monoliths_are_gone(self):
        self.assertFalse((PACKAGE_ROOT / "actions" / "editor.py").exists())
        self.assertFalse(
            (PACKAGE_ROOT / "actions" / "dialog_builder.py").exists())

    def test_new_modules_exist(self):
        for relative in (
            "webstudio/ui/dialog_helpers.py",
            "webstudio/projects/library.py",
            "webstudio/projects/recent.py",
            "webstudio/projects/ui/manager.py",
            "webstudio/settings/ui/window.py",
            "webstudio/settings/ui/forms/browser_profile/__init__.py",
            "webstudio/settings/ui/forms/browser_profile/dialog.py",
            "webstudio/settings/ui/forms/browser_profile/layout.py",
            "webstudio/settings/ui/forms/browser_profile/profiles.py",
            "webstudio/settings/ui/forms/browser_profile/name.py",
            "webstudio/settings/ui/forms/browser_profile/config.py",
            "webstudio/settings/ui/forms/browser_profile/actions.py",
            "webstudio/settings/ui/forms/ai_provider.py",
            "webstudio/settings/ui/pages/shortcuts.py",
            "webstudio/settings/ui/pages/about.py",
            "webstudio/browser/ui/profile_manager.py",
            "webstudio/actions/ui/user_prompt.py",
            "webstudio/actions/ui/rows.py",
            "webstudio/actions/ui/variable_selector.py",
            "webstudio/actions/ui/variable_dialog.py",
            "webstudio/actions/ui/action_dialogs.py",
            "webstudio/actions/ui/action_dialog.py",
            "webstudio/actions/ui/dialog_views.py",
            "webstudio/actions/ui/dialog_special.py",
            "webstudio/ui/shell/style_core.py",
            "webstudio/ui/shell/style_panels.py",
            "webstudio/variables/ui/child_type_picker.py",
        ):
            self.assertTrue((REPO_ROOT / relative).is_file(), relative)

    def test_project_manager_opens_files_and_saves_to_subflows(self):
        source = (PACKAGE_ROOT / "projects" / "ui" /
                  "manager.py").read_text(encoding="utf-8")
        self.assertIn("Open File", source)
        self.assertIn("Save to Subflows", source)
        self.assertIn("visible_projects", source)
        self.assertIn("project_search_entry = Gtk.SearchEntry()", source)
        self.assertIn("Search projects...", source)
        self.assertIn("project_matches", source)
        self.assertIn("No Projects Yet", source)
        self.assertIn("No Projects Found", source)
        self.assertIn("project_empty_page = Adw.StatusPage(", source)
        self.assertIn("document-edit-symbolic", source)
        self.assertIn("open_or_import_project", source)
        self.assertIn("Export Project", source)
        self.assertIn("ProjectExportDialog", source)
        self.assertIn("Keep File", source)
        self.assertIn("Delete File", source)

    def test_open_file_offers_import_for_external_projects(self):
        source = (PACKAGE_ROOT / "projects" / "ui" /
                  "import_project.py").read_text(encoding="utf-8")
        self.assertIn("def open_or_import_project", source)
        self.assertIn("Open in Place", source)
        self.assertIn("Import into Library", source)

    def test_subflow_settings_has_no_project_io_editor(self):
        source = (PACKAGE_ROOT / "settings" / "ui" / "pages" /
                  "subflows.py").read_text(encoding="utf-8")
        self.assertNotIn("Project Inputs and Outputs", source)
        self.assertNotIn("ProjectIODialog", source)
        self.assertIn("document-edit-symbolic", source)
        self.assertIn('"Edit subflow"', source)
        self.assertFalse(
            (PACKAGE_ROOT / "settings" / "ui" / "forms" /
             "project_io.py").exists())

    def test_subflow_settings_dialogs_use_settings_parent(self):
        source = (PACKAGE_ROOT / "settings" / "ui" / "pages" /
                  "subflows.py").read_text(encoding="utf-8")
        self.assertIn("def _dialog_parent", source)
        self.assertIn("dialog.open(self._dialog_parent()", source)
        self.assertIn("dialog.save(self._dialog_parent()", source)

    def test_subflow_settings_manages_the_app_library_directly(self):
        source = (PACKAGE_ROOT / "settings" / "ui" / "pages" /
                  "subflows.py").read_text(encoding="utf-8")
        self.assertNotIn("command_engine", source)
        self.assertNotIn("run_edit_command", source)
        self.assertNotIn("edits_locked", source)
        for helper in ("create_subflow", "delete_subflow", "export_subflow",
                       "import_subflow_file", "load_library"):
            self.assertIn(helper, source)

    def test_source_files_stay_under_1000_lines(self):
        for path in python_files():
            with self.subTest(path=path):
                self.assertLessEqual(
                    len(path.read_text(encoding="utf-8").splitlines()), 1000)

    def test_settings_window_has_about_destination(self):
        source = (PACKAGE_ROOT / "settings" / "ui" / "window.py").read_text(
            encoding="utf-8")
        self.assertIn('("about", "About"', source)
        self.assertIn("def _dest_about", source)

    def test_about_page_uses_application_metadata(self):
        source = (PACKAGE_ROOT / "settings" / "ui" / "pages" / "about.py").read_text(
            encoding="utf-8")
        self.assertIn("__version__", source)
        self.assertIn("com.github.allaeddineomc.webstudio", source)

    def test_settings_window_does_not_keep_dialog_registry(self):
        source = (PACKAGE_ROOT / "settings" / "ui" / "window.py").read_text(
            encoding="utf-8")
        self.assertNotIn("_dialogs", source)
        self.assertNotIn("_project_settings_dialog", source)
        self.assertNotIn("ProjectsDialog", source)
        self.assertNotIn("_dest_project_manager", source)
        for name in (
            "ProfileManagerDialog", "KeyboardShortcutsDialog",
            "WebDriverConfigDialog", "AISettingsDialog",
        ):
            self.assertIn(name, source)


if __name__ == "__main__":
    unittest.main()
