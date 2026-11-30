# -*- coding: utf-8 -*-
"""Browser and WebDriver settings form."""

import copy

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw, GLib

from isoxya.browser.config import (
    BROWSER_LABEL, BROWSER_NAME, BROWSER_TYPE as BUILTIN_BROWSER_TYPE,
)
from isoxya.projects.core.subflows import (
    SUBFLOW_TAB_MODE_LABELS, SUBFLOW_TAB_MODES, SUBFLOW_TAB_SAME,
    SUBFLOW_TAB_SEPARATE, normalize_subflow_tab_mode,
)
from isoxya.settings.defaults import DEFAULT_SELECTORS, DEFAULT_UI_PREFERENCES
from isoxya.settings.failure import (
    FAILURE_BEHAVIORS, FAILURE_LABELS, FAILURE_RETRY, MAX_FAILURE_RETRIES,
    MAX_FAILURE_RETRY_WINDOW, MAX_FAILURE_WAIT, failure_max_retries,
    failure_retry_window, failure_wait, normalize_failure_behavior,
)
from isoxya.settings.onboarding import onboarding_done
from isoxya.settings.success import (
    MAX_SUCCESS_RESTARTS, MAX_SUCCESS_RESTART_WINDOW, SUCCESS_BEHAVIORS,
    SUCCESS_LABELS, SUCCESS_RESTART, notify_on_failure, notify_on_success,
    normalize_success_behavior, success_max_restarts, success_restart_window,
)


class BrowserProfileLayoutMixin:
    def __init__(self, parent, config_dict, on_saved, on_reset=None, title=None,
                 mode="app", project_name=None, project_locked=False,
                 on_rename=None, on_lock_toggle=None, ui_config=None,
                 on_ui_saved=None, on_reset_settings=None, is_subflow=False,
                 subflow_variables=None, subflow_inputs=None,
                 subflow_protected=False,
                 subflow_description="",
                 subflow_input_descriptions=None,
                 subflow_tab_mode=None, subflow_tab_profile=None,
                 on_subflow_inputs_saved=None,
                 on_subflow_protected_saved=None,
                 on_subflow_description_saved=None,
                 on_subflow_input_descriptions_saved=None,
                 on_subflow_tab_mode_saved=None,
                 on_subflow_tab_profile_saved=None):
        super().__init__(transient_for=parent, modal=True)
        self.parent_window = parent
        self.config_dict = config_dict
        self.on_saved = on_saved
        self.on_reset = on_reset
        self.on_reset_settings = on_reset_settings
        self.mode = mode
        self.is_subflow = bool(is_subflow and mode == self.MODE_PROJECT)
        self.project_name = project_name
        self._project_locked = bool(project_locked)
        self.on_rename = on_rename
        self.on_lock_toggle = on_lock_toggle
        self.ui_config = ui_config if isinstance(ui_config, dict) else None
        self.on_ui_saved = on_ui_saved
        self.subflow_variables = (
            copy.deepcopy(subflow_variables)
            if isinstance(subflow_variables, dict) else {})
        self.subflow_inputs = (
            list(subflow_inputs)
            if isinstance(subflow_inputs, (list, tuple)) else None)
        self.subflow_protected = bool(subflow_protected)
        self.subflow_description = str(subflow_description or "")
        self.subflow_input_descriptions = dict(
            subflow_input_descriptions or {})
        try:
            self.subflow_tab_mode = (
                normalize_subflow_tab_mode(subflow_tab_mode)
                or SUBFLOW_TAB_SAME)
        except Exception:
            self.subflow_tab_mode = SUBFLOW_TAB_SAME
        self.subflow_tab_profile = str(subflow_tab_profile or "")
        self.on_subflow_inputs_saved = on_subflow_inputs_saved
        self.on_subflow_protected_saved = on_subflow_protected_saved
        self.on_subflow_description_saved = on_subflow_description_saved
        self.on_subflow_input_descriptions_saved = (
            on_subflow_input_descriptions_saved)
        self.on_subflow_tab_mode_saved = on_subflow_tab_mode_saved
        self.on_subflow_tab_profile_saved = on_subflow_tab_profile_saved
        self.subflow_input_switches = {}
        self.subflow_input_description_rows = {}
        self.subflow_tab_mode_row = None
        self.subflow_tab_profile_row = None
        self._subflow_tab_mode_values = list(SUBFLOW_TAB_MODES)
        self._subflow_profile_names = []
        self.subflow_description_buffer = None
        self._subflow_description_debounce_id = None
        self._subflow_inputs_description_debounce_id = None
        self.thumbnail_switch = None
        # Building the page selects widgets, which emits "changed" signals.
        # Keep those from looking like user edits; construction turns this
        # off once every control and its model exists.
        self._loading = True

        self.set_default_size(560, 640)
        self.set_title(title or (
            "Configure" if mode == self.MODE_PROJECT
            else "Preferences"))

        toolbar_view = Adw.ToolbarView()
        self.set_content(toolbar_view)

        header_bar = Adw.HeaderBar()
        toolbar_view.add_top_bar(header_bar)

        # A PreferencesPage is the canonical GNOME container for grouped
        # settings: it supplies the standard page margins and spacing, so the
        # groups are not pinned to the window edges.
        page = Adw.PreferencesPage()
        self.page = page
        toolbar_view.set_content(page)

        # ---- Project identity + lock (project mode only) -------------------- #
        # Both live in one group at the top, so the two things that are about
        # *this project* as a whole read as a single, coherent block.
        self.name_entry = None
        self.lock_switch = None
        self.project_group = None
        if self.mode == self.MODE_PROJECT:
            project_group = Adw.PreferencesGroup()
            project_group.set_title(
                "This Subflow" if self.is_subflow else "This Project")
            project_group.set_description(
                "Saved with the project that owns this subflow."
                if self.is_subflow
                else "Applies only to the project that is currently open.")
            self.project_group = project_group

            name_row = Adw.EntryRow()
            name_row.set_title("Name")
            name_row.set_text(project_name or "")
            name_row.set_show_apply_button(True)
            name_row.connect("apply", self.on_name_applied)
            # Also rename while typing (debounced), so a name is never lost by
            # closing the dialog without pressing Enter/Apply.
            name_row.connect("changed", self._on_name_changed)
            self.name_entry = name_row
            self.name_row = name_row
            project_group.add(name_row)

            if self.is_subflow:
                self._build_subflow_description_row(project_group)

            lock_row = Adw.SwitchRow()
            lock_row.set_title("Lock Editing")
            lock_row.set_subtitle(
                "Actions and variables become read-only, so a working automation "
                "cannot be damaged by a stray click, drag or delete.")
            lock_row.set_active(self._project_locked)
            lock_row.connect("notify::active", self.on_lock_switch_toggled)
            self.lock_switch = lock_row
            project_group.add(lock_row)

            if self.is_subflow:
                protected_row = Adw.SwitchRow()
                protected_row.set_title("Protected Subflow")
                protected_row.set_subtitle(
                    "Prevents the editor and AI from opening this subflow for "
                    "editing. It can still be called by Call_Subflow.")
                protected_row.set_active(self.subflow_protected)
                protected_row.connect(
                    "notify::active", self._on_subflow_protected_toggled)
                project_group.add(protected_row)

            page.add(project_group)

        if self.is_subflow:
            self._build_subflow_call_group(page)
            self._build_subflow_inputs_group(page)

        # Browser, profile and selector choices belong to the open project.
        # Preferences only edits application-wide execution and UI behavior,
        # so it neither displays nor persists these controls.  Projects always
        # use the built-in browser now; only its profile and the default
        # locator method remain user choices.
        browser_group = Adw.PreferencesGroup()
        browser_group.set_title("Built-in Browser")
        browser_group.set_description(
            "This project uses the embedded browser. Each profile keeps its "
            "own cookies and site data.")
        if self.mode == self.MODE_PROJECT and not self.is_subflow:
            page.add(browser_group)
        self.browser_group = browser_group

        # The browser selector is not user-facing: the built-in browser is the
        # only choice.  The widget is kept for the shared profile helpers.
        self.available_browsers = [{
            "label": BROWSER_LABEL,
            "name": BROWSER_NAME,
            "type": BUILTIN_BROWSER_TYPE,
            "app_id": "",
            "exec": "",
        }]
        browser_labels = [item["label"] for item in self.available_browsers]
        self.browser_model = Gtk.StringList.new(browser_labels)
        self.browser_dropdown = Adw.ComboRow()
        self.browser_dropdown.set_title("Browser")
        self.browser_dropdown.set_model(self.browser_model)
        self.browser_dropdown.set_selected(0)
        self.browser_dropdown.connect(
            "notify::selected", self.on_browser_row_changed)

        self.profile_model = Gtk.StringList.new(["Default"])
        self.profile_dropdown = Adw.ComboRow()
        self.profile_dropdown.set_title("Built-in Profile")
        self.profile_dropdown.set_subtitle(
            "Cookies and site data are kept separately for each profile. "
            "Incognito is never saved.")
        self.profile_dropdown.set_use_subtitle(True)
        self.profile_dropdown.set_model(self.profile_model)
        self.profile_dropdown.connect(
            "notify::selected", self._on_profile_row_changed)
        if self.mode == self.MODE_PROJECT and not self.is_subflow:
            self.browser_group.add(self.profile_dropdown)

        selector_row = Adw.ComboRow()
        selector_row.set_title("Default Selector")
        selector_row.set_subtitle(
            "Locator method actions use when they do not choose one")
        self.selectors_list = list(DEFAULT_SELECTORS)
        self.selector_model = Gtk.StringList.new(self.selectors_list)
        self.selector_dropdown = selector_row
        selector_row.set_model(self.selector_model)
        curr_selector = self.config_dict.get("default_selector", "XPath")
        try:
            selector_row.set_selected(self.selectors_list.index(curr_selector))
        except ValueError:
            selector_row.set_selected(0)
        selector_row.connect("notify::selected", self._on_setting_changed)
        self.selector_group = None
        if self.is_subflow:
            # A subflow still has actions of its own, but its browser and
            # default profile come from the calling project.  A separate call
            # tab can choose a profile in the "When Called" group instead.
            # Keep only the selector that those actions use.
            selector_group = Adw.PreferencesGroup()
            selector_group.set_title("Actions")
            selector_group.set_description(
                "How elements are located by default inside this subflow.")
            selector_group.add(selector_row)
            self.selector_group = selector_group
            page.add(selector_group)
        elif self.mode == self.MODE_PROJECT:
            self.browser_group.add(selector_row)

        # What the visible run does when an action fails.  This is a project
        # choice, so it is absent from Preferences and travels with the file.
        failure_row = Adw.ComboRow()
        failure_row.set_title("On Run End Fail")
        failure_row.set_subtitle(
            "Ask, end the run, skip the action, or restart the run when an "
            "action fails")
        failure_row.set_use_subtitle(True)
        self.failure_values = list(FAILURE_BEHAVIORS)
        self.failure_model = Gtk.StringList.new(
            [FAILURE_LABELS[value] for value in self.failure_values])
        self.failure_row = failure_row
        failure_row.set_model(self.failure_model)
        current_failure = normalize_failure_behavior(
            self.config_dict.get("on_run_end_fail"))
        try:
            failure_row.set_selected(
                self.failure_values.index(current_failure))
        except ValueError:
            failure_row.set_selected(0)
        failure_row.connect(
            "notify::selected", self._on_failure_behavior_changed)
        retry_parent = None
        if self.is_subflow:
            self.selector_group.add(failure_row)
            retry_parent = self.selector_group
        elif self.mode == self.MODE_PROJECT:
            retry_parent = self.project_group or self.browser_group
            retry_parent.add(failure_row)

        if retry_parent is not None:
            retry_row = Adw.SpinRow.new_with_range(0, MAX_FAILURE_RETRIES, 1)
            retry_row.set_digits(0)
            retry_row.set_title("Maximum Automatic Retries")
            retry_row.set_subtitle(
                "How many times to restart the run before ending; 0 means "
                "unlimited")
            retry_row.set_tooltip_text(
                "A restart repeats the whole workflow, so actions must be "
                "safe to run more than once. Action-level Retry Unsafe "
                "Actions still applies.")
            retry_row.set_value(failure_max_retries(self.config_dict))
            retry_row.connect("notify::value", self._on_setting_changed)
            self.failure_retry_count_row = retry_row
            retry_parent.add(retry_row)

            window_row = Adw.SpinRow.new_with_range(
                0, MAX_FAILURE_RETRY_WINDOW, 5)
            window_row.set_digits(0)
            window_row.set_title("Retry Time Limit (seconds)")
            window_row.set_subtitle(
                "How long after the first failure an automatic restart is "
                "allowed; 0 means no time limit")
            window_row.set_value(failure_retry_window(self.config_dict))
            window_row.connect("notify::value", self._on_setting_changed)
            self.failure_retry_window_row = window_row
            retry_parent.add(window_row)
            self._sync_failure_retry_sensitivity()

            success_row = Adw.ComboRow()
            success_row.set_title("On Run End Success")
            success_row.set_subtitle(
                "End the run or restart it automatically when it succeeds")
            success_row.set_use_subtitle(True)
            self.success_values = list(SUCCESS_BEHAVIORS)
            self.success_model = Gtk.StringList.new(
                [SUCCESS_LABELS[value] for value in self.success_values])
            self.success_row = success_row
            success_row.set_model(self.success_model)
            current_success = normalize_success_behavior(
                self.config_dict.get("on_run_end_success"))
            try:
                success_row.set_selected(
                    self.success_values.index(current_success))
            except ValueError:
                success_row.set_selected(0)
            success_row.connect(
                "notify::selected", self._on_success_behavior_changed)
            retry_parent.add(success_row)

            restart_row = Adw.SpinRow.new_with_range(
                0, MAX_SUCCESS_RESTARTS, 1)
            restart_row.set_digits(0)
            restart_row.set_title("Maximum Automatic Restarts")
            restart_row.set_subtitle(
                "How many times to restart after success before ending; "
                "0 means unlimited")
            restart_row.set_tooltip_text(
                "Unlimited restarts can repeat actions that are not safe to "
                "run more than once.")
            restart_row.set_value(success_max_restarts(self.config_dict))
            restart_row.connect("notify::value", self._on_setting_changed)
            self.success_restart_count_row = restart_row
            retry_parent.add(restart_row)

            restart_window_row = Adw.SpinRow.new_with_range(
                0, MAX_SUCCESS_RESTART_WINDOW, 5)
            restart_window_row.set_digits(0)
            restart_window_row.set_title("Restart Time Limit (seconds)")
            restart_window_row.set_subtitle(
                "How long after the first restart an automatic restart is "
                "allowed; 0 means no time limit")
            restart_window_row.set_value(
                success_restart_window(self.config_dict))
            restart_window_row.connect(
                "notify::value", self._on_setting_changed)
            self.success_restart_window_row = restart_window_row
            retry_parent.add(restart_window_row)
            self._sync_success_restart_sensitivity()

            notify_success_row = Adw.SwitchRow()
            notify_success_row.set_title("Notify on Success")
            notify_success_row.set_subtitle(
                "Play a notification and sound when a run succeeds")
            notify_success_row.set_active(
                notify_on_success(self.config_dict))
            notify_success_row.connect(
                "notify::active", self._on_setting_changed)
            self.notify_on_success_row = notify_success_row
            retry_parent.add(notify_success_row)

            notify_failure_row = Adw.SwitchRow()
            notify_failure_row.set_title("Notify on Failure")
            notify_failure_row.set_subtitle(
                "Play a notification and sound when a run fails")
            notify_failure_row.set_active(
                notify_on_failure(self.config_dict))
            notify_failure_row.connect(
                "notify::active", self._on_setting_changed)
            self.notify_on_failure_row = notify_failure_row
            retry_parent.add(notify_failure_row)

        if self.mode == self.MODE_PROJECT and not self.is_subflow:
            # How long a failed run started from the project manager waits
            # for Retry or Skip before it ends.  The editor always waits.
            wait_row = Adw.SpinRow.new_with_range(0, MAX_FAILURE_WAIT, 5)
            wait_row.set_digits(0)
            wait_row.set_title("Wait for a Decision (seconds)")
            wait_row.set_subtitle(
                "How long a run started from the project manager waits for "
                "Retry or Skip before it ends as failed; 0 waits until you "
                "decide")
            wait_row.set_value(failure_wait(self.config_dict))
            wait_row.connect("notify::value", self._on_setting_changed)
            self.failure_wait_row = wait_row
            (self.project_group or self.browser_group).add(wait_row)

        self.execution_group = None
        if self.mode == self.MODE_APP:
            execution_group = Adw.PreferencesGroup()
            execution_group.set_title("Execution")
            execution_group.set_description(
                "Safety and recovery options for long-running workflows. "
                "These apply to every project. 0 means unlimited.")
            self.execution_group = execution_group

            self.max_loop_row = Adw.SpinRow.new_with_range(0, 1000000, 1000)
            self.max_loop_row.set_digits(0)
            self.max_loop_row.set_title("Maximum Loop Iterations")
            self.max_loop_row.set_subtitle(
                "Stops Repeat, While, and For Each loops that run too long")
            try:
                self.max_loop_row.set_value(int(
                    self.config_dict.get("max_loop_iterations", 10000)))
            except (TypeError, ValueError):
                self.max_loop_row.set_value(10000)
            self.max_loop_row.connect(
                "notify::value", self._on_setting_changed)
            execution_group.add(self.max_loop_row)

            self.run_timeout_row = Adw.SpinRow.new_with_range(0, 86400, 60)
            self.run_timeout_row.set_digits(0)
            self.run_timeout_row.set_title("Run Timeout (seconds)")
            self.run_timeout_row.set_subtitle(
                "Stops a run that exceeds this many seconds; 0 means no "
                "deadline")
            try:
                self.run_timeout_row.set_value(int(
                    self.config_dict.get("run_timeout", 0)))
            except (TypeError, ValueError):
                self.run_timeout_row.set_value(0)
            self.run_timeout_row.connect(
                "notify::value", self._on_setting_changed)
            execution_group.add(self.run_timeout_row)

            journal_row = Adw.SwitchRow()
            journal_row.set_title("Save Run Journal")
            journal_row.set_subtitle(
                "Allow resuming after a crash. Off by default; journals are "
                "written after every completed action and can contain "
                "variable values, including secrets.")
            self.run_journal_row = journal_row
            journal_row.set_active(bool(
                self.config_dict.get("run_journal", False)))
            journal_row.connect("notify::active", self._on_setting_changed)
            execution_group.add(journal_row)

            self.failure_snapshots_row = Adw.SwitchRow()
            self.failure_snapshots_row.set_title("Capture Failure Snapshot")
            self.failure_snapshots_row.set_subtitle(
                "Save a screenshot and page HTML with the run report when an "
                "action fails. Off by default; snapshots can contain "
                "secrets.")
            self.failure_snapshots_row.set_active(bool(
                self.config_dict.get("failure_snapshots", False)))
            self.failure_snapshots_row.connect(
                "notify::active", self._on_setting_changed)
            execution_group.add(self.failure_snapshots_row)
            page.add(execution_group)

        if self.mode == self.MODE_APP:
            getting_group = Adw.PreferencesGroup()
            getting_group.set_title("Getting Started")
            tour_row = Adw.SwitchRow()
            tour_row.set_title("Interface Tour")
            tour_row.set_subtitle(
                "Guide me through the project manager, editor and settings. "
                "Turns itself off when the tour is finished.")
            self._tour_syncing = True
            tour_row.set_active(not onboarding_done())
            self._tour_syncing = False
            tour_row.connect("notify::active", self._on_tour_toggled)
            getting_group.add(tour_row)
            page.add(getting_group)
            self.tour_row = tour_row
            self._watch_tour_stage(tour_row)

        if self.mode == self.MODE_APP and self.ui_config is not None:
            variables_group = Adw.PreferencesGroup()
            variables_group.set_title("Variables")
            variables_group.set_description(
                "Applies to every project; the open project is not changed.")
            self.variables_group = variables_group

            thumbnail_row = Adw.SwitchRow()
            thumbnail_row.set_title("Show File and Folder Thumbnails")
            thumbnail_row.set_subtitle(
                "Show preview images and file-type icons beside file and "
                "folder variables in the variables sidebar.")
            thumbnail_row.set_active(bool(self.ui_config.get(
                "show_variable_thumbnails",
                DEFAULT_UI_PREFERENCES["show_variable_thumbnails"])))
            thumbnail_row.connect(
                "notify::active", self._on_thumbnail_toggled)
            self.thumbnail_switch = thumbnail_row
            variables_group.add(thumbnail_row)
            page.add(variables_group)

            debug_group = Adw.PreferencesGroup()
            debug_group.set_title("Debugging")
            debug_group.set_description(
                "Applies to every project; the open project is not changed.")
            self.debug_group = debug_group

            debug_row = Adw.SwitchRow()
            debug_row.set_title("Debug Options")
            debug_row.set_subtitle(
                "Show breakpoint toggles, the paused-run step toolbar, and "
                "run reports. Turning this off hides them and stops writing "
                "run reports.")
            debug_row.set_active(bool(self.ui_config.get(
                "debug_options", DEFAULT_UI_PREFERENCES["debug_options"])))
            debug_row.connect(
                "notify::active", self._on_debug_options_toggled)
            self.debug_options_row = debug_row
            debug_group.add(debug_row)
            page.add(debug_group)

            background_group = Adw.PreferencesGroup()
            background_group.set_title("Background")
            self.background_group = background_group
            background_row = Adw.SwitchRow()
            background_row.set_title("Keep Running in the Background")
            from isoxya.platform.notifications import (
                background_mode,
            )
            if background_mode() == "tray":
                background_row.set_subtitle(
                    "Closing the last window leaves Isoxya running, so "
                    "it opens at once when you start it again. Quit it for "
                    "good from its notification-area icon or with Ctrl+Q.")
            else:
                background_row.set_subtitle(
                    "Closing the last window leaves Isoxya running, so it "
                    "opens at once when you start it again. Quit it for good "
                    "from its notification, with Ctrl+Q, or from the desktop's "
                    "list of background apps.")
            background_row.set_active(bool(self.ui_config.get(
                "run_in_background",
                DEFAULT_UI_PREFERENCES["run_in_background"])))
            background_row.connect(
                "notify::active", self._on_background_toggled)
            self.background_row = background_row
            background_group.add(background_row)
            page.add(background_group)

        if self.mode == self.MODE_APP:
            # Only the application-wide defaults can be reset; a single project
            # has no "reset" that would not also wipe the user's work.
            reset_group = Adw.PreferencesGroup()
            reset_group.set_title("Reset")
            self.reset_group = reset_group

            settings_row = Adw.ActionRow()
            settings_row.set_title("Restore Default Settings")
            settings_row.set_subtitle(
                "Resets AI, execution, recorder, and interface settings and "
                "removes saved AI keys. Projects and profiles are kept.")
            settings_btn = Gtk.Button(label="Restore")
            settings_btn.add_css_class("destructive-action")
            settings_btn.set_valign(Gtk.Align.CENTER)
            settings_btn.connect("clicked", self.on_reset_settings_clicked)
            settings_row.add_suffix(settings_btn)
            reset_group.add(settings_row)
            self.reset_settings_row = settings_row
            self.reset_settings_button = settings_btn

            reset_row = Adw.ActionRow()
            reset_row.set_title("Reset Application to Defaults")
            reset_row.set_subtitle(
                "Deletes all app data after saving a backup to Downloads.")
            reset_btn = Gtk.Button(label="Reset")
            reset_btn.add_css_class("destructive-action")
            reset_btn.set_valign(Gtk.Align.CENTER)
            reset_btn.connect("clicked", self.on_reset_clicked)
            reset_row.add_suffix(reset_btn)
            reset_group.add(reset_row)
            self.full_reset_row = reset_row
            self.full_reset_button = reset_btn
            page.add(reset_group)

        self.populate_profile_list()
        if self.is_subflow:
            self.populate_subflow_profile_list()
        self._loading = False

    def build_page(self):
        """The settings page, reusable by the Settings window."""
        return self.page

    def _build_subflow_description_row(self, group):
        """A multi-line description editor for the open subflow."""
        row = Adw.ExpanderRow()
        row.set_title("Description")
        row.set_subtitle(
            "Explain what this subflow does and when to call it.")
        row.set_title_lines(1)
        row.set_subtitle_lines(2)

        text_view = Gtk.TextView()
        text_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        text_view.set_top_margin(8)
        text_view.set_bottom_margin(8)
        text_view.set_left_margin(8)
        text_view.set_right_margin(8)
        buffer = text_view.get_buffer()
        buffer.set_text(self.subflow_description)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_child(text_view)
        scrolled.set_size_request(-1, 96)
        scrolled.set_has_frame(True)

        wrapper = Gtk.ListBoxRow()
        wrapper.set_child(scrolled)
        wrapper.set_activatable(False)
        wrapper.set_selectable(False)
        row.add_row(wrapper)
        row.set_expanded(True)

        buffer.connect("changed", self._on_subflow_description_changed)
        self.subflow_description_buffer = buffer
        group.add(row)

    def _on_setting_changed(self, *_args):
        if getattr(self, "_loading", False):
            return
        self._apply_config()

    def _on_failure_behavior_changed(self, *_args):
        self._sync_failure_retry_sensitivity()
        self._on_setting_changed()

    def _sync_failure_retry_sensitivity(self):
        """Retry limits only matter when Retry is the chosen behavior."""
        row = getattr(self, "failure_row", None)
        if row is None:
            return
        index = row.get_selected()
        values = getattr(self, "failure_values", [])
        behavior = values[index] if 0 <= index < len(values) else None
        sensitive = behavior == FAILURE_RETRY
        for name in ("failure_retry_count_row", "failure_retry_window_row"):
            control = getattr(self, name, None)
            if control is not None:
                control.set_sensitive(sensitive)

    def _on_success_behavior_changed(self, *_args):
        self._sync_success_restart_sensitivity()
        self._on_setting_changed()

    def _sync_success_restart_sensitivity(self):
        """Restart limits only matter when Restart is the chosen behavior."""
        row = getattr(self, "success_row", None)
        if row is None:
            return
        index = row.get_selected()
        values = getattr(self, "success_values", [])
        behavior = values[index] if 0 <= index < len(values) else None
        sensitive = behavior == SUCCESS_RESTART
        for name in ("success_restart_count_row",
                     "success_restart_window_row"):
            control = getattr(self, name, None)
            if control is not None:
                control.set_sensitive(sensitive)

    @staticmethod
    def _subflow_value_type(value):
        if isinstance(value, bool):
            return "True or false"
        if isinstance(value, int):
            return "Whole number"
        if isinstance(value, float):
            return "Decimal number"
        if isinstance(value, dict):
            return "Dictionary"
        if isinstance(value, list):
            return "List"
        return "Text"

    def _build_subflow_call_group(self, page):
        """Choose where a Call_Subflow block runs this subflow."""
        group = Adw.PreferencesGroup()
        group.set_title("When Called")
        group.set_description(
            "Choose where Call_Subflow runs this subflow and which browser "
            "profile a separate tab uses.")

        labels = [SUBFLOW_TAB_MODE_LABELS[mode]
                  for mode in self._subflow_tab_mode_values]
        mode_row = Adw.ComboRow()
        mode_row.set_title("Tab")
        mode_row.set_subtitle(
            "Same tab keeps the caller's page. Separate tab starts a "
            "temporary tab, then closes it and returns to the caller's tab "
            "when the subflow finishes.")
        mode_row.set_use_subtitle(True)
        mode_row.set_model(Gtk.StringList.new(labels))
        try:
            selected = self._subflow_tab_mode_values.index(
                self.subflow_tab_mode)
        except ValueError:
            selected = 0
        mode_row.set_selected(selected)
        mode_row.connect("notify::selected", self._on_subflow_tab_mode_changed)
        self.subflow_tab_mode_row = mode_row
        group.add(mode_row)

        profile_row = Adw.ComboRow()
        profile_row.set_title("Separate Tab Profile")
        profile_row.set_subtitle(
            "Profile used by the temporary tab. Available only when Tab is "
            "set to Separate tab.")
        profile_row.set_use_subtitle(True)
        profile_row.set_model(Gtk.StringList.new(["Default"]))
        profile_row.connect(
            "notify::selected", self._on_subflow_tab_profile_changed)
        self.subflow_tab_profile_row = profile_row
        group.add(profile_row)

        page.add(group)
        self._sync_subflow_tab_profile_sensitivity()

    def _selected_subflow_tab_mode(self):
        row = getattr(self, "subflow_tab_mode_row", None)
        if row is None:
            return self.subflow_tab_mode
        index = row.get_selected()
        if 0 <= index < len(self._subflow_tab_mode_values):
            return self._subflow_tab_mode_values[index]
        return SUBFLOW_TAB_SAME

    def _selected_subflow_tab_profile(self):
        names = getattr(self, "_subflow_profile_names", [])
        row = getattr(self, "subflow_tab_profile_row", None)
        if row is None:
            return self.subflow_tab_profile
        index = row.get_selected()
        if 0 <= index < len(names):
            return names[index]
        return ""

    def _sync_subflow_tab_profile_sensitivity(self):
        row = getattr(self, "subflow_tab_profile_row", None)
        if row is None:
            return
        row.set_sensitive(
            self._selected_subflow_tab_mode() == SUBFLOW_TAB_SEPARATE)

    def _on_subflow_tab_mode_changed(self, row, _pspec):
        if getattr(self, "_loading", False) or not self.is_subflow:
            return
        mode = self._selected_subflow_tab_mode()
        handler = self.on_subflow_tab_mode_saved
        if callable(handler) and handler(mode) is False:
            self._loading = True
            try:
                try:
                    saved = normalize_subflow_tab_mode(getattr(
                        self.parent_window, "subflow_tab_mode", None))
                except Exception:
                    saved = SUBFLOW_TAB_SAME
                saved = saved or SUBFLOW_TAB_SAME
                try:
                    index = self._subflow_tab_mode_values.index(saved)
                except ValueError:
                    index = 0
                row.set_selected(index)
            finally:
                self._loading = False
        else:
            self.subflow_tab_mode = mode
        self._sync_subflow_tab_profile_sensitivity()

    def _on_subflow_tab_profile_changed(self, row, _pspec):
        if getattr(self, "_loading", False) or not self.is_subflow:
            return
        if self._selected_subflow_tab_mode() != SUBFLOW_TAB_SEPARATE:
            return
        profile = self._selected_subflow_tab_profile()
        if not profile:
            return
        handler = self.on_subflow_tab_profile_saved
        if callable(handler) and handler(profile) is False:
            self._loading = True
            try:
                self.select_subflow_profile_by_name(getattr(
                    self.parent_window, "subflow_tab_profile", None))
            finally:
                self._loading = False
        else:
            self.subflow_tab_profile = profile

    def _build_subflow_inputs_group(self, page):
        """Choose the variables a Call_Subflow block may set."""
        group = Adw.PreferencesGroup()
        group.set_title("Subflow Inputs")
        group.set_description(
            "Choose which variables Call_Subflow can set. Unselected "
            "variables stay available inside the subflow but are not exposed "
            "to the calling project.")

        chosen = (set(self.subflow_variables)
                  if self.subflow_inputs is None
                  else {str(name) for name in self.subflow_inputs
                        if isinstance(name, str)})
        for name, value in self.subflow_variables.items():
            row = Adw.SwitchRow()
            row.set_title(str(name))
            row.set_subtitle(self._subflow_value_type(value))
            row.set_active(str(name) in chosen)
            row.connect("notify::active", self._on_subflow_input_toggled)
            group.add(row)
            self.subflow_input_switches[str(name)] = row

            description_row = Adw.EntryRow()
            description_row.set_title("Description")
            description_row.set_text(
                self.subflow_input_descriptions.get(str(name), ""))
            description_row.set_tooltip_text(
                f"Describe the Call_Subflow argument \"{name}\".")
            description_row.set_show_apply_button(True)
            description_row.set_visible(str(name) in chosen)
            description_row.connect(
                "changed", self._on_subflow_input_description_changed)
            description_row.connect(
                "apply", self._on_subflow_input_description_applied)
            group.add(description_row)
            self.subflow_input_description_rows[str(name)] = description_row

        if not self.subflow_input_switches:
            empty = Adw.ActionRow(title="No variables yet")
            empty.set_subtitle(
                "Add a variable in the Edit view to make it available here.")
            empty.set_activatable(False)
            group.add(empty)
        page.add(group)

    def _on_subflow_protected_toggled(self, row, _pspec):
        if getattr(self, "_loading", False) or not self.is_subflow:
            return
        protected = bool(row.get_active())
        handler = self.on_subflow_protected_saved
        if callable(handler) and handler(protected) is False:
            self._loading = True
            try:
                row.set_active(bool(getattr(
                    self.parent_window, "subflow_protected", False)))
            finally:
                self._loading = False
            return
        self.subflow_protected = protected

    def _on_subflow_input_toggled(self, _row, _pspec):
        if getattr(self, "_loading", False) or not self.is_subflow:
            return
        selected = [
            name for name, row in self.subflow_input_switches.items()
            if row.get_active()
        ]
        handler = self.on_subflow_inputs_saved
        if callable(handler) and handler(selected) is False:
            self._sync_subflow_input_switches()
            return
        self.subflow_inputs = selected
        self._sync_subflow_input_description_visibility()

    def _sync_subflow_input_description_visibility(self):
        for name, row in self.subflow_input_description_rows.items():
            switch = self.subflow_input_switches.get(name)
            row.set_visible(
                bool(switch is not None and switch.get_active()))

    def _on_subflow_description_changed(self, _buffer):
        if getattr(self, "_loading", False) or not self.is_subflow:
            return
        if self._subflow_description_debounce_id is not None:
            return
        self._subflow_description_debounce_id = GLib.timeout_add(
            600, self._commit_subflow_description)

    def _commit_subflow_description(self):
        self._subflow_description_debounce_id = None
        buffer = self.subflow_description_buffer
        if buffer is None:
            return False
        text = buffer.get_text(
            buffer.get_start_iter(), buffer.get_end_iter(), True).strip()
        handler = self.on_subflow_description_saved
        if callable(handler) and handler(text) is False:
            self._loading = True
            try:
                buffer.set_text(str(getattr(
                    self.parent_window, "subflow_description", "") or ""))
            finally:
                self._loading = False
        else:
            self.subflow_description = text
        return False

    def _on_subflow_input_description_changed(self, row):
        if getattr(self, "_loading", False) or not self.is_subflow:
            return
        name = self._subflow_input_name_for_row(row)
        if not name:
            return
        if self._subflow_inputs_description_debounce_id is not None:
            return
        self._subflow_inputs_description_debounce_id = GLib.timeout_add(
            600, self._commit_subflow_input_descriptions)

    def _on_subflow_input_description_applied(self, _row):
        if self._subflow_inputs_description_debounce_id is not None:
            GLib.source_remove(
                self._subflow_inputs_description_debounce_id)
        self._commit_subflow_input_descriptions()

    def _subflow_input_name_for_row(self, row):
        for name, candidate in self.subflow_input_description_rows.items():
            if candidate is row:
                return name
        return ""

    def _commit_subflow_input_descriptions(self):
        self._subflow_inputs_description_debounce_id = None
        descriptions = {}
        for name, row in self.subflow_input_description_rows.items():
            text = str(row.get_text() or "").strip()
            if text:
                descriptions[name] = text
        handler = self.on_subflow_input_descriptions_saved
        if callable(handler) and handler(descriptions) is False:
            saved = getattr(
                self.parent_window, "subflow_input_descriptions", {}) or {}
            self._loading = True
            try:
                for name, row in self.subflow_input_description_rows.items():
                    row.set_text(str(saved.get(name, "") or ""))
            finally:
                self._loading = False
        else:
            self.subflow_input_descriptions = descriptions
        return False

    def _sync_subflow_input_switches(self):
        """Restore the switches after a failed save."""
        saved = getattr(self.parent_window, "subflow_inputs", None)
        chosen = (set(self.subflow_input_switches) if saved is None
                  else {str(name) for name in saved})
        self._loading = True
        try:
            for name, row in self.subflow_input_switches.items():
                row.set_active(name in chosen)
        finally:
            self._loading = False
        self._sync_subflow_input_description_visibility()

    def _on_thumbnail_toggled(self, row, _pspec):
        """Save the variables-list preview preference immediately."""
        if getattr(self, "_loading", False) or self.ui_config is None:
            return
        self.ui_config["show_variable_thumbnails"] = bool(row.get_active())
        if callable(self.on_ui_saved):
            self.on_ui_saved(copy.deepcopy(self.ui_config), None)

    def _on_background_toggled(self, row, _pspec):
        """Save whether closing the last window keeps the app running."""
        if getattr(self, "_loading", False) or self.ui_config is None:
            return
        self.ui_config["run_in_background"] = bool(row.get_active())
        if callable(self.on_ui_saved):
            self.on_ui_saved(copy.deepcopy(self.ui_config), None)

    def _on_debug_options_toggled(self, row, _pspec):
        """Save the application-wide debug visibility preference."""
        if getattr(self, "_loading", False) or self.ui_config is None:
            return
        self.ui_config["debug_options"] = bool(row.get_active())
        if callable(self.on_ui_saved):
            self.on_ui_saved(copy.deepcopy(self.ui_config), None)
