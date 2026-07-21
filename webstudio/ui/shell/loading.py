# -*- coding: utf-8 -*-
"""Loading the startup project after the window is already visible."""

import copy

from gi.repository import GLib

from webstudio.app.workers import start_daemon_thread
from webstudio.project import (
    StateLoadError,
    backup_state_file,
    load_app_state as read_state_file,
)
from webstudio.project.subflows import load_library
from webstudio.projects.recent import last_project, remember_project
from webstudio.settings.defaults import (
    DEFAULT_PROJECT_CONFIG, DEFAULT_STATE_FILE_PATH,
)


class WindowLoadingMixin:
    """Read the last project on a worker thread and apply it on the main loop."""

    def _prepare_initial_load(self):
        """Seed the window with defaults and remember which file to load."""
        self.state_file_path = last_project(DEFAULT_STATE_FILE_PATH)
        self.actions = []
        self.variables = copy.deepcopy(self.default_variables)
        project_config = getattr(
            self, "default_project_config", DEFAULT_PROJECT_CONFIG)
        self.webdriver_config = copy.deepcopy(project_config)
        self.subflows = []
        self.project_inputs = []
        self.project_outputs = []
        self.runtime_variables = copy.deepcopy(self.variables)
        self.project_locked = False
        self.ai_chat = []
        self.ai_run = None
        self.ai_mode = "build"
        self._pending_load_error = None
        self._initial_load_pending = True
        self._load_generation = 0
        self.has_unsaved_changes = False

    def _begin_initial_load(self):
        """Start the background read once the window is on screen."""
        if not getattr(self, "_initial_load_pending", False):
            return False
        if getattr(self, "_shutting_down", False):
            self._initial_load_pending = False
            return False
        spinner = getattr(self, "loading_spinner", None)
        if spinner is not None:
            spinner.start()
        stack = getattr(self, "main_stack", None)
        if stack is not None:
            stack.set_visible_child_name("loading")
        # Snapshot the defaults before leaving the UI thread.  The worker must
        # not read objects the settings window may replace while it runs.
        default_variables = copy.deepcopy(self.default_variables)
        default_project_config = copy.deepcopy(
            getattr(self, "default_project_config", DEFAULT_PROJECT_CONFIG))
        start_daemon_thread(
            self._initial_load_worker, self._load_generation,
            self.state_file_path, default_variables, default_project_config,
            name="webstudio-project-load")
        return False

    @staticmethod
    def _load_subflows_safely():
        """The subflow library must never leave the startup spinner stuck."""
        try:
            return load_library()
        except Exception as exc:
            print(f"Could not read the subflow library: {exc}")
            return []

    def _initial_load_worker(self, generation, path, default_variables,
                             default_project_config):
        try:
            (actions, variables, webdriver_config, locked, chat,
             ai_run, ai_mode, project_inputs,
             project_outputs) = read_state_file(
                path,
                default_variables,
                default_project_config,
                include_run=True,
                include_mode=True,
                include_project=True,
            )
            subflows = self._load_subflows_safely()
            error = None
        except Exception as exc:
            original = path
            backup = None
            if isinstance(exc, StateLoadError):
                try:
                    backup = backup_state_file(original, reason="corrupt")
                except Exception as backup_error:
                    print(
                        f"Could not back up unreadable project: {backup_error}")
            path = self._recovery_state_path(original)
            actions = []
            variables = copy.deepcopy(default_variables)
            webdriver_config = copy.deepcopy(default_project_config)
            subflows = self._load_subflows_safely()
            project_inputs = []
            project_outputs = []
            locked = False
            chat = []
            ai_run = None
            ai_mode = "build"
            error = (original, backup, path, str(exc))

        if not (isinstance(ai_run, dict)
                and ai_run.get("active")
                and not ai_run.get("cancelled")):
            ai_run = None

        result = {
            "path": path,
            "actions": actions,
            "variables": variables,
            "webdriver_config": webdriver_config,
            "locked": locked,
            "chat": chat,
            "ai_run": ai_run,
            "ai_mode": ai_mode,
            "project_inputs": project_inputs,
            "project_outputs": project_outputs,
            "subflows": subflows,
            "error": error,
        }
        GLib.idle_add(self._finish_initial_load, generation, result)

    def _cancel_initial_load(self):
        """Abandon a startup read because the user switched projects."""
        if not getattr(self, "_initial_load_pending", False):
            return
        self._initial_load_pending = False
        self._load_generation = getattr(self, "_load_generation", 0) + 1
        spinner = getattr(self, "loading_spinner", None)
        if spinner is not None:
            spinner.stop()

    def _finish_initial_load(self, generation, result):
        if generation != getattr(self, "_load_generation", 0):
            return False
        if getattr(self, "_shutting_down", False):
            self._initial_load_pending = False
            return False
        self._initial_load_pending = False

        self.state_file_path = result["path"]
        self.actions = result["actions"]
        self.variables = result["variables"]
        self.webdriver_config = result["webdriver_config"]
        self.project_locked = result["locked"]
        self.project_inputs = result["project_inputs"]
        self.project_outputs = result["project_outputs"]
        self.subflows = result["subflows"]
        self._pending_load_error = result["error"]

        self.runtime_variables = copy.deepcopy(self.variables)
        self.runtime_snapshot = None
        self.run_failed_pending = False
        self.run_complete = False
        self.failed_run_index = None
        self.failed_run_action = None
        self.failed_run_snapshot = None
        self.failed_run_error = None
        self.skipped_count = 0
        self.run_deadline = None
        self.run_journal = None
        self.run_report = None
        self._close_run_report()
        self._resume_dialog_open = False
        self._set_recovery_buttons(False)
        self.current_running_action = None
        self.clear_journal_view()
        self.flash_action = None
        self.last_focused_action = None
        self.active_parent_list = None
        self.undo_stack.clear()
        self.redo_stack.clear()
        self._clear_command_history()
        self.clipboard_action = None
        self._save_error_path = None
        self.collapsed_vars = set()
        self.seen_var_paths = set()
        if hasattr(self, "_initialized_collapsed"):
            del self._initialized_collapsed
        self.var_filter_text = ""
        if hasattr(self, "var_search_entry"):
            self.var_search_entry.set_text("")
        self.has_unsaved_changes = False

        remember_project(self.state_file_path)
        self._warn_about_missing_subflows()
        # The profile the window started on may differ from the project's.
        # This also re-homes any tab the user opened while the project loaded.
        self._sync_applied_builtin_profile()
        self._seed_browser_tab()
        self.set_ai_chat(result["chat"], result["ai_run"])
        self.set_ai_mode(result["ai_mode"], save=False)
        self.rebuild_var_list()
        self.rebuild_list_box()
        self.refresh_project_settings()
        self.apply_project_lock()
        if self.actions:
            self.main_stack.set_visible_child_name("list")
        else:
            self.main_stack.set_visible_child_name("empty")

        spinner = getattr(self, "loading_spinner", None)
        if spinner is not None:
            spinner.stop()

        settings_window = getattr(self, "_settings_window", None)
        if settings_window is not None:
            settings_window.refresh_subflows()
        if self._pending_load_error:
            GLib.idle_add(self._show_pending_load_error)
        return False
