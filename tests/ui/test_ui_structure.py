# -*- coding: utf-8 -*-
"""The window stays a composition root made of focused shell modules."""

import ast
import unittest
from pathlib import Path

from tests.support import REPO_ROOT


class WindowStructureTest(unittest.TestCase):
    def test_the_window_class_only_composes_mixins(self):
        path = REPO_ROOT / "isoxya" / "ui" / "shell" / "window.py"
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
            "isoxya/ui/window.py",
            "isoxya/ui/window_actions.py",
            "isoxya/ui/window_runner.py",
            "isoxya/ui/window_sidebar.py",
            "isoxya/ui/actions_list.py",
            "isoxya/ui/variables_list.py",
            "isoxya/ui/ai_panel.py",
        ):
            self.assertFalse(
                (REPO_ROOT / relative).exists(), f"{relative} still exists")

    def test_each_shell_panel_and_browser_package_exists(self):
        for relative in (
            "isoxya/ui/shell/__init__.py",
            "isoxya/ui/panels/__init__.py",
            "isoxya/ui/editor/__init__.py",
            "isoxya/ui/browser/__init__.py",
            "isoxya/ai/browser/__init__.py",
            "isoxya/ui/ai/__init__.py",
            "isoxya/app/events.py",
        ):
            self.assertTrue(
                (REPO_ROOT / relative).is_file(), f"{relative} is missing")

    def test_app_starts_without_opening_a_project(self):
        build = (REPO_ROOT / "isoxya" / "ui" / "shell" / "build.py"
                 ).read_text(encoding="utf-8")
        app = (REPO_ROOT / "isoxya" / "main.py").read_text(encoding="utf-8")
        recent = (REPO_ROOT / "isoxya" / "projects" / "recent.py"
                  ).read_text(encoding="utf-8")
        self.assertIn("self._prepare_empty_project()", build)
        self.assertNotIn("_begin_initial_load", build)
        self.assertNotIn("Loading project", build)
        self.assertNotIn("defer_initial_project_load", app)
        self.assertNotIn("last_project", recent)
        self.assertIn("_a11y_pass_scheduled", app)
        self.assertIn("_a11y_pass_done", app)
        self.assertFalse(
            (REPO_ROOT / "isoxya" / "ui" / "shell" / "loading.py").exists())

    def test_obvious_edits_do_not_show_toasts(self):
        files = {
            "history": REPO_ROOT / "isoxya" / "ui" / "shell" / "history.py",
            "actions": REPO_ROOT / "isoxya" / "ui" / "panels" / "actions.py",
            "variables": (REPO_ROOT / "isoxya" / "ui" / "panels" /
                          "variables.py"),
            "recorder": (REPO_ROOT / "isoxya" / "ui" / "browser" /
                         "recorder.py"),
            "manager": (REPO_ROOT / "isoxya" / "ui" / "projects" /
                        "manager.py"),
            "runner": (REPO_ROOT / "isoxya" / "ui" / "shell" /
                       "runner.py"),
            "palette": (REPO_ROOT / "isoxya" / "ui" / "palette" /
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
            'heading="Execution Failed", run_failure=True',
            sources["runner"])

    def test_application_reset_runs_in_the_background(self):
        lock = (REPO_ROOT / "isoxya" / "ui" / "shell" /
                "lock.py").read_text(encoding="utf-8")
        self.assertIn(
            "from isoxya.ui.dialog_helpers import _run_bg", lock)
        self.assertIn(
            "_run_bg(\n            app_reset.reset_app_data", lock)
        self.assertIn("def _finish_app_reset", lock)
        self.assertNotIn("result = app_reset.reset_app_data()", lock)

    def test_project_manager_is_a_header_window_not_a_settings_page(self):
        build = (REPO_ROOT / "isoxya" / "ui" / "shell" / "build.py"
                 ).read_text(encoding="utf-8")
        settings = (REPO_ROOT / "isoxya" / "ui" / "settings" /
                    "window.py").read_text(encoding="utf-8")
        session = (REPO_ROOT / "isoxya" / "ui" / "shell" /
                   "session.py").read_text(encoding="utf-8")
        closing = (REPO_ROOT / "isoxya" / "ui" / "shell" /
                   "closing.py").read_text(encoding="utf-8")
        app = (REPO_ROOT / "isoxya" / "main.py").read_text(encoding="utf-8")
        manager = (REPO_ROOT / "isoxya" / "ui" / "projects" /
                   "manager.py").read_text(encoding="utf-8")
        lock = (REPO_ROOT / "isoxya" / "ui" / "shell" /
                "lock.py").read_text(encoding="utf-8")

        self.assertIn("self.projects_btn = Gtk.Button", build)
        self.assertIn('icon_name=Icon.PROJECTS', build)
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
        # Closing the editor ends the application when no other window is
        # open, and returns to the project manager when one is.
        self.assertIn("def close_editor", app)
        self.assertIn("def _other_windows_open", app)
        self.assertIn("def return_to_project_manager", app)
        self.assertIn("editor.set_visible(False)", app)
        self.assertIn("manager.attach_parent_window(None)", app)
        self.assertIn("self._on_window_destroyed(editor)", app)
        self.assertIn("if not self._main_window_is_visible():", app)
        self.assertIn("GLib.idle_add(self._leave_application)", app)
        self.assertIn("def _leave_application", app)
        self.assertIn("self.quit()", app)
        self.assertIn("def _return_to_project_manager", closing)
        self.assertIn("self._return_to_project_manager()", closing)
        self.assertIn("return_to_project_manager", closing)
        self.assertIn("def attach_parent_window", manager)
        self.assertIn("def _host", manager)
        self.assertIn("projects_btn", lock)
        # A standalone manager has no visible editor to reach Settings from,
        # so it carries its own Settings button and opens the window over it.
        self.assertIn("self._standalone = bool(standalone)", manager)
        self.assertIn("if self._standalone:", manager)
        self.assertIn("def _build_settings_button", manager)
        self.assertIn('icon_name=Icon.APP_SETTINGS', manager)
        self.assertIn("header_bar.pack_start(self.settings_btn)", manager)
        self.assertNotIn("header_bar.pack_end(self.settings_btn)", manager)
        self.assertIn("return opener()", manager)
        self.assertIn("def open_settings_window", session)
        self.assertNotIn("super().__init__(transient_for", settings)
        opening = session[session.index("def open_settings_window"):]
        opening = opening[:opening.index("def _schedule_settings_onboarding")]
        self.assertNotIn("transient_for", opening)

    def test_settings_window_is_independent_but_owned_by_the_editor(self):
        settings = (REPO_ROOT / "isoxya" / "ui" / "settings" /
                    "window.py").read_text(encoding="utf-8")
        self.assertIn("super().__init__()", settings)
        self.assertNotIn("modal=True", settings)
        self.assertIn("self.set_application(application)", settings)
        self.assertIn("self.set_destroy_with_parent(True)", settings)
        self.assertIn("self.parent_window = parent", settings)
        self.assertIn("self._isoxya_editor_owned = parent", settings)

    def test_detached_panels_are_independent_windows(self):
        sidebar = (REPO_ROOT / "isoxya" / "ui" / "shell" /
                   "sidebar.py").read_text(encoding="utf-8")
        self.assertNotIn("Adw.Window(transient_for=self)", sidebar)
        self.assertIn("self._prepare_detached_window(", sidebar)
        self.assertIn("window.set_application(application)", sidebar)
        self.assertIn("window.set_modal(False)", sidebar)
        self.assertIn("window.set_destroy_with_parent(True)", sidebar)
        self.assertIn("window._isoxya_editor_owned = self", sidebar)

    def test_independent_windows_can_move_freely_but_close_with_the_editor(self):
        app = (REPO_ROOT / "isoxya" / "main.py").read_text(encoding="utf-8")
        manager = (REPO_ROOT / "isoxya" / "ui" / "projects" /
                   "manager.py").read_text(encoding="utf-8")
        self.assertIn("def _close_editor_owned_windows", app)
        self.assertIn('getattr(window, "_isoxya_editor_owned", None)', app)
        self.assertIn("if window.get_transient_for() is editor:", app)
        self.assertNotIn("super().__init__(transient_for=parent, modal=True)",
                         manager)
        self.assertIn("self.set_application(application)", manager)

    def test_new_projects_start_without_actions_or_variables(self):
        manager = (REPO_ROOT / "isoxya" / "ui" / "projects" /
                   "manager.py").read_text(encoding="utf-8")
        create = manager[manager.index("def on_create_new_project"):]
        self.assertIn("variables = {}", create)
        self.assertNotIn("parent.default_variables", create)
        self.assertIn(
            "parent._adopt_project(new_filepath, [], variables, config)",
            create)

    def test_project_manager_shows_each_run_on_its_own_card(self):
        root = REPO_ROOT / "isoxya" / "ui" / "projects"
        manager = (root / "manager.py").read_text(encoding="utf-8")
        cards = (root / "run_cards.py").read_text(encoding="utf-8")
        self.assertIn("ProjectRunCardsMixin", manager)
        self.assertIn(
            'self._base_title = "Isoxya" if standalone else "Manage Projects"',
            manager)
        self.assertIn("self._build_project_content()", manager)
        self.assertIn("self.manager_body.append(self.build_bottom_bar())",
                      manager)
        self.assertIn("self._decorate_run_card(row, filepath)", manager)
        self.assertIn("_registry.start(filepath)", cards)

        # Playing runs in the background: it neither opens the project nor
        # reads it in the window.
        self.assertNotIn("_finish_project_switch", cards)
        self.assertNotIn("request_open_project", cards)
        self.assertNotIn("load_app_state", cards)

        # The run itself lives in the session, not in the window.
        session = (REPO_ROOT / "isoxya" / "runs" /
                   "session.py").read_text(encoding="utf-8")
        launch = (REPO_ROOT / "isoxya" / "runs" /
                  "launch.py").read_text(encoding="utf-8")
        self.assertIn("HeadlessWindow", session)
        self.assertIn("execute_actions", session)
        self.assertIn("cleanup_run", session)
        self.assertIn("load_app_state", launch)
        self.assertIn("normalize_project_config", launch)
        self.assertIn("strip_execution_settings", launch)
        self.assertIn("_render_card", cards)
        self.assertNotIn("_build_run_actions_list", cards)

    def test_browser_panel_recreates_its_last_tab(self):
        tabs = (REPO_ROOT / "isoxya" / "ui" / "browser" /
                "tabs.py").read_text(encoding="utf-8")
        embedded = (REPO_ROOT / "isoxya" / "ui" / "browser" /
                    "embedded.py").read_text(encoding="utf-8")
        self.assertIn("def _ensure_browser_tab", tabs)
        self.assertIn("def on_browser_page_count_changed", tabs)
        self.assertIn("self._ensure_browser_tab()", tabs)
        self.assertIn('"notify::n-pages"', embedded)
        self.assertIn("on_browser_page_count_changed", embedded)
        self.assertIn("_recreating_browser_tabs", tabs)
        self.assertIn("_shutting_down", tabs)

    def test_eyedropper_selector_menu_only_changes_the_picker(self):
        embedded = (REPO_ROOT / "isoxya" / "ui" / "browser" /
                    "embedded.py").read_text(encoding="utf-8")
        recorder = (REPO_ROOT / "isoxya" / "ui" / "browser" /
                    "recorder.py").read_text(encoding="utf-8")
        frame = (REPO_ROOT / "isoxya" / "ui" / "browser" /
                 "frame_scripts.py").read_text(encoding="utf-8")
        self.assertIn("eyedropper_selector_btn", embedded)
        self.assertIn("_toggle_eyedropper_selector_menu", embedded)
        self.assertIn("_pick_eyedropper_selector", recorder)
        self.assertIn("eyedropper_method=self._current_eyedropper_selector()",
                      recorder)
        self.assertIn('config.get("default_selector"', recorder)
        self.assertIn("window.__eyedropperBy", frame)

    def test_coordinate_picker_tool_has_axis_menu_and_copies_value(self):
        icon_names = (REPO_ROOT / "isoxya" / "icon_names.py").read_text(
            encoding="utf-8")
        embedded = (REPO_ROOT / "isoxya" / "ui" / "browser" /
                    "embedded.py").read_text(encoding="utf-8")
        recorder = (REPO_ROOT / "isoxya" / "ui" / "browser" /
                    "recorder.py").read_text(encoding="utf-8")
        tabs = (REPO_ROOT / "isoxya" / "ui" / "browser" /
                "tabs.py").read_text(encoding="utf-8")
        frame = (REPO_ROOT / "isoxya" / "ui" / "browser" /
                 "frame_scripts.py").read_text(encoding="utf-8")
        styles = (REPO_ROOT / "isoxya" / "ui" / "shell" /
                  "style_panels.py").read_text(encoding="utf-8")
        icon_path = (REPO_ROOT / "assets" / "icons" / "Isoxya" /
                     "symbolic" / "actions" /
                     "crosshair-symbolic.svg")
        self.assertIn('CROSSHAIR = "crosshair-symbolic"', icon_names)
        self.assertTrue(icon_path.is_file())
        icon_svg = icon_path.read_text(encoding="utf-8")
        self.assertIn("M 11 8 L 5 8 M 8 5 L 8 11", icon_svg)
        self.assertIn("foreground-stroke", icon_svg)
        self.assertIn("Icon.CROSSHAIR", embedded)
        self.assertIn("coordinate_picker_btn", embedded)
        self.assertIn("coordinate_picker_axis_btn", embedded)
        self.assertIn("browser_page_overlay = Gtk.Overlay()", embedded)
        self.assertIn("coordinate_picker_overlay_canvas", embedded)
        self.assertIn("coordinate_picker_overlay_bar", embedded)
        self.assertIn("coordinate_picker_overlay_labels", embedded)
        self.assertIn('("x", "X:0.0")', embedded)
        self.assertIn('("y", "Y:0.0")', embedded)
        self.assertIn("Gtk.EventControllerMotion()", embedded)
        self.assertIn("on_coordinate_picker_overlay_motion", embedded)
        self.assertIn("Gtk.EventControllerKey()", embedded)
        self.assertIn("on_coordinate_picker_key_pressed", embedded)
        self.assertIn("Gtk.PropagationPhase.CAPTURE", embedded)
        for removed in ("Prs", "Size:1.0", "P: 1 / 1", "Xv:0.0", "Yv:0.0"):
            self.assertNotIn(removed, embedded)
        self.assertNotIn("coordinate_picker_banner_revealer", embedded)
        self.assertIn("_toggle_coordinate_picker_axis_menu", embedded)
        self.assertIn("_refresh_coordinate_picker_button", embedded)
        self.assertIn("COORDINATE_PICKER_AXES = (\"X\", \"Y\")", recorder)
        self.assertIn("_pick_coordinate_picker_axis", recorder)
        self.assertIn("on_coordinate_picker_key_pressed", recorder)
        self.assertIn("active_browser_tool", recorder)
        self.assertIn("BROWSER_TOOLS", recorder)
        self.assertIn("def _set_active_browser_tool", recorder)
        self.assertIn('force_fixed("coordinate picking")', recorder)
        self.assertNotIn("coordinate_picker_banner_revealer", recorder)
        self.assertIn("_set_coordinate_picker_overlay_active", recorder)
        self.assertIn("_update_coordinate_picker_overlay_point", recorder)
        self.assertIn("def on_coordinate_received", recorder)
        self.assertIn("clipboard.set(str(value))", recorder)
        self.assertIn("coordinateHandler", tabs)
        self.assertIn("coordinateHandler", frame)
        self.assertIn(".coordinate-picker-overlay-bar", styles)
        self.assertIn(".coordinate-picker-overlay-cell-active", styles)
        self.assertNotIn(".coordinate-picker-overlay-cell-red", styles)
        self.assertNotIn(".coordinate-picker-banner", styles)
        overlay = (REPO_ROOT / "isoxya" / "ui" / "browser" /
                   "coordinate_overlay.py").read_text(encoding="utf-8")
        self.assertIn("def _set_coordinate_picker_overlay_active", overlay)
        self.assertIn("def on_coordinate_picker_overlay_motion", overlay)
        self.assertIn("def _sync_coordinate_picker_overlay_axis", overlay)
        self.assertIn("coordinate-picker-overlay-cell-active", overlay)
        self.assertIn("coordinate_picker_overlay_widget_point", overlay)
        for removed in ("P: 1 / 1", "Xv", "Yv", "Prs", "Size:"):
            self.assertNotIn(removed, overlay)
        self.assertIn("cursor: crosshair !important", frame)
        self.assertNotIn("data:image/svg+xml", frame)
        self.assertNotIn("__isoxya_coordinate_picker_ui", frame)

    def test_browser_capture_tools_share_one_active_state(self):
        recorder = (REPO_ROOT / "isoxya" / "ui" / "browser" /
                    "recorder.py").read_text(encoding="utf-8")
        build = (REPO_ROOT / "isoxya" / "ui" / "shell" /
                 "build.py").read_text(encoding="utf-8")
        for marker in (
                "BROWSER_TOOL_RECORDER",
                "BROWSER_TOOL_EYEDROPPER",
                "BROWSER_TOOL_COORDINATE_PICKER",
                "def active_browser_tool",
                "def _set_active_browser_tool",
                "self.active_browser_tool = tool",
                "def on_coordinate_picker_key_pressed"):
            self.assertIn(marker, recorder)
        for old_assignment in (
                "self.is_recording =",
                "self.eyedropper_active =",
                "self.coordinate_picker_active ="):
            self.assertNotIn(old_assignment, recorder)
        self.assertIn("self.active_browser_tool = None", build)

    def test_recorder_mode_menu_only_changes_the_record_mode(self):
        embedded = (REPO_ROOT / "isoxya" / "ui" / "browser" /
                    "embedded.py").read_text(encoding="utf-8")
        recorder = (REPO_ROOT / "isoxya" / "ui" / "browser" /
                    "recorder.py").read_text(encoding="utf-8")
        self.assertIn("record_mode_btn", embedded)
        self.assertIn("_toggle_record_mode_menu", embedded)
        self.assertIn("Gtk.Button(icon_name=Icon.RECORD)", embedded)
        self.assertIn("RECORDER_MODE_NORMAL", recorder)
        self.assertIn("RECORDER_MODE_COORDINATES", recorder)
        self.assertIn("_pick_recorder_mode", recorder)
        self.assertIn('preferences["recorder_mode"] = mode', recorder)
        self.assertIn("_force_fixed_browser_viewport", recorder)
        self.assertIn('force_fixed("coordinate recording")', recorder)

    def test_coordinate_mode_locks_the_panel_viewport(self):
        recorder = (REPO_ROOT / "isoxya" / "ui" / "browser" /
                    "recorder.py").read_text(encoding="utf-8")
        viewport = (REPO_ROOT / "isoxya" / "ui" / "browser" /
                    "viewport.py").read_text(encoding="utf-8")
        self.assertIn("def _recorder_locks_fixed_viewport", recorder)
        self.assertIn("RECORDER_MODE_COORDINATES", recorder)
        self.assertIn("refresh_viewport = getattr(", recorder)
        self.assertIn("def _browser_viewport_locked_to_fixed", viewport)
        self.assertIn("_browser_viewport_locked_to_fixed()", viewport)
        self.assertIn("def on_browser_viewport_btn_toggled", viewport)
        self.assertIn(
            "Coordinates mode requires the 1024 × 720 browser ", viewport)
        self.assertIn(
            "Switch the recorder to Normal mode to use the ", viewport)

    def test_recorder_settings_offer_the_hard_actions(self):
        page = (REPO_ROOT / "isoxya" / "ui" / "settings" / "pages" /
                "recorder.py").read_text(encoding="utf-8")
        for name in ("Click_Coordinates", "Hover_Coordinates", "Press_Keys",
                     "Drag_and_Drop_Coordinates"):
            self.assertIn(f'("{name}",', page)

    def test_hard_actions_warn_outside_the_fixed_viewport(self):
        runner = (REPO_ROOT / "isoxya" / "ui" / "shell" /
                  "runner.py").read_text(encoding="utf-8")
        warning = (REPO_ROOT / "isoxya" / "ui" / "shell" /
                   "run_viewport_warning.py").read_text(encoding="utf-8")
        self.assertIn("viewport_warning_actions(", runner)
        self.assertIn("present_viewport_warning(", runner)
        self.assertIn("BROWSER_HARD_ACTIONS_GROUP", warning)
        self.assertIn('heading="Use the Fixed Browser Viewport?"', warning)
        self.assertIn('dialog.add_response("run", "Run Anyway")', warning)
        self.assertIn(
            'dialog.add_response("fixed", "Use 1024 × 720 and Run")', warning)
        self.assertIn('force_fixed("hard browser actions")', warning)

    def test_coordinate_recorder_writes_hard_actions(self):
        recorder = (REPO_ROOT / "isoxya" / "ui" / "browser" /
                    "recorder.py").read_text(encoding="utf-8")
        recorder_event = (REPO_ROOT / "isoxya" / "ui" / "browser" /
                          "recorder_event.py").read_text(encoding="utf-8")
        frame = (REPO_ROOT / "isoxya" / "ui" / "browser" /
                 "frame_scripts.py").read_text(encoding="utf-8")
        for name in ("Click_Coordinates", "Hover_Coordinates", "Press_Keys",
                     "Drag_and_Drop_Coordinates"):
            self.assertIn(f'"name": "{name}"', recorder_event)
        self.assertIn("coordinate_mode", recorder)
        self.assertIn("coordinates=coordinates", recorder)
        self.assertIn('"x": x,', recorder_event)
        self.assertIn('"source_x": sx,', recorder_event)
        self.assertNotIn('"offset": f"{sx}, {sy}"', recorder_event)
        self.assertIn("__isoxyaCoordinates", frame)
        self.assertIn("x: point.x, y: point.y", frame)

    def test_browser_first_tab_is_seeded_before_panel_opens(self):
        tabs = (REPO_ROOT / "isoxya" / "ui" / "browser" /
                "tabs.py").read_text(encoding="utf-8")
        build = (REPO_ROOT / "isoxya" / "ui" / "shell" /
                 "build.py").read_text(encoding="utf-8")
        self.assertIn("def _seed_browser_tab_on_map", tabs)
        self.assertIn('self.connect("map", self._seed_browser_tab_on_map)',
                      build)

    def test_project_import_and_export_run_off_the_ui_thread(self):
        for relative in (
            "isoxya/ui/projects/import_project.py",
            "isoxya/ui/projects/export_dialog.py",
        ):
            source = (REPO_ROOT / relative).read_text(encoding="utf-8")
            self.assertIn("_run_bg(", source, relative)

    def test_import_and_export_offer_an_ai_chat_choice(self):
        export = (REPO_ROOT / "isoxya" / "ui" / "projects" /
                  "export_dialog.py").read_text(encoding="utf-8")
        importer = (REPO_ROOT / "isoxya" / "projects" /
                    "importing.py").read_text(encoding="utf-8")
        prompt = (REPO_ROOT / "isoxya" / "ui" / "browser" /
                  "profile_prompt.py").read_text(encoding="utf-8")
        self.assertIn("AI chat", export)
        self.assertIn("include_chat", export)
        self.assertIn("project_has_chat", importer)
        self.assertIn("include_chat", importer)
        self.assertIn("Import AI chat", prompt)
        self.assertIn("has_chat", prompt)

    def test_project_export_worker_captures_its_destination_path(self):
        export = (REPO_ROOT / "isoxya" / "ui" / "projects" /
                  "export_dialog.py").read_text(encoding="utf-8")
        self.assertIn("def _export_to(self, path):", export)
        self.assertIn("profile = (self._profile_pair()", export)
        self.assertIn(
            "export_bundle(\n                self.filepath, path, profile,",
            export)
        self.assertNotIn("subflow_checks", export)

    def test_profile_selection_syncs_after_the_dropdown_event(self):
        config = (REPO_ROOT / "isoxya" / "ui" / "settings" / "forms" /
                  "browser_profile" / "config.py").read_text(encoding="utf-8")
        profiles = (REPO_ROOT / "isoxya" / "ui" / "settings" / "forms" /
                    "browser_profile" / "profiles.py").read_text(
                        encoding="utf-8")
        self.assertIn("self._schedule_sync_from_window()", config)
        self.assertIn("GLib.idle_add(", config)
        self.assertIn("model_changed = ", profiles)
        self.assertIn("if model_changed:", profiles)

    def test_profile_manager_uses_standard_settings_page_margins(self):
        manager = (REPO_ROOT / "isoxya" / "ui" / "browser" /
                   "profile_manager.py").read_text(encoding="utf-8")
        self.assertIn("page = Adw.PreferencesPage()", manager)
        self.assertIn("self.profiles_group = Adw.PreferencesGroup()", manager)
        self.assertNotIn("content_box.set_margin_start(18)", manager)
        self.assertNotIn("content_box.set_margin_end(18)", manager)

    def test_profile_manager_can_create_a_new_profile(self):
        manager = (REPO_ROOT / "isoxya" / "ui" / "browser" /
                   "profile_manager.py").read_text(encoding="utf-8")
        self.assertIn("self.btn_create_profile", manager)
        self.assertIn('label="Create New Profile"', manager)
        self.assertIn("on_create_profile_clicked", manager)
        self.assertIn("browser_profiles.create_profile(cleaned)", manager)
        self.assertIn("import_bar.append(self.btn_create_profile)", manager)

    def test_profile_exchange_uses_isoxya_bundles(self):
        manager = (REPO_ROOT / "isoxya" / "ui" / "browser" /
                   "profile_manager.py").read_text(encoding="utf-8")
        settings = (REPO_ROOT / "isoxya" / "ui" / "settings" / "forms" /
                    "browser_profile" / "profiles.py").read_text(
                        encoding="utf-8")
        helpers = (REPO_ROOT / "isoxya" / "ui" /
                   "file_dialogs.py").read_text(encoding="utf-8")
        self.assertIn("export_to_bundle", manager)
        self.assertIn("import_from_bundle", manager)
        self.assertIn("import_from_bundle", settings)
        self.assertIn("*.isy", helpers)
        self.assertNotIn("*.wsp", helpers)

    def test_variable_edit_controls_are_not_built_in_run_mode(self):
        editor = (REPO_ROOT / "isoxya" / "ui" / "editor" /
                  "variables.py").read_text(encoding="utf-8")
        self.assertIn(
            'run_mode = getattr(window, "is_running", False)', editor)
        self.assertIn("if not run_mode:", editor)
        self.assertIn("drag_handle = None", editor)
        self.assertIn("if drag_handle is not None:", editor)
        self.assertIn("Icon.DELETE", editor)
        self.assertIn("r.set_reveal_child(True)", editor)

    def test_ai_send_button_queues_a_message_in_run_mode(self):
        chat = (REPO_ROOT / "isoxya" / "ui" / "ai" /
                "chat_view.py").read_text(encoding="utf-8")
        lock = (REPO_ROOT / "isoxya" / "ui" / "shell" /
                "lock.py").read_text(encoding="utf-8")
        self.assertIn(
            'run_mode = bool(getattr(self, "is_running", False))', chat)
        self.assertIn(
            "button.set_sensitive(bool(has_text) or stopping or not run_mode)",
            chat)
        self.assertIn('"Send while the automation is running"', chat)
        self.assertIn(
            'update_ai_send = getattr(self, "_ai_update_send_button", None)',
            lock)

    def test_variables_panel_accepts_files_dragged_from_other_apps(self):
        panel = (REPO_ROOT / "isoxya" / "ui" / "panels" /
                 "variables.py").read_text(encoding="utf-8")
        editor = (REPO_ROOT / "isoxya" / "ui" / "editor" /
                  "variables.py").read_text(encoding="utf-8")
        dnd = (REPO_ROOT / "isoxya" / "ui" /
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
        lock = (REPO_ROOT / "isoxya" / "ui" / "shell" / "lock.py"
                ).read_text(encoding="utf-8")
        self.assertIn('search_btn = getattr(self, "search_btn", None)', lock)
        self.assertIn("search_btn.set_sensitive(interactive)", lock)
        self.assertIn(
            'configure_view = getattr(self, "configure_view", None)', lock)
        self.assertIn("configure_view.set_sensitive(interactive)", lock)

    def test_configure_view_sits_left_of_edit(self):
        build = (REPO_ROOT / "isoxya" / "ui" / "shell" / "build.py"
                 ).read_text(encoding="utf-8")
        settings = (REPO_ROOT / "isoxya" / "ui" / "settings" /
                    "window.py").read_text(encoding="utf-8")
        self.assertIn(
            'self.settings_btn = Gtk.Button(icon_name=Icon.APP_SETTINGS)',
            build)
        self.assertIn('icon_name=Icon.SETTINGS', build)
        self.assertLess(
            build.index("append(self.view_configure_btn)"),
            build.index("append(self.view_edit_btn)"))
        self.assertIn('self.show_center_view("configure")', build)
        self.assertNotIn('"project_settings", "Project Settings"', settings)

    def test_center_view_switcher_uses_feature_icons(self):
        build = (REPO_ROOT / "isoxya" / "ui" / "shell" / "build.py"
                 ).read_text(encoding="utf-8")
        for name in ("Icon.SETTINGS", "Icon.ACTIONS", "Icon.GRAPH", "Icon.AI"):
            self.assertIn(f"icon_name={name}", build)
        for label in ("Edit", "Graph", "Prompt"):
            self.assertNotIn(f'Gtk.ToggleButton(label="{label}")', build)

    def test_journal_and_history_are_shared_by_both_center_views(self):
        build = (REPO_ROOT / "isoxya" / "ui" / "shell" / "build.py"
                 ).read_text(encoding="utf-8")
        status = (REPO_ROOT / "isoxya" / "ui" / "shell" / "status_bar.py"
                  ).read_text(encoding="utf-8")
        history = (REPO_ROOT / "isoxya" / "ui" / "shell" / "history.py"
                   ).read_text(encoding="utf-8")
        self.assertIn(
            "main_content_box.append(self.journal_revealer)", build)
        self.assertIn(
            "main_content_box.append(self.command_history_revealer)", build)
        self.assertIn(
            "main_content_box.append(self.browser_log_revealer)", build)
        self.assertNotIn(
            "self.actions_view.append(self.journal_revealer)", build)
        self.assertNotIn(
            "self.actions_view.append(self.command_history_revealer)", build)
        self.assertNotIn(
            "self.actions_view.append(self.browser_log_revealer)", build)
        self.assertNotIn('show_center_view("actions")', status)
        self.assertNotIn('show_center_view("actions")', history)

    def test_browser_log_and_status_live_in_the_editor_status_bar(self):
        build = (REPO_ROOT / "isoxya" / "ui" / "shell" / "build.py"
                 ).read_text(encoding="utf-8")
        status = (REPO_ROOT / "isoxya" / "ui" / "shell" / "status_bar.py"
                  ).read_text(encoding="utf-8")
        embedded = (REPO_ROOT / "isoxya" / "ui" / "browser" /
                    "embedded.py").read_text(encoding="utf-8")
        panel = (REPO_ROOT / "isoxya" / "ui" / "browser" / "panel.py"
                 ).read_text(encoding="utf-8")
        styles = (REPO_ROOT / "isoxya" / "ui" / "shell" /
                  "style_panels.py").read_text(encoding="utf-8")
        self.assertIn('title="Browser Log"', build)
        self.assertIn("build_bottom_console(", build)
        self.assertIn("self.browser_log_revealer", build)
        self.assertIn("main_content_box.append(self.browser_log_revealer)",
                      build)
        self.assertIn(
            "host.browser_log_btn = Gtk.Button(icon_name=Icon.GLOBE)",
            status)
        self.assertIn("host.status_bar_box.append(host.browser_log_btn)",
                      status)
        self.assertNotIn("browser_status_lbl", status)
        self.assertNotIn("browser_status_marquee", status)
        self.assertNotIn("browser_status_lbl", panel)
        self.assertIn("command_status_label", panel)
        self.assertNotIn("browser_expand_log_btn", embedded)
        self.assertNotIn("browser_status_lbl", embedded)
        self.assertNotIn("browser_log_revealer", embedded)
        self.assertIn("def on_browser_log_clicked", panel)
        self.assertIn("BottomConsoleRow", panel)
        self.assertIn(".browser-log-panel", styles)
        self.assertIn(".browser-log-title", styles)
        self.assertIn(".browser-log-status", styles)
        self.assertIn(".browser-log-list row", styles)
        self.assertNotIn(".browser-status {", styles)

    def test_command_history_has_a_header_bar_and_empty_status(self):
        build = (REPO_ROOT / "isoxya" / "ui" / "shell" / "build.py"
                 ).read_text(encoding="utf-8")
        history = (REPO_ROOT / "isoxya" / "ui" / "shell" / "history.py"
                   ).read_text(encoding="utf-8")
        style = (REPO_ROOT / "isoxya" / "ui" / "shell" /
                 "style_panels.py").read_text(encoding="utf-8")
        self.assertIn('title="Command History"', build)
        self.assertIn('empty_status="No commands yet"', build)
        self.assertIn("build_bottom_console(", build)
        self.assertIn("self.command_history_title_label", build)
        self.assertIn("self.command_history_status_label", build)
        self.assertIn("self._set_command_history_status(entries)", history)
        self.assertNotIn("_empty_command_history_row", history)
        self.assertIn(".command-history-title", style)
        self.assertIn(".command-history-status", style)
        self.assertNotIn(".command-history-empty", style)

    def test_run_control_buttons_are_square_and_neutral(self):
        status_bar = (REPO_ROOT / "isoxya" / "ui" / "shell" /
                      "status_bar.py").read_text(encoding="utf-8")
        style = (REPO_ROOT / "isoxya" / "ui" / "shell" /
                 "style_panels.py").read_text(encoding="utf-8")
        runner = (REPO_ROOT / "isoxya" / "ui" / "shell" / "runner.py"
                  ).read_text(encoding="utf-8")
        self.assertEqual(status_bar.count('"status-square-button"'), 3)
        self.assertNotIn(
            'retry_failed_btn.add_css_class("suggested-action")', status_bar)
        self.assertIn(".status-square-button {", style)
        self.assertIn("min-width: 30px;", style)
        self.assertIn("min-height: 30px;", style)
        self.assertIn("host.pause_btn.set_visible(False)", status_bar)
        self.assertIn("self.pause_btn.set_visible(False)", runner)

    def test_action_group_text_uses_normal_foreground_over_colored_tints(self):
        style = (REPO_ROOT / "isoxya" / "ui" / "shell" /
                 "style_panels.py").read_text(encoding="utf-8")
        start = style.index("/* Action groups look like")
        group_block = style[start:style.index(".var-row:hover", start)]
        lines = {line.strip() for line in group_block.splitlines()}
        self.assertIn("color: @window_fg_color;", lines)
        for token in ("@accent_color", "@success_color", "@error_color",
                      "@warning_color", "@purple_3", "@orange_3"):
            self.assertNotIn(f"color: {token};", lines)
            self.assertIn(
                f"background-color: alpha({token}, 0.18);", lines)
        for color in ("blue", "green", "red", "yellow", "purple", "orange",
                      "pink", "teal"):
            self.assertIn(f".action-group-{color} {{", group_block)

    def test_status_bar_click_copies_its_visible_text(self):
        status_bar = (REPO_ROOT / "isoxya" / "ui" / "shell" /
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

    def test_configure_page_separates_identity_browser_and_run_behavior(self):
        layout = (REPO_ROOT / "isoxya" / "ui" / "settings" / "forms" /
                  "browser_profile" / "layout.py").read_text(
                      encoding="utf-8")
        automatic = (REPO_ROOT / "isoxya" / "ui" / "settings" / "forms" /
                     "browser_profile" / "automatic_runs.py").read_text(
                         encoding="utf-8")
        for title in ("Project", "Subflow", "Browser", "Action Defaults",
                      "Run Behavior", "When a Run Fails",
                      "When a Run Succeeds", "Notifications"):
            self.assertIn(f'"{title}"', layout)
        self.assertIn('set_title("Automatic Runs")', automatic)
        self.assertIn('set_title("Automatic Runs Are Paused")', automatic)
        self.assertIn("InlineTriggerEditor", automatic)
        self.assertNotIn("TriggerEditorDialog", automatic)
        self.assertIn("def flush_pending_trigger_edits", automatic)
        self.assertIn("def discard_pending_trigger_edits", automatic)
        closing = (REPO_ROOT / "isoxya" / "ui" / "shell" /
                   "closing.py").read_text(encoding="utf-8")
        self.assertIn("def _flush_pending_configure_edits", closing)
        self.assertIn("def _discard_pending_configure_edits", closing)
        build = (REPO_ROOT / "isoxya" / "ui" / "shell" /
                 "build.py").read_text(encoding="utf-8")
        self.assertIn("same_project", build)
        self.assertIn("_flush_pending_configure_edits", build)
        self.assertIn("_discard_pending_configure_edits", build)
        self.assertIn("page.add(project_group)", layout)
        self.assertIn("page.add(browser_group)", layout)
        self.assertIn("page.add(behavior_group)", layout)
        self.assertIn("page.add(notifications_group)", layout)
        self.assertIn("page.add(self.subflow_call_group)", layout)
        self.assertIn("page.add(self.subflow_inputs_group)", layout)
        self.assertIn("page.add(selector_group)", layout)
        self.assertLess(
            layout.index("page.add(project_group)"),
            layout.index("page.add(browser_group)"))
        self.assertLess(
            layout.index("page.add(browser_group)"),
            layout.index("self._build_trigger_group(page)"))
        self.assertLess(
            layout.index("self._build_trigger_group(page)"),
            layout.index("page.add(behavior_group)"))
        self.assertLess(
            layout.index("page.add(behavior_group)"),
            layout.index("page.add(notifications_group)"))

    def test_execution_settings_live_only_in_preferences(self):
        layout = (REPO_ROOT / "isoxya" / "ui" / "settings" / "forms" /
                  "browser_profile" / "layout.py").read_text(
                      encoding="utf-8")
        config = (REPO_ROOT / "isoxya" / "ui" / "settings" / "forms" /
                  "browser_profile" / "config.py").read_text(
                      encoding="utf-8")
        persistence = (REPO_ROOT / "isoxya" / "projects" / "core" / "persistence" /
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
        session = (REPO_ROOT / "isoxya" / "ui" / "shell" / "session.py"
                   ).read_text(encoding="utf-8")
        self.assertIn("def _start_background_save", session)
        self.assertIn("def _background_save_worker", session)
        self.assertIn("def _finish_background_save", session)
        self.assertIn("threading.Thread", session)
        self.assertIn("_save_generation", session)
        self.assertIn("_save_synced_generation", session)

    def test_subflow_configure_hides_browser_settings_and_selects_inputs(self):
        build = (REPO_ROOT / "isoxya" / "ui" / "shell" / "build.py"
                 ).read_text(encoding="utf-8")
        layout = (REPO_ROOT / "isoxya" / "ui" / "settings" / "forms" /
                  "browser_profile" / "layout.py").read_text(
                      encoding="utf-8")
        subflow_call = (
            REPO_ROOT / "isoxya" / "ui" / "settings" / "forms" /
            "browser_profile" / "subflow_call.py").read_text(
                encoding="utf-8")
        session = (REPO_ROOT / "isoxya" / "ui" / "shell" /
                   "subflow_settings.py").read_text(encoding="utf-8")
        self.assertIn("win.editing_subflow()", build)
        self.assertIn("is_subflow=is_subflow", build)
        self.assertIn("on_subflow_inputs_saved", build)
        self.assertIn("Subflow Inputs", layout)
        self.assertIn("_build_subflow_inputs_group", layout)
        self.assertIn("_sync_subflow_input_switches", layout)
        self.assertNotIn("Protected Subflow", layout)
        self.assertNotIn("subflow_protected", layout)
        self.assertIn("_build_subflow_description_row", layout)
        self.assertIn("Gtk.TextView", layout)
        self.assertIn("subflow_description_buffer", layout)
        self.assertIn("Separate Tab Resolution", subflow_call)
        self.assertIn("on_subflow_resolution_applied", subflow_call)
        self.assertIn("subflow_resolution", subflow_call)
        self.assertIn("subflow_resolution", build)
        self.assertIn("subflow_description", build)
        self.assertIn("on_subflow_description_saved", build)
        self.assertIn("on_subflow_input_descriptions_saved", build)
        self.assertIn("on_subflow_resolution_saved", build)
        self.assertIn("def on_subflow_inputs_saved", session)
        self.assertIn("def on_subflow_resolution_saved", session)
        self.assertIn("def on_subflow_description_saved", session)
        self.assertIn("def on_subflow_input_descriptions_saved", session)
        self.assertIn("_on_subflow_input_description_changed", layout)
        self.assertIn(
            "else:\n"
            "                page.add(browser_group)\n"
            "                self._build_trigger_group(page)\n"
            "                page.add(behavior_group)\n"
            "                page.add(notifications_group)",
            layout)

    def test_debug_options_hide_breakpoints_and_run_reports(self):
        build = (REPO_ROOT / "isoxya" / "ui" / "shell" / "build.py"
                 ).read_text(encoding="utf-8")
        editor = (REPO_ROOT / "isoxya" / "ui" / "editor" / "actions.py"
                  ).read_text(encoding="utf-8")
        report = (REPO_ROOT / "isoxya" / "ui" / "shell" / "report.py"
                  ).read_text(encoding="utf-8")
        settings = (REPO_ROOT / "isoxya" / "ui" / "settings" / "forms" /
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
        panel = (REPO_ROOT / "isoxya" / "ui" / "panels" / "actions.py"
                 ).read_text(encoding="utf-8")
        editor = (REPO_ROOT / "isoxya" / "ui" / "editor" / "actions.py"
                  ).read_text(encoding="utf-8")
        self.assertNotIn("def remove_action(", panel)
        self.assertIn(".delete_action(", editor)


if __name__ == "__main__":
    unittest.main()
