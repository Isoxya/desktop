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

    def test_app_starts_without_opening_a_project(self):
        build = (REPO_ROOT / "webstudio" / "ui" / "shell" / "build.py"
                 ).read_text(encoding="utf-8")
        app = (REPO_ROOT / "webstudio" / "main.py").read_text(encoding="utf-8")
        recent = (REPO_ROOT / "webstudio" / "projects" / "recent.py"
                  ).read_text(encoding="utf-8")
        self.assertIn("self._prepare_empty_project()", build)
        self.assertNotIn("_begin_initial_load", build)
        self.assertNotIn("Loading project", build)
        self.assertNotIn("defer_initial_project_load", app)
        self.assertNotIn("last_project", recent)
        self.assertIn("_a11y_pass_scheduled", app)
        self.assertIn("_a11y_pass_done", app)
        self.assertFalse(
            (REPO_ROOT / "webstudio" / "ui" / "shell" / "loading.py").exists())

    def test_obvious_edits_do_not_show_toasts(self):
        files = {
            "history": REPO_ROOT / "webstudio" / "ui" / "shell" / "history.py",
            "actions": REPO_ROOT / "webstudio" / "ui" / "panels" / "actions.py",
            "variables": (REPO_ROOT / "webstudio" / "ui" / "panels" /
                          "variables.py"),
            "recorder": (REPO_ROOT / "webstudio" / "browser" / "ui" /
                         "recorder.py"),
            "subflows": (REPO_ROOT / "webstudio" / "settings" / "ui" /
                         "pages" / "subflows.py"),
            "manager": (REPO_ROOT / "webstudio" / "projects" / "ui" /
                        "manager.py"),
            "runner": (REPO_ROOT / "webstudio" / "ui" / "shell" /
                       "runner.py"),
            "palette": (REPO_ROOT / "webstudio" / "command_palette" /
                        "panel.py"),
        }
        sources = {name: path.read_text(encoding="utf-8")
                   for name, path in files.items()}
        for source in (sources["actions"], sources["variables"]):
            self.assertNotIn(
                "if message:\n            self.toast_overlay.add_toast", source)
        for text in (
            'Adw.Toast.new("Undo performed.")',
            'Adw.Toast.new("Redo performed.")',
            'Adw.Toast.new("Browser recording started")',
            'Adw.Toast.new("Browser recording stopped")',
            'Adw.Toast.new("Eyedropper deactivated")',
            'Added subflow',
            'Removed subflow',
            'Opened project:',
            "Project renamed to",
            "Created and opened project",
            "Removed '{proj_name}' from the list",
        ):
            for name, source in sources.items():
                self.assertNotIn(text, source, f"{name} still toasts {text!r}")
        self.assertIn(
            'if "clipboard" not in text.lower():', sources["palette"])
        # A failed run is reported in the status bar only.  Success and return
        # to edit mode stay visible in the status bar and the play button.
        self.assertNotIn("Adw.Toast.new(message)", sources["runner"])
        self.assertIn(
            'report_status_error(self, message, heading="Execution Failed")',
            sources["runner"])

    def test_application_reset_runs_in_the_background(self):
        lock = (REPO_ROOT / "webstudio" / "ui" / "shell" /
                "lock.py").read_text(encoding="utf-8")
        self.assertIn(
            "from webstudio.ui.dialog_helpers import _run_bg", lock)
        self.assertIn(
            "_run_bg(\n            app_reset.reset_app_data", lock)
        self.assertIn("def _finish_app_reset", lock)
        self.assertNotIn("result = app_reset.reset_app_data()", lock)

    def test_project_manager_is_a_header_window_not_a_settings_page(self):
        build = (REPO_ROOT / "webstudio" / "ui" / "shell" / "build.py"
                 ).read_text(encoding="utf-8")
        settings = (REPO_ROOT / "webstudio" / "settings" / "ui" /
                    "window.py").read_text(encoding="utf-8")
        session = (REPO_ROOT / "webstudio" / "ui" / "shell" /
                   "session.py").read_text(encoding="utf-8")
        app = (REPO_ROOT / "webstudio" / "main.py").read_text(encoding="utf-8")
        manager = (REPO_ROOT / "webstudio" / "projects" / "ui" /
                   "manager.py").read_text(encoding="utf-8")
        lock = (REPO_ROOT / "webstudio" / "ui" / "shell" /
                "lock.py").read_text(encoding="utf-8")

        self.assertIn("self.projects_btn = Gtk.Button", build)
        self.assertIn('icon_name="folder-symbolic"', build)
        self.assertLess(
            build.index("self.header_bar.pack_start(self.settings_btn)"),
            build.index("self.header_bar.pack_start(self.projects_btn)"))
        self.assertIn("open_project_manager_window", build)
        self.assertNotIn('"project_manager", "Project Manager"', settings)
        self.assertNotIn("_dest_project_manager", settings)
        self.assertIn("def open_project_manager_window", session)
        self.assertIn("def open_project_manager", app)
        self.assertIn("def ensure_main_window", app)
        self.assertIn("def _build_editor_in_background", app)
        self.assertIn("GLib.idle_add(self._build_editor_in_background)", app)
        self.assertIn("application=self", app)
        self.assertIn("_on_project_manager_close_request", app)
        self.assertIn("standalone=False", manager)
        # The manager is the root window: closing the editor returns to it,
        # and only closing the manager ends the application.
        self.assertIn("def return_to_project_manager", app)
        self.assertIn("editor.set_visible(False)", app)
        self.assertIn("manager.attach_parent_window(None)", app)
        self.assertIn("self._on_window_destroyed(editor)", app)
        self.assertIn("if not self._main_window_is_visible():", app)
        self.assertIn("GLib.idle_add(self.quit)", app)
        self.assertIn("def _return_to_project_manager", session)
        self.assertIn("self._return_to_project_manager()", session)
        self.assertIn("return_to_project_manager", session)
        self.assertIn("def attach_parent_window", manager)
        self.assertIn("def _host", manager)
        self.assertIn("projects_btn", lock)
        # A standalone manager has no visible editor to reach Settings from,
        # so it carries its own Settings button and opens the window over it.
        self.assertIn("self._standalone = bool(standalone)", manager)
        self.assertIn("if self._standalone:", manager)
        self.assertIn("def _build_settings_button", manager)
        self.assertIn('icon_name="preferences-other-symbolic"', manager)
        self.assertIn("header_bar.pack_start(self.settings_btn)", manager)
        self.assertNotIn("header_bar.pack_end(self.settings_btn)", manager)
        self.assertIn("opener(transient_for=self)", manager)
        self.assertIn("def open_settings_window", session)
        self.assertIn("transient_for=None", settings)
        self.assertIn("transient_for=transient_for", session)

    def test_settings_window_attaches_to_the_main_window(self):
        settings = (REPO_ROOT / "webstudio" / "settings" / "ui" /
                    "window.py").read_text(encoding="utf-8")
        self.assertIn(
            "super().__init__(transient_for=transient_for or parent, modal=True)",
            settings)
        self.assertIn("self.parent_window = parent", settings)

    def test_new_projects_start_without_actions_or_variables(self):
        manager = (REPO_ROOT / "webstudio" / "projects" / "ui" /
                   "manager.py").read_text(encoding="utf-8")
        create = manager[manager.index("def on_create_new_project"):]
        self.assertIn("variables = {}", create)
        self.assertNotIn("parent.default_variables", create)
        self.assertIn(
            "parent._adopt_project(new_filepath, [], variables, config)",
            create)

    def test_project_manager_plays_in_place_with_the_live_run_surface(self):
        manager = (REPO_ROOT / "webstudio" / "projects" / "ui" /
                   "manager.py").read_text(encoding="utf-8")
        run_view = (REPO_ROOT / "webstudio" / "projects" / "ui" /
                    "run_view.py").read_text(encoding="utf-8")
        self.assertIn("ProjectRunHostMixin", manager)
        self.assertIn(
            'self._base_title = "WebStudio" if standalone else "Manage Projects"',
            manager)
        self.assertIn("_base_title", run_view)
        self.assertIn("self._build_project_content()", manager)
        self.assertIn("self._build_bottom_stack()", manager)
        self.assertIn("self.manager_body.append(self._build_bottom_stack())",
                      manager)
        self.assertIn(
            "loaded_state=(actions, project_vars, config, _chat)", manager)

        play_source = manager[
            manager.index("    def on_play_project"):
            manager.index("    def on_open_file_clicked")]
        self.assertNotIn("_finish_project_switch", play_source)
        self.assertNotIn("request_open_project", play_source)
        self.assertIn("load_app_state", play_source)

        self.assertIn("def _enter_run_mode", run_view)
        self.assertIn("def _restore_run_mode", run_view)
        self.assertIn("HeadlessWindow", run_view)
        self.assertIn("execute_actions", run_view)
        self.assertIn("cleanup_run", run_view)
        self.assertIn("load_app_state", run_view)
        self.assertIn("normalize_project_config", run_view)
        self.assertIn("strip_execution_settings", run_view)
        self.assertIn("journal_timeline", run_view)
        self.assertIn("_append_journal", run_view)
        self.assertNotIn("_build_run_actions_list", run_view)
        self.assertIn("running-action", run_view)
        self.assertIn("on_retry_failed_clicked", run_view)
        self.assertIn("on_skip_failed_clicked", run_view)
        self.assertIn("GLib.idle_add", run_view)
        # No browser panel in the manager.
        self.assertNotIn("browser_toggle_btn", run_view)
        self.assertNotIn("_borrow_browser_panel", run_view)
        self.assertNotIn("_return_browser_panel", run_view)
        self.assertNotIn("_sync_browser_toggle", run_view)
        self.assertNotIn("run_split_view", run_view)
        self.assertNotIn("browser_slot", run_view)
        self.assertNotIn("detach_browser_panel", run_view)
        self.assertNotIn("attach_browser_panel", run_view)
        self.assertNotIn("overlay_split_view", run_view)

    def test_browser_panel_recreates_its_last_tab(self):
        tabs = (REPO_ROOT / "webstudio" / "browser" / "ui" /
                "tabs.py").read_text(encoding="utf-8")
        embedded = (REPO_ROOT / "webstudio" / "browser" / "ui" /
                    "embedded.py").read_text(encoding="utf-8")
        self.assertIn("def _ensure_browser_tab", tabs)
        self.assertIn("def on_browser_page_count_changed", tabs)
        self.assertIn("self._ensure_browser_tab()", tabs)
        self.assertIn('"notify::n-pages"', embedded)
        self.assertIn("on_browser_page_count_changed", embedded)
        self.assertIn("_recreating_browser_tabs", tabs)
        self.assertIn("_shutting_down", tabs)

    def test_browser_first_tab_is_seeded_before_panel_opens(self):
        tabs = (REPO_ROOT / "webstudio" / "browser" / "ui" /
                "tabs.py").read_text(encoding="utf-8")
        build = (REPO_ROOT / "webstudio" / "ui" / "shell" /
                 "build.py").read_text(encoding="utf-8")
        self.assertIn("def _seed_browser_tab_on_map", tabs)
        self.assertIn('self.connect("map", self._seed_browser_tab_on_map)',
                      build)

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
        importer = (REPO_ROOT / "webstudio" / "projects" /
                    "importing.py").read_text(encoding="utf-8")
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

    def test_profile_manager_can_create_a_new_profile(self):
        manager = (REPO_ROOT / "webstudio" / "browser" / "ui" /
                   "profile_manager.py").read_text(encoding="utf-8")
        self.assertIn("self.btn_create_profile", manager)
        self.assertIn('label="Create New Profile"', manager)
        self.assertIn("on_create_profile_clicked", manager)
        self.assertIn("browser_profiles.create_profile(cleaned)", manager)
        self.assertIn("import_bar.append(self.btn_create_profile)", manager)

    def test_profile_exchange_uses_webstudio_bundles(self):
        manager = (REPO_ROOT / "webstudio" / "browser" / "ui" /
                   "profile_manager.py").read_text(encoding="utf-8")
        settings = (REPO_ROOT / "webstudio" / "settings" / "ui" / "forms" /
                    "browser_profile" / "profiles.py").read_text(
                        encoding="utf-8")
        helpers = (REPO_ROOT / "webstudio" / "ui" /
                   "file_dialogs.py").read_text(encoding="utf-8")
        self.assertIn("export_to_bundle", manager)
        self.assertIn("import_from_bundle", manager)
        self.assertIn("import_from_bundle", settings)
        self.assertIn("*.webstudio", helpers)
        self.assertNotIn("*.wsp", helpers)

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

    def test_ai_send_button_is_disabled_in_run_mode(self):
        chat = (REPO_ROOT / "webstudio" / "ai" / "ui" /
                "chat_view.py").read_text(encoding="utf-8")
        lock = (REPO_ROOT / "webstudio" / "ui" / "shell" /
                "lock.py").read_text(encoding="utf-8")
        self.assertIn(
            'run_mode = bool(getattr(self, "is_running", False))', chat)
        self.assertIn("button.set_sensitive(stopping or not run_mode)", chat)
        self.assertIn(
            'if text and getattr(self, "is_running", False):', chat)
        self.assertIn(
            'update_ai_send = getattr(self, "_ai_update_send_button", None)',
            lock)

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
        status_bar = (REPO_ROOT / "webstudio" / "ui" / "shell" /
                      "status_bar.py").read_text(encoding="utf-8")
        style = (REPO_ROOT / "webstudio" / "ui" / "shell" /
                 "style_panels.py").read_text(encoding="utf-8")
        runner = (REPO_ROOT / "webstudio" / "ui" / "shell" / "runner.py"
                  ).read_text(encoding="utf-8")
        self.assertEqual(status_bar.count('"status-square-button"'), 3)
        self.assertNotIn(
            'retry_failed_btn.add_css_class("suggested-action")', status_bar)
        self.assertIn(".status-square-button {", style)
        self.assertIn("min-width: 30px;", style)
        self.assertIn("min-height: 30px;", style)
        self.assertIn("host.pause_btn.set_visible(False)", status_bar)
        self.assertIn("self.pause_btn.set_visible(False)", runner)

    def test_status_bar_click_copies_its_visible_text(self):
        status_bar = (REPO_ROOT / "webstudio" / "ui" / "shell" /
                      "status_bar.py").read_text(encoding="utf-8")
        self.assertIn("def current_status_text(bar):", status_bar)
        self.assertIn("def copy_status_text(bar, display=None):", status_bar)
        self.assertIn("Gtk.GestureClick()", status_bar)
        self.assertIn('copy_gesture.set_button(1)', status_bar)
        self.assertIn("scrolled.add_controller(copy_gesture)", status_bar)
        self.assertIn("host.status_bar_box.add_controller(copy_gesture)",
                      status_bar)
        self.assertIn("Click to copy the status text", status_bar)
        self.assertIn('("status_label", "status_marquee")', status_bar)
        self.assertIn(
            '("command_status_label", "command_status_marquee")', status_bar)
        self.assertIn("def _status_bar_clicked(host, x, y, display=None):",
                      status_bar)
        self.assertIn('Adw.Toast.new("Copied status to clipboard")', status_bar)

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
            "if self.mode == self.MODE_PROJECT and not self.is_subflow:",
            layout)
        self.assertIn("page.add(browser_group)", layout)
        self.assertNotIn('cfg["browser"]', config)
        self.assertIn(
            "Execution limits and recovery options are application-wide",
            config)
        self.assertIn("strip_execution_settings(webdriver_config)",
                      persistence)

    def test_debounced_project_saves_write_on_a_worker(self):
        session = (REPO_ROOT / "webstudio" / "ui" / "shell" / "session.py"
                   ).read_text(encoding="utf-8")
        self.assertIn("def _start_background_save", session)
        self.assertIn("def _background_save_worker", session)
        self.assertIn("def _finish_background_save", session)
        self.assertIn("threading.Thread", session)
        self.assertIn("_save_generation", session)
        self.assertIn("_save_synced_generation", session)

    def test_subflow_configure_hides_browser_settings_and_selects_inputs(self):
        build = (REPO_ROOT / "webstudio" / "ui" / "shell" / "build.py"
                 ).read_text(encoding="utf-8")
        layout = (REPO_ROOT / "webstudio" / "settings" / "ui" / "forms" /
                  "browser_profile" / "layout.py").read_text(
                      encoding="utf-8")
        session = (REPO_ROOT / "webstudio" / "ui" / "shell" / "session.py"
                   ).read_text(encoding="utf-8")
        pages = (REPO_ROOT / "webstudio" / "settings" / "ui" / "pages" /
                 "subflows.py").read_text(encoding="utf-8")
        self.assertIn("is_library_path(getattr(win, \"state_file_path\"", build)
        self.assertIn("is_subflow=is_subflow", build)
        self.assertIn("on_subflow_inputs_saved", build)
        self.assertIn("Subflow Inputs", layout)
        self.assertIn("_build_subflow_inputs_group", layout)
        self.assertIn("_sync_subflow_input_switches", layout)
        self.assertIn("Protected Subflow", layout)
        self.assertIn("_build_subflow_description_row", layout)
        self.assertIn("Gtk.TextView", layout)
        self.assertIn("subflow_description_buffer", layout)
        self.assertIn("Protected", pages)
        self.assertIn("on_subflow_protected_saved", build)
        self.assertIn("subflow_description", build)
        self.assertIn("on_subflow_description_saved", build)
        self.assertIn("on_subflow_input_descriptions_saved", build)
        self.assertIn("def on_subflow_inputs_saved", session)
        self.assertIn("def on_subflow_protected_saved", session)
        self.assertIn("def on_subflow_description_saved", session)
        self.assertIn("def on_subflow_input_descriptions_saved", session)
        self.assertIn("_on_subflow_input_description_changed", layout)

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
