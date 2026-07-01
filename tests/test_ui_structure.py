# -*- coding: utf-8 -*-
"""The window stays a composition root, and old shell modules stay gone."""

import ast
import unittest
from pathlib import Path

from tests.support import REPO_ROOT


class WindowStructureTest(unittest.TestCase):
    def test_the_window_class_only_composes_mixins(self):
        path = REPO_ROOT / "webstudio" / "app" / "window.py"
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        classes = [node for node in tree.body
                   if isinstance(node, ast.ClassDef)]
        self.assertEqual([node.name for node in classes], ["MyAppWindow"])
        methods = [node.name for node in classes[0].body
                   if isinstance(node, ast.FunctionDef)]
        self.assertEqual(methods, ["__init__"])
        self.assertLess(len(source.splitlines()), 250)

    def test_the_old_window_and_list_modules_are_deleted(self):
        for relative in (
            "webstudio/ui/window.py",
            "webstudio/ui/window_actions.py",
            "webstudio/ui/window_runner.py",
            "webstudio/ui/window_sidebar.py",
            "webstudio/ui/actions_list.py",
            "webstudio/ui/variables_list.py",
            "webstudio/ui/ai_panel.py",
        ):
            self.assertFalse(
                (REPO_ROOT / relative).exists(), f"{relative} still exists")

    def test_each_shell_panel_and_browser_package_exists(self):
        for relative in (
            "webstudio/ui/shell/__init__.py",
            "webstudio/ui/panels/__init__.py",
            "webstudio/ui/editor/__init__.py",
            "webstudio/browser/ui/__init__.py",
            "webstudio/browser/ai/__init__.py",
            "webstudio/ai/ui/__init__.py",
            "webstudio/app/events.py",
        ):
            self.assertTrue(
                (REPO_ROOT / relative).is_file(), f"{relative} is missing")

    def test_startup_project_loading_is_deferred(self):
        build = (REPO_ROOT / "webstudio" / "ui" / "shell" / "build.py"
                 ).read_text(encoding="utf-8")
        loading = (REPO_ROOT / "webstudio" / "ui" / "shell" / "loading.py"
                   ).read_text(encoding="utf-8")
        self.assertIn("GLib.idle_add(self._begin_initial_load)", build)
        self.assertIn("last_project(DEFAULT_STATE_FILE_PATH)", loading)
        self.assertIn("start_daemon_thread", loading)

    def test_project_import_and_export_run_off_the_ui_thread(self):
        for relative in (
            "webstudio/projects/ui/import_project.py",
            "webstudio/projects/ui/export_dialog.py",
        ):
            source = (REPO_ROOT / relative).read_text(encoding="utf-8")
            self.assertIn("_run_bg(", source, relative)

    def test_import_and_export_offer_an_ai_chat_choice(self):
        export = (REPO_ROOT / "webstudio" / "projects" / "ui" /
                  "export_dialog.py").read_text(encoding="utf-8")
        importer = (REPO_ROOT / "webstudio" / "projects" / "ui" /
                    "import_project.py").read_text(encoding="utf-8")
        prompt = (REPO_ROOT / "webstudio" / "browser" / "ui" /
                  "profile_prompt.py").read_text(encoding="utf-8")
        self.assertIn("AI chat", export)
        self.assertIn("include_chat", export)
        self.assertIn("project_has_chat", importer)
        self.assertIn("include_chat", importer)
        self.assertIn("Import AI chat", prompt)
        self.assertIn("has_chat", prompt)

    def test_project_export_worker_captures_its_destination_path(self):
        export = (REPO_ROOT / "webstudio" / "projects" / "ui" /
                  "export_dialog.py").read_text(encoding="utf-8")
        self.assertIn("def _export_to(self, path):", export)
        self.assertIn(
            "for row, subflow_path in self.subflow_checks", export)
        self.assertNotIn(
            "[path for row, path in self.subflow_checks", export)

    def test_profile_exchange_uses_webstudio_bundles(self):
        manager = (REPO_ROOT / "webstudio" / "browser" / "ui" /
                   "profile_manager.py").read_text(encoding="utf-8")
        settings = (REPO_ROOT / "webstudio" / "settings" / "ui" / "forms" /
                    "browser_profile" / "profiles.py").read_text(
                        encoding="utf-8")
        helpers = (REPO_ROOT / "webstudio" / "ui" /
                   "dialog_helpers.py").read_text(encoding="utf-8")
        self.assertIn("export_to_bundle", manager)
        self.assertIn("import_from_bundle", manager)
        self.assertIn("import_from_bundle", settings)
        self.assertIn('add_pattern("*.webstudio")', helpers)
        self.assertNotIn('add_pattern("*.wsp")', helpers)

    def test_action_delete_does_not_shadow_gio_action_map(self):
        panel = (REPO_ROOT / "webstudio" / "ui" / "panels" / "actions.py"
                 ).read_text(encoding="utf-8")
        editor = (REPO_ROOT / "webstudio" / "ui" / "editor" / "actions.py"
                  ).read_text(encoding="utf-8")
        self.assertNotIn("def remove_action(", panel)
        self.assertIn(".delete_action(", editor)


if __name__ == "__main__":
    unittest.main()
