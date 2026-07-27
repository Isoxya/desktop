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

    def test_profile_selection_syncs_after_the_dropdown_event(self):
        config = (REPO_ROOT / "webstudio" / "settings" / "ui" / "forms" /
                  "browser_profile" / "config.py").read_text(encoding="utf-8")
        profiles = (REPO_ROOT / "webstudio" / "settings" / "ui" / "forms" /
                    "browser_profile" / "profiles.py").read_text(
                        encoding="utf-8")
        self.assertIn("self._schedule_sync_from_window()", config)
        self.assertIn("GLib.idle_add(", config)
        self.assertIn("model_changed = ", profiles)
        self.assertIn("if model_changed:", profiles)

    def test_profile_manager_uses_standard_settings_page_margins(self):
        manager = (REPO_ROOT / "webstudio" / "browser" / "ui" /
                   "profile_manager.py").read_text(encoding="utf-8")
        self.assertIn("page = Adw.PreferencesPage()", manager)
        self.assertIn("self.profiles_group = Adw.PreferencesGroup()", manager)
        self.assertNotIn("content_box.set_margin_start(18)", manager)
        self.assertNotIn("content_box.set_margin_end(18)", manager)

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

    def test_variable_edit_controls_are_not_built_in_run_mode(self):
        editor = (REPO_ROOT / "webstudio" / "ui" / "editor" /
                  "variables.py").read_text(encoding="utf-8")
        self.assertIn(
            'run_mode = getattr(window, "is_running", False)', editor)
        self.assertIn("if not run_mode:", editor)
        self.assertIn("drag_handle = None", editor)
        self.assertIn("if drag_handle is not None:", editor)
        self.assertIn("user-trash-symbolic", editor)
        self.assertIn("r.set_reveal_child(True)", editor)

    def test_variables_panel_accepts_files_dragged_from_other_apps(self):
        panel = (REPO_ROOT / "webstudio" / "ui" / "panels" /
                 "variables.py").read_text(encoding="utf-8")
        editor = (REPO_ROOT / "webstudio" / "ui" / "editor" /
                  "variables.py").read_text(encoding="utf-8")
        dnd = (REPO_ROOT / "webstudio" / "ui" /
               "dnd.py").read_text(encoding="utf-8")
        self.assertIn("attach_file_drop_target(", panel)
        self.assertIn("self.var_stack", panel)
        self.assertIn("handle_external_drop(self, value)", panel)
        self.assertIn("Gdk.FileList", dnd)
        self.assertIn("GObject.TYPE_STRING", dnd)
        self.assertIn("def _drop_items(value):", editor)
        self.assertIn("Gio.File.new_for_uri(text).get_path()", editor)
        self.assertIn(
            "return handle_external_drop(window, source_payload)", editor)
        self.assertIn("name_from_path", editor)

    def test_command_palette_button_is_disabled_in_run_mode(self):
        lock = (REPO_ROOT / "webstudio" / "ui" / "shell" / "lock.py"
                ).read_text(encoding="utf-8")
        self.assertIn('search_btn = getattr(self, "search_btn", None)', lock)
        self.assertIn("search_btn.set_sensitive(interactive)", lock)
        self.assertIn(
            'configure_view = getattr(self, "configure_view", None)', lock)
        self.assertIn("configure_view.set_sensitive(interactive)", lock)

    def test_configure_view_sits_left_of_edit(self):
        build = (REPO_ROOT / "webstudio" / "ui" / "shell" / "build.py"
                 ).read_text(encoding="utf-8")
        settings = (REPO_ROOT / "webstudio" / "settings" / "ui" /
                    "window.py").read_text(encoding="utf-8")
        self.assertIn(
            'icon_name="applications-system-symbolic"', build)
        self.assertLess(
            build.index("append(self.view_configure_btn)"),
            build.index("append(self.view_edit_btn)"))
        self.assertIn('self.show_center_view("configure")', build)
        self.assertNotIn('"project_settings", "Project Settings"', settings)

    def test_journal_and_history_are_shared_by_both_center_views(self):
        build = (REPO_ROOT / "webstudio" / "ui" / "shell" / "build.py"
                 ).read_text(encoding="utf-8")
        status = (REPO_ROOT / "webstudio" / "ui" / "shell" / "status.py"
                  ).read_text(encoding="utf-8")
        history = (REPO_ROOT / "webstudio" / "ui" / "shell" / "history.py"
                   ).read_text(encoding="utf-8")
        self.assertIn(
            "main_content_box.append(self.journal_revealer)", build)
        self.assertIn(
            "main_content_box.append(self.command_history_revealer)", build)
        self.assertNotIn(
            "self.actions_view.append(self.journal_revealer)", build)
        self.assertNotIn(
            "self.actions_view.append(self.command_history_revealer)", build)
        self.assertNotIn('show_center_view("actions")', status)
        self.assertNotIn('show_center_view("actions")', history)

    def test_command_history_has_a_header_bar_and_empty_status(self):
        build = (REPO_ROOT / "webstudio" / "ui" / "shell" / "build.py"
                 ).read_text(encoding="utf-8")
        history = (REPO_ROOT / "webstudio" / "ui" / "shell" / "history.py"
                   ).read_text(encoding="utf-8")
        style = (REPO_ROOT / "webstudio" / "ui" / "shell" /
                 "style_panels.py").read_text(encoding="utf-8")
        self.assertIn('label="Command History"', build)
        self.assertIn('label="No commands yet"', build)
        self.assertIn("self.command_history_title_label", build)
        self.assertIn("self.command_history_status_label", build)
        self.assertIn("self._set_command_history_status(entries)", history)
        self.assertNotIn("_empty_command_history_row", history)
        self.assertIn(".command-history-title", style)
        self.assertIn(".command-history-status", style)
        self.assertNotIn(".command-history-empty", style)

    def test_run_control_buttons_are_square_and_neutral(self):
        build = (REPO_ROOT / "webstudio" / "ui" / "shell" / "build.py"
                 ).read_text(encoding="utf-8")
        style = (REPO_ROOT / "webstudio" / "ui" / "shell" /
                 "style_panels.py").read_text(encoding="utf-8")
        runner = (REPO_ROOT / "webstudio" / "ui" / "shell" / "runner.py"
                  ).read_text(encoding="utf-8")
        self.assertEqual(build.count('"status-square-button"'), 3)
        self.assertNotIn(
            'retry_failed_btn.add_css_class("suggested-action")', build)
        self.assertIn(".status-square-button {", style)
        self.assertIn("min-width: 30px;", style)
        self.assertIn("min-height: 30px;", style)
        self.assertIn("self.pause_btn.set_visible(False)", build)
        self.assertIn("self.pause_btn.set_visible(False)", runner)

    def test_execution_settings_live_only_in_preferences(self):
        layout = (REPO_ROOT / "webstudio" / "settings" / "ui" / "forms" /
                  "browser_profile" / "layout.py").read_text(
                      encoding="utf-8")
        config = (REPO_ROOT / "webstudio" / "settings" / "ui" / "forms" /
                  "browser_profile" / "config.py").read_text(
                      encoding="utf-8")
        persistence = (REPO_ROOT / "webstudio" / "project" / "persistence" /
                       "project_file.py").read_text(encoding="utf-8")
        self.assertIn("self.execution_group = None", layout)
        self.assertIn("if self.mode == self.MODE_APP:", layout)
        self.assertIn("These apply to every project.", layout)
        self.assertIn(
            "if self.mode == self.MODE_PROJECT:\n            page.add(browser_group)",
            layout)
        self.assertNotIn('cfg["browser"]', config)
        self.assertIn(
            "Execution limits and recovery options are application-wide",
            config)
        self.assertIn("strip_execution_settings(webdriver_config)",
                      persistence)

    def test_debug_options_hide_breakpoints_and_run_reports(self):
        build = (REPO_ROOT / "webstudio" / "ui" / "shell" / "build.py"
                 ).read_text(encoding="utf-8")
        editor = (REPO_ROOT / "webstudio" / "ui" / "editor" / "actions.py"
                  ).read_text(encoding="utf-8")
        report = (REPO_ROOT / "webstudio" / "ui" / "shell" / "report.py"
                  ).read_text(encoding="utf-8")
        settings = (REPO_ROOT / "webstudio" / "settings" / "ui" / "forms" /
                    "browser_profile" / "layout.py").read_text(
                        encoding="utf-8")
        self.assertIn("apply_debug_options(rebuild=False)", build)
        self.assertIn("debug_options_enabled", editor)
        self.assertIn("def apply_debug_options", report)
        self.assertIn("report_btn.set_visible(enabled)", report)
        self.assertIn("if not self._debug_options_enabled():", report)
        self.assertIn("Debug Options", settings)
        self.assertIn("_on_debug_options_toggled", settings)

    def test_action_delete_does_not_shadow_gio_action_map(self):
        panel = (REPO_ROOT / "webstudio" / "ui" / "panels" / "actions.py"
                 ).read_text(encoding="utf-8")
        editor = (REPO_ROOT / "webstudio" / "ui" / "editor" / "actions.py"
                  ).read_text(encoding="utf-8")
        self.assertNotIn("def remove_action(", panel)
        self.assertIn(".delete_action(", editor)


if __name__ == "__main__":
    unittest.main()
