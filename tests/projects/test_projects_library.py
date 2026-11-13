# -*- coding: utf-8 -*-
"""Phase 7 project library and settings/module layout."""

import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.support import PACKAGE_ROOT, REPO_ROOT, python_files
from isoxya.projects.core import load_app_state, save_app_state
from isoxya.projects.core.archive import read_archive
from isoxya.projects.core.bundle import export_bundle
from isoxya.projects import library, recent
from isoxya.settings import storage
from isoxya.settings.defaults import DEFAULT_PROJECT_CONFIG
from tests.support import DEFAULT_WEBDRIVER_CONFIG


class ProjectsLibraryTest(unittest.TestCase):
    def test_project_paths_and_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = library.project_path("demo", tmp)
            self.assertEqual(path, os.path.join(tmp, "demo.isy"))
            self.assertEqual(library.project_name(path), "demo")
            self.assertEqual(library.project_name("a.isy.bak"), "a.isy.bak")

    def test_project_search_matches_name_or_path(self):
        path = "/tmp/My_Project.isy"
        self.assertTrue(library.project_matches(path, ""))
        self.assertTrue(library.project_matches(path, "my_pro"))
        self.assertTrue(library.project_matches(path, "MY_PROJECT"))
        self.assertTrue(library.project_matches(path, "/tmp/"))
        self.assertTrue(library.project_matches(path, "  my_project  "))
        self.assertFalse(library.project_matches(path, "another"))

    def test_list_export_import_rename_delete(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source.isy")
            Path(source).write_text('{"actions": []}', encoding="utf-8")
            self.assertEqual(library.list_projects(tmp), [source])

            exported = library.export_project(source, os.path.join(tmp, "out"))
            self.assertTrue(exported.endswith(".isy"))
            self.assertTrue(os.path.isfile(exported))

            imported = library.import_project(source, os.path.join(tmp, "in.isy"))
            self.assertTrue(os.path.isfile(imported))

            renamed = library.rename_project(imported, "renamed")
            self.assertEqual(renamed, os.path.join(tmp, "renamed.isy"))
            self.assertTrue(os.path.isfile(renamed))

            library.delete_project(renamed)
            self.assertFalse(os.path.exists(renamed))

    def test_import_project_repoints_the_separate_tab_profile(self):
        from isoxya.browser import profiles

        with tempfile.TemporaryDirectory() as tmp:
            old_data = profiles.DATA_ROOT
            old_library = profiles.LIBRARY_ROOT
            profiles.DATA_ROOT = os.path.join(tmp, "data")
            profiles.LIBRARY_ROOT = os.path.join(tmp, "library")
            os.makedirs(profiles.DATA_ROOT, exist_ok=True)
            os.makedirs(profiles.LIBRARY_ROOT, exist_ok=True)
            try:
                profiles.create_profile("Embedded", profiles.BUILTIN_TOKEN)
                profiles.create_profile("Installed", profiles.BUILTIN_TOKEN)
                config = copy.deepcopy(DEFAULT_WEBDRIVER_CONFIG)
                config.update({
                    "browser": "Builtin", "browser_type": "builtin",
                    "builtin_profile": "Embedded",
                })
                source = os.path.join(tmp, "source.isy")
                self.assertTrue(save_app_state(
                    source, [], {}, config,
                    subflow_tab_mode="separate",
                    subflow_tab_profile="Embedded"))
                bundle = os.path.join(tmp, "bundle.isy")
                export_bundle(
                    source, bundle, ("Embedded", profiles.BUILTIN_TOKEN))
                profiles.delete_profile(profiles.BUILTIN_TOKEN, "Embedded")

                destination = os.path.join(tmp, "in.isy")
                library.import_project(
                    bundle, destination, install_profile=False,
                    profile_name="Installed",
                    profile_token=profiles.BUILTIN_TOKEN)
                loaded = load_app_state(
                    destination, {}, {},
                    include_project=True, include_subflow_tab=True)
                config = loaded[2]
                self.assertEqual(config.get("builtin_profile"), "Installed")
                self.assertEqual(loaded[-2], "separate")
                self.assertEqual(loaded[-1], "Installed")
            finally:
                profiles.DATA_ROOT = old_data
                profiles.LIBRARY_ROOT = old_library

    def test_create_project_writes_empty_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = library.project_path("new", tmp)
            self.assertTrue(library.create_project(path, [], {}))
            data, _manifest = read_archive(path)
            self.assertEqual(data["actions"], [])
            self.assertEqual(data["variables"], [])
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

    def _write(self, name, directory=None):
        path = os.path.join(directory or self.root, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        Path(path).write_text("{}", encoding="utf-8")
        return path

    def test_recent_projects_are_newest_first(self):
        first = self._write("first.isy")
        second = self._write("second.isy")
        managed = self._write(
            "managed.isy", os.path.join(self.root, "projects"))

        self.assertTrue(recent.remember_project(first))
        self.assertTrue(recent.remember_project(second))

        self.assertEqual(recent.recent_projects(), [second, first])
        self.assertEqual(
            recent.visible_projects(os.path.join(self.root, "projects")),
            [second, first, managed])

        os.remove(first)
        self.assertEqual(recent.recent_projects(), [second])

    def test_recent_projects_ignore_stale_paths(self):
        visible = self._write("visible.isy")
        missing = os.path.join(self.root, "missing.isy")
        data = {
            "recent_projects": [missing, visible],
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
            "isoxya/ui/dialog_helpers.py",
            "isoxya/projects/library.py",
            "isoxya/projects/recent.py",
            "isoxya/ui/projects/manager.py",
            "isoxya/ui/settings/window.py",
            "isoxya/ui/settings/forms/browser_profile/__init__.py",
            "isoxya/ui/settings/forms/browser_profile/dialog.py",
            "isoxya/ui/settings/forms/browser_profile/layout.py",
            "isoxya/ui/settings/forms/browser_profile/profiles.py",
            "isoxya/ui/settings/forms/browser_profile/name.py",
            "isoxya/ui/settings/forms/browser_profile/config.py",
            "isoxya/ui/settings/forms/browser_profile/actions.py",
            "isoxya/ui/settings/forms/ai_provider.py",
            "isoxya/ui/settings/pages/shortcuts.py",
            "isoxya/ui/settings/pages/about.py",
            "isoxya/settings/onboarding.py",
            "isoxya/ui/onboarding.py",
            "isoxya/ui/browser/profile_manager.py",
            "isoxya/ui/editor/dialogs/user_prompt.py",
            "isoxya/ui/editor/dialogs/rows.py",
            "isoxya/ui/editor/dialogs/variable_selector.py",
            "isoxya/ui/editor/dialogs/variable_dialog.py",
            "isoxya/ui/editor/dialogs/action_dialogs.py",
            "isoxya/ui/editor/dialogs/action_dialog.py",
            "isoxya/ui/editor/dialogs/dialog_views.py",
            "isoxya/ui/editor/dialogs/dialog_special.py",
            "isoxya/ui/shell/style_core.py",
            "isoxya/ui/shell/style_panels.py",
            "isoxya/ui/variables/child_type_picker.py",
        ):
            self.assertTrue((REPO_ROOT / relative).is_file(), relative)

    def test_project_manager_opens_files_and_exports_projects(self):
        source = (PACKAGE_ROOT / "ui" / "projects" /
                  "manager.py").read_text(encoding="utf-8")
        self.assertIn("Open File", source)
        self.assertNotIn("Save to Subflows", source)
        self.assertIn("visible_projects", source)
        self.assertIn("project_search_entry = Gtk.SearchEntry()", source)
        self.assertIn("Search projects...", source)
        self.assertIn("project_matches", source)
        self.assertIn("No Projects Yet", source)
        self.assertIn("No Projects Found", source)
        self.assertIn("project_empty_page = Adw.StatusPage(", source)
        self.assertNotIn("Icon.EDIT", source)
        self.assertIn("row.set_activatable(True)", source)
        self.assertIn('self.list_box.add_css_class("project-list")', source)
        styles = (PACKAGE_ROOT / "ui" / "shell" /
                  "style_core.py").read_text(encoding="utf-8")
        self.assertIn(".boxed-list.project-list > row:hover", styles)
        self.assertIn("open_or_import_project", source)
        self.assertIn("Export Project", source)
        self.assertIn("ProjectExportDialog", source)
        self.assertIn("Keep File", source)
        self.assertIn("Delete File", source)

    def test_open_file_offers_import_for_external_projects(self):
        source = (PACKAGE_ROOT / "ui" / "projects" /
                  "import_project.py").read_text(encoding="utf-8")
        self.assertIn("def open_or_import_project", source)
        self.assertIn("Open in Place", source)
        self.assertIn("Import into Library", source)

    def test_source_files_stay_under_1000_lines(self):
        for path in python_files():
            with self.subTest(path=path):
                self.assertLessEqual(
                    len(path.read_text(encoding="utf-8").splitlines()), 1000)

    def test_settings_window_has_about_destination(self):
        destinations = (PACKAGE_ROOT / "settings" /
                        "destinations.py").read_text(encoding="utf-8")
        source = (PACKAGE_ROOT / "ui" / "settings" / "window.py").read_text(
            encoding="utf-8")
        self.assertIn('("about", "About"', destinations)
        self.assertIn("def _dest_about", source)

    def test_about_page_uses_application_metadata(self):
        source = (PACKAGE_ROOT / "ui" / "settings" / "pages" / "about.py").read_text(
            encoding="utf-8")
        self.assertIn("__version__", source)
        self.assertIn("from isoxya.ui.icons import APP_ID, Icon", source)
        self.assertIn("subtitle=APP_ID", source)
        self.assertIn("GNU General Public License", source)
        self.assertIn("GPL-3.0-or-later", source)

    def test_the_gpl3_license_text_is_bundled(self):
        bundled = (REPO_ROOT / "assets" / "build-assets" / "COPYING").read_text(
            encoding="utf-8")
        self.assertIn("GNU GENERAL PUBLIC LICENSE", bundled)
        self.assertIn("Version 3, 29 June 2007", bundled)
        self.assertTrue((REPO_ROOT / "COPYING").is_file())
        meson = (REPO_ROOT / "meson.build").read_text(encoding="utf-8")
        self.assertIn("GPL-3.0-or-later", meson)
        self.assertIn("build-assets', 'COPYING", meson)

    def test_settings_window_does_not_keep_dialog_registry(self):
        source = (PACKAGE_ROOT / "ui" / "settings" / "window.py").read_text(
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
