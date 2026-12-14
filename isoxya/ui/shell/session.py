# -*- coding: utf-8 -*-
"""Opening, saving, closing and renaming the current project."""

import os
import copy
import threading

from gi.repository import Gtk, Adw, GLib

from isoxya.app.clone import clone_data
from isoxya.app.shortcut_registry import primary_label
from isoxya.app.document_sessions import switch_plan
from isoxya.browser.session_state import normalize_browser_session
from isoxya.projects.core import (
    StateLoadError,
    backup_state_file,
    load_app_state as read_state_file,
    save_app_state as write_state_file,
)
from isoxya.projects.core.naming import is_safe_project_name
from isoxya.projects.core.subflows import (
    find_subflow, missing_subflow_references,
)
from isoxya.projects.recent import forget_project, remember_project
from isoxya.settings.defaults import DEFAULT_PROJECT_CONFIG
from isoxya.settings.execution import strip_execution_settings
from isoxya.ui.settings.window import SettingsWindow
from isoxya.ui.shell.errors import report_status_error
from isoxya.ui.shell.status_bar import clear_status_bar_outcome


class WindowSessionMixin:
    def _warn_about_missing_subflows(self):
        """Tell the user exactly which subflow projects cannot be found."""
        missing = missing_subflow_references(
            getattr(self, "actions", None) or [],
            getattr(self, "subflows", None) or [])
        overlay = getattr(self, "toast_overlay", None)
        if not missing or overlay is None:
            return
        shown = ", ".join(missing)
        toast = Adw.Toast.new(
            f"Missing subflow{'s' if len(missing) > 1 else ''}: {shown}. "
            "Choose an existing subflow in the Call_Subflow action.")
        toast.set_timeout(10)

        def show():
            overlay.add_toast(toast)
            return False

        GLib.idle_add(show)

    def _project_name(self):
        if not self.state_file_path:
            return "project"
        return os.path.basename(self.state_file_path).removesuffix(".isy")

    def _show_error_dialog(self, heading, body, transient_for=None):
        report_status_error(self, body, heading=heading)
        dialog = Adw.MessageDialog(
            transient_for=transient_for or self,
            heading=heading,
            body=body,
        )
        dialog.add_response("ok", "OK")
        dialog.present()

    SAVE_DEBOUNCE_MS = 350
    UI_PREFERENCES_SAVE_MS = 300

    def _cancel_pending_save(self):
        source = getattr(self, "_save_source", None)
        if source is not None:
            GLib.source_remove(source)
            self._save_source = None

    def request_save(self, reason="edit", force=False):
        """Ask for a project save, coalescing ordinary edit bursts.

        Explicit saves, close, run start, project switches, and destructive
        operations call :meth:`save_app_state` directly and therefore flush
        immediately.  This method is for the save at the end of a normal
        command, where a short delay avoids rewriting the archive for every
        keystroke or AI command.
        """
        self._save_generation = getattr(self, "_save_generation", 0) + 1
        if force:
            self._cancel_pending_save()
            return self.save_app_state()
        if not getattr(self, "state_file_path", None):
            return self.save_app_state()
        self.has_unsaved_changes = True
        self._cancel_pending_save()
        self._save_source = GLib.timeout_add(
            self.SAVE_DEBOUNCE_MS, self._run_pending_save, reason)
        return True

    def confirm_transient_reuse(self, names):
        """Ask whether reused transient values should become real variables.

        Commands are synchronous, so this runs a small nested loop until the
        dialog is answered.  Cancelling leaves the value transient and the
        caller refuses the edit that would have read it twice.
        """
        names = [str(name) for name in (names or ()) if str(name)]
        if not names:
            return True
        if len(names) == 1:
            subject = f'The transient value "{names[0]}"'
        else:
            listed = ", ".join(f'"{name}"' for name in names)
            subject = f"The transient values {listed}"
        dialog = Adw.MessageDialog(
            transient_for=self,
            heading="Promote Transient Value?",
            body=(f"{subject} would be read more than once. Promote "
                  "it to a normal variable so every reader uses one value?"),
        )
        dialog.add_response("cancel", "Keep Transient")
        dialog.add_response("promote", "Promote")
        dialog.set_response_appearance(
            "promote", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("promote")
        dialog.set_close_response("cancel")
        answer = {"promote": False}
        loop = GLib.MainLoop()

        def answered(_dialog, response):
            answer["promote"] = response == "promote"
            loop.quit()

        dialog.connect("response", answered)
        dialog.present()
        loop.run()
        return answer["promote"]

    def _run_pending_save(self, reason="edit"):
        self._save_source = None
        if getattr(self, "_shutting_down", False):
            return GLib.SOURCE_REMOVE
        self._start_background_save()
        return GLib.SOURCE_REMOVE

    def _save_lock(self):
        lock = getattr(self, "_project_save_lock", None)
        if lock is None:
            lock = self._project_save_lock = threading.Lock()
        return lock

    def _project_save_snapshot(self):
        """Copy the project state so a worker can write it without races."""
        # The open tabs are workspace state.  Capture them here on the UI
        # thread while the tab view is safe to inspect; a run keeps the last
        # user page instead of saving the automation's transient pages.
        sync_browser = getattr(self, "sync_browser_session_state", None)
        if callable(sync_browser):
            try:
                sync_browser()
            except Exception as exc:
                print(f"Could not capture the browser tabs: {exc}")
        # While a local subflow is open, the project's own workflow waits in
        # a stash and is what gets written beside the subflows.
        main = self.main_document()
        return {
            "state_file_path": self.state_file_path,
            "actions": clone_data(main["actions"]),
            "variables": copy.deepcopy(main["variables"]),
            "webdriver_config": copy.deepcopy(self.webdriver_config),
            "locked": self.edits_locked(),
            "chat": clone_data(self.ai_chat),
            "ai_run": copy.deepcopy(getattr(self, "ai_run", None)),
            "ai_mode": getattr(self, "ai_mode", "build"),
            "project_inputs": copy.deepcopy(
                getattr(self, "project_inputs", [])),
            "project_outputs": copy.deepcopy(
                getattr(self, "project_outputs", [])),
            "subflow_inputs": copy.deepcopy(main["subflow_inputs"]),
            "subflow_description": (main["subflow_description"] or None),
            "subflow_input_descriptions": copy.deepcopy(
                main["subflow_input_descriptions"] or None),
            "subflow_tab_mode": copy.deepcopy(
                getattr(self, "subflow_tab_mode", None)),
            "subflow_tab_profile": copy.deepcopy(
                getattr(self, "subflow_tab_profile", None)),
            "subflow_resolution": copy.deepcopy(
                getattr(self, "subflow_resolution", None)),
            "local_subflows": self.local_subflow_snapshot(),
            "extension": copy.deepcopy(
                getattr(self, "extension_section", None)),
            "view_state": copy.deepcopy(getattr(self, "view_state", None)),
            "browser_session": copy.deepcopy(
                getattr(self, "browser_session", None)),
            "variable_meta": [
                item.to_storage() if hasattr(item, "to_storage") else copy.deepcopy(item)
                for item in (getattr(self, "variable_meta", []) or [])
            ],
        }

    def _write_save_snapshot(self, snapshot, generation=None):
        # Archive replacement is not safe to run concurrently with another
        # save for the same project, so all writers share one lock.  A worker
        # whose snapshot has been superseded must not overwrite a newer save
        # that already committed.
        with self._save_lock():
            if (generation is not None
                    and generation < getattr(self, "_save_generation", 0)):
                return None
            return write_state_file(**snapshot)

    def _start_background_save(self):
        """Serialize and write the current snapshot on a worker thread."""
        path = getattr(self, "state_file_path", None)
        if not path:
            return self.save_app_state()
        if getattr(self, "_save_in_flight", False):
            self._save_pending_after_worker = True
            return True
        generation = getattr(self, "_save_generation", 0)
        try:
            snapshot = self._project_save_snapshot()
        except Exception as exc:
            print(f"Could not prepare the project save: {exc}")
            return self.save_app_state()
        self._save_in_flight = True
        worker = threading.Thread(
            target=self._background_save_worker,
            args=(snapshot, generation),
            name="isoxya-project-save",
            daemon=True,
        )
        worker.start()
        return True

    def _background_save_worker(self, snapshot, generation):
        try:
            written = self._write_save_snapshot(snapshot, generation)
        except Exception as exc:
            print(f"Could not save the project: {exc}")
            written = False
        GLib.idle_add(
            self._finish_background_save,
            snapshot.get("state_file_path"), generation, written)

    def _finish_background_save(self, path, generation, written):
        """Apply a worker save result on the UI thread."""
        self._save_in_flight = False
        current_path = getattr(self, "state_file_path", None)
        current_generation = getattr(self, "_save_generation", 0)
        superseded = written is None
        if written is True:
            if path == current_path and generation == current_generation:
                self.has_unsaved_changes = False
                self._save_error_path = None
            if path == current_path:
                self._save_synced_generation = max(
                    getattr(self, "_save_synced_generation", -1), generation)
        elif written is False:
            self.has_unsaved_changes = True
            if path == current_path and self._save_error_path != path:
                self._save_error_path = path
                self._show_error_dialog(
                    "Could Not Save Project",
                    f"Isoxya could not write to:\n{path}\n\n"
                    "Your changes are still in memory. Check that the folder "
                    "exists and is writable, then try again "
                    f"({primary_label('save')}).",
                )
        pending = getattr(self, "_save_pending_after_worker", False)
        self._save_pending_after_worker = False
        synced = getattr(self, "_save_synced_generation", -1)
        if pending or (not superseded and written is not False
                       and path == current_path
                       and generation != current_generation
                       and synced < current_generation):
            # Edits arrived while the worker was writing.  Keep the normal
            # debounce so a burst still produces one final archive write.
            self.request_save("edit")
        return GLib.SOURCE_REMOVE

    def save_app_state(self):
        """Persist the project. Returns ``True`` when the file was written.

        ``has_unsaved_changes`` is only cleared after a successful write, so a
        disk error can never make the close prompt skip the save.
        """
        self._cancel_pending_save()
        path = getattr(self, "state_file_path", None)
        if not path:
            self.has_unsaved_changes = True
            self._show_error_dialog(
                "Cannot Save Project",
                "No project file is selected. Open or create a project first.",
            )
            return False

        self._save_generation = getattr(self, "_save_generation", 0) + 1
        generation = self._save_generation
        try:
            snapshot = self._project_save_snapshot()
            written = self._write_save_snapshot(snapshot, generation)
        except Exception as exc:
            print(f"Could not save the project: {exc}")
            written = False
        if written is True:
            if generation == getattr(self, "_save_generation", 0):
                self.has_unsaved_changes = False
                self._save_error_path = None
            self._save_synced_generation = generation
            return True

        self.has_unsaved_changes = True
        if self._save_error_path != path:
            self._save_error_path = path
            self._show_error_dialog(
                "Could Not Save Project",
                f"Isoxya could not write to:\n{path}\n\n"
                "Your changes are still in memory. Check that the folder exists and is "
                f"writable, then try again ({primary_label('save')}).",
            )
        return False

    def guard_unsaved_changes(self, on_proceed, action="continue", transient_for=None):
        """Run ``on_proceed`` after offering to save any unsaved changes.

        Cancelling leaves the current project untouched.  If saving fails the
        action is aborted rather than discarded.
        """
        if not self.has_unsaved_changes:
            self._flush_pending_configure_edits()
            on_proceed()
            return

        dialog = Adw.MessageDialog(
            transient_for=transient_for or self,
            heading="Unsaved Changes",
            body=f"You have unsaved changes in '{self._project_name()}'. "
                 f"Save them before you {action}?",
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("discard", "Discard Changes")
        dialog.add_response("save", "Save")
        dialog.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_response_appearance("discard", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("save")
        dialog.set_close_response("cancel")

        def on_response(dlg, response_id):
            if response_id == "save":
                self._flush_pending_configure_edits()
                if self.save_app_state():
                    on_proceed()
            elif response_id == "discard":
                self._discard_pending_configure_edits()
                on_proceed()

        dialog.connect("response", on_response)
        dialog.present()

    def _ask_to_save_on_close(self):
        """Offer to save unsaved editor changes before the window closes."""
        if self._close_dialog_open:
            return True
        self._close_dialog_open = True

        dialog = Adw.MessageDialog(
            transient_for=self,
            heading="Unsaved Changes",
            body=f"You have unsaved changes in '{self._project_name()}'. "
                 "Do you want to save before closing this project?",
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("discard", "Discard")
        dialog.add_response("save", "Save")
        dialog.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_response_appearance("discard", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("save")
        dialog.set_close_response("cancel")

        def on_response(dlg, response_id):
            self._close_dialog_open = False
            if response_id == "save":
                self._flush_pending_configure_edits()
                if self.save_app_state():
                    self._return_to_project_manager()
                else:
                    self._shutting_down = False
                    self._cancel_quit()
            elif response_id == "discard":
                self._discard_pending_configure_edits()
                self.has_unsaved_changes = False
                self._return_to_project_manager()
            else:
                self._shutting_down = False
                self._cancel_quit()

        dialog.connect("response", on_response)
        dialog.present()
        return True

    def on_app_settings_saved(self, new_config, _new_name=None):
        """Persist the application-wide execution and interface settings.

        Browser and profile choices are project-only, so they are never
        written here.  Execution limits and recovery options are app-wide and
        affect the current project's next run immediately.
        """
        if not self.application_state.save_webdriver_config(new_config):
            self._show_error_dialog(
                "Could Not Save Preferences",
                "Isoxya could not write the application settings. "
                "Your changes are still applied for this session.",
            )
        return True

    def on_ai_settings_saved(self, new_config, _new_name=None):
        """Persist the AI settings; they are application-wide.

        The config dict is updated *in place* so the dialog, which holds the
        same object, keeps writing to the live config on every edit.
        """
        if not self.application_state.save_ai_config(new_config):
            self._show_error_dialog(
                "Could Not Save AI Settings",
                "Isoxya could not write the AI settings. "
                "Your changes are still applied for this session.",
            )
        refresh = getattr(self, "_ai_update_context_meter", None)
        if callable(refresh):
            refresh()
        return True

    def on_ui_preferences_saved(self, new_config, _new_name=None):
        """Apply interface preferences and coalesce their file write."""
        previous = getattr(self.application_state, "ui_preferences", {}) or {}
        previous_port = previous.get("webhook_port")
        self.application_state.set_ui_preferences(new_config)
        self._schedule_ui_preferences_save()
        get_application = getattr(self, "get_application", None)
        application = get_application() if callable(get_application) else None
        background = bool((new_config or {}).get("run_in_background"))
        if background != getattr(self, "_background_pref", background):
            hook = getattr(application, "background_mode_changed", None)
            if callable(hook):
                hook(background)
        elif (new_config or {}).get("webhook_port") != previous_port:
            refresh = getattr(application, "refresh_project_triggers", None)
            if callable(refresh):
                refresh()
        self._background_pref = background
        if hasattr(self, "var_list_box"):
            self.rebuild_var_list()
        if hasattr(self, "apply_debug_options"):
            self.apply_debug_options()
        return True

    def _schedule_ui_preferences_save(self):
        """Write UI preferences once after a burst of toggles."""
        source = getattr(self, "_ui_preferences_save_source", None)
        if source is not None:
            try:
                GLib.source_remove(source)
            except Exception:
                pass
        self._ui_preferences_save_source = GLib.timeout_add(
            self.UI_PREFERENCES_SAVE_MS, self._flush_ui_preferences_save)

    def _flush_ui_preferences_now(self):
        """Cancel a pending preference write and write the live values."""
        source = getattr(self, "_ui_preferences_save_source", None)
        self._ui_preferences_save_source = None
        if source is not None:
            try:
                GLib.source_remove(source)
            except Exception:
                pass
        return self.application_state.persist_ui_preferences()

    def _flush_ui_preferences_save(self):
        if getattr(self, "_shutting_down", False):
            self._ui_preferences_save_source = None
            return GLib.SOURCE_REMOVE
        if not self._flush_ui_preferences_now():
            self._show_error_dialog(
                "Could Not Save Preferences",
                "Isoxya could not write the application settings. "
                "Your changes are still applied for this session.",
            )
        return GLib.SOURCE_REMOVE

    def project_name(self):
        """The current project's bare name (file name without extension)."""
        return os.path.basename(self.state_file_path).removesuffix(".isy")

    def on_project_settings_saved(self, new_config, _new_name=None):
        """Apply project settings to this project only (rename handled apart).

        The config dict is updated *in place* so the dialog, which holds the
        same object, keeps writing to the live project config on every edit.
        """
        new_config = strip_execution_settings(new_config)
        if isinstance(self.webdriver_config, dict) and isinstance(new_config, dict):
            self.webdriver_config.clear()
            self.webdriver_config.update(copy.deepcopy(new_config))
        else:
            self.webdriver_config = copy.deepcopy(new_config)
        apply_viewport_resolution = getattr(
            self, "_apply_browser_viewport_resolution", None)
        if callable(apply_viewport_resolution):
            apply_viewport_resolution()
        self._sync_applied_builtin_profile()
        refresh_eyedropper = getattr(
            self, "_refresh_eyedropper_selector_button", None)
        if callable(refresh_eyedropper):
            refresh_eyedropper()
        saved = self.save_app_state()
        if saved is not False:
            get_application = getattr(self, "get_application", None)
            application = get_application() if callable(get_application) else None
            refresh_triggers = getattr(
                application, "refresh_project_triggers", None)
            if callable(refresh_triggers):
                refresh_triggers()
        return saved

    def switch_to_subflow(self, reference):
        """Open one of the project's subflows in the editor."""
        if getattr(self, "is_running", False):
            return False
        subflow = find_subflow(getattr(self, "subflows", None) or [], reference)
        if subflow is None:
            return False
        return self.open_local_subflow(subflow["name"])

    def switch_back_to_project(self):
        """Return the editor from a subflow to the project."""
        if getattr(self, "is_running", False):
            return False
        return self.leave_local_subflow()

    def _refresh_subflow_state(self):
        """Redraw the parts that show the open subflow."""
        refresh = getattr(self, "refresh_project_settings", None)
        if callable(refresh):
            refresh()
        invalidate = getattr(self, "invalidate_subflow_panel", None)
        if callable(invalidate):
            invalidate()
        banner = getattr(self, "refresh_subflow_banner", None)
        if callable(banner):
            banner()
        apply_viewport_resolution = getattr(
            self, "_apply_browser_viewport_resolution", None)
        if callable(apply_viewport_resolution):
            apply_viewport_resolution()

    def rename_current_project(self, new_name):
        """Rename the open project's file, keeping the backup and open path in sync.

        Returns ``True`` on success.  The old file is only replaced by an atomic
        move, and the previous contents remain available as its ``.bak``.
        """
        if not is_safe_project_name(new_name):
            self._show_error_dialog(
                "Invalid Project Name",
                "Use a single file name without '/' or '\\' characters.",
            )
            return False
        old_path = self.state_file_path
        directory = os.path.dirname(old_path) or "."
        new_path = os.path.join(directory, f"{new_name}.isy")
        if os.path.abspath(new_path) == os.path.abspath(old_path):
            return True
        if os.path.exists(new_path):
            self._show_error_dialog(
                "Project Already Exists",
                f"A project named '{new_name}' already exists:\n{new_path}\n\n"
                "Choose a different name.",
            )
            return False
        try:
            backup_state_file(self.state_file_path, reason="before-rename")
            import shutil
            shutil.move(self.state_file_path, new_path)
        except Exception as exc:
            self._show_error_dialog(
                "Could Not Rename Project",
                f"The project could not be renamed:\n{exc}",
            )
            return False
        # Move the rotating backup alongside, so the renamed project keeps its
        # safety net instead of leaving it orphaned under the old name.
        old_bak = self.state_file_path + ".bak"
        if os.path.exists(old_bak):
            try:
                import shutil
                shutil.move(old_bak, new_path + ".bak")
            except Exception as exc:
                print(f"Could not move project backup: {exc}")
        self.state_file_path = new_path
        self.editor_context = "project"
        self.active_subflow_id = None
        self._main_project_path = new_path
        forget_project(old_path)
        remember_project(new_path)
        return True

    def open_settings_window(self, initial="preferences"):
        """Open (or raise) the independent Settings window."""
        existing = getattr(self, "_settings_window", None)
        if existing is not None:
            try:
                existing.present()
                existing.select(initial)
                self._schedule_settings_onboarding(existing)
                return existing
            except Exception:
                # The window was closed/destroyed; fall through and rebuild.
                self._settings_window = None
        window = SettingsWindow(self, initial=initial)
        self._settings_window = window
        window.connect("close-request",
                       lambda _w: (setattr(self, "_settings_window", None), False)[1])
        window.present()
        self._schedule_settings_onboarding(window)
        return window

    def _schedule_settings_onboarding(self, window):
        """Show the Settings tutorial on the next idle, the first time."""
        from isoxya.ui.view_tutorials import show_view_tutorial

        GLib.idle_add(show_view_tutorial, window, "settings")

    def open_project_manager_window(self):
        """Open or raise the standalone project manager window."""
        application = self.get_application()
        opener = getattr(application, "open_project_manager", None)
        if callable(opener):
            return opener()
        return None

    def on_projects_clicked(self, button):
        """Open the project manager from the empty-state button."""
        return self.open_project_manager_window()

    def _adopt_project(self, filepath, actions, variables, webdriver_config, locked=False,
                       chat=None, ai_run=None, ai_mode="build",
                       project_inputs=None, project_outputs=None,
                       subflow_inputs=None, subflow_description=None,
                       subflow_input_descriptions=None,
                       subflow_tab_mode=None, subflow_tab_profile=None,
                       subflow_resolution=None,
                       local_subflows=None, extension=None,
                       view_state=None, variable_meta=None,
                       browser_session=None):
        """Switch the whole editor over to a project that has already loaded."""
        # The project being left must keep its tabs even when the switch comes
        # before the debounced browser save had a chance to run.
        flush_browser = getattr(self, "_flush_browser_session_save", None)
        if callable(flush_browser):
            try:
                flush_browser()
            except Exception as exc:
                print(f"Could not save the outgoing browser tabs: {exc}")
        # A pending debounced save belongs to the project being left.
        self._cancel_pending_save()
        # Invalidate any in-flight save result from the old project.
        self._save_generation = getattr(self, "_save_generation", 0) + 1
        self._save_pending_after_worker = False
        self._save_synced_generation = -1
        # A worker from the old project must be stopped while the old project
        # is still the active file, so its cancelled run is written there and
        # not into the project we are about to open.
        if getattr(self, "ai_busy", False):
            self.on_ai_stop_clicked(None)
        previous_path = getattr(self, "state_file_path", None)
        previous_main = getattr(self, "_main_project_path", None)
        plan = switch_plan(
            previous_path, previous_main, filepath, filepath)
        save_history = getattr(self, "_save_document_history", None)
        if plan.save_document and callable(save_history):
            save_history(plan.save_document)
        forget_main = getattr(self, "_forget_main_project", None)
        if plan.discard_main and callable(forget_main):
            forget_main(plan.discard_main)
        self.editor_context = "project"
        self.active_subflow_id = None
        self._main_project_path = filepath
        self.state_file_path = filepath
        remember_project(filepath)
        self.actions = actions
        self.variables = variables
        from isoxya.graph import view_state as view_state_module
        from isoxya.variables import registry as variable_registry
        self.view_state = view_state_module.clean_document(view_state,
            variable_registry.all_names(variable_meta or [])) \
            if view_state is not None else view_state_module.empty_document()
        self.browser_session = normalize_browser_session(browser_session)
        self._browser_session_save_dirty = False
        self._pending_browser_session = self.browser_session
        self.variable_meta = list(variable_meta or [])
        refresh = getattr(self, "refresh_detached_actions", None)
        if callable(refresh):
            refresh()
        from isoxya.graph.wiring import restore_transient_references
        from isoxya.variables import library as variable_library
        restore_transient_references(self.actions, self.variable_meta)
        self.variable_meta = variable_library.reconcile(
            self.actions, self.variable_meta, self.variables)
        self.local_subflows = list(local_subflows or [])
        self.extension_section = extension
        self._local_stash = None
        self._active_local = ""
        self._warn_about_missing_subflows()
        self.project_inputs = list(project_inputs or [])
        self.project_outputs = list(project_outputs or [])
        self.subflow_inputs = (list(subflow_inputs)
                               if subflow_inputs is not None else None)
        self.subflow_description = str(subflow_description or "")
        self.subflow_input_descriptions = dict(
            subflow_input_descriptions or {})
        self.subflow_tab_mode = subflow_tab_mode
        self.subflow_tab_profile = subflow_tab_profile
        self.subflow_resolution = subflow_resolution
        self.webdriver_config = webdriver_config
        self.project_locked = bool(locked)
        apply_viewport_resolution = getattr(
            self, "_apply_browser_viewport_resolution", None)
        if callable(apply_viewport_resolution):
            apply_viewport_resolution()
        # The AI conversation belongs to the project, so it is replaced with
        # the one that came with it.  An unfinished run resumes when the chat
        # is opened.  The AI mode is part of the project too.
        self.set_ai_chat(chat, ai_run)
        self.set_ai_mode(ai_mode, save=False)
        self.runtime_variables = copy.deepcopy(variables)
        self.runtime_snapshot = None
        self.current_running_action = None
        self.run_report = None
        self._close_run_report()
        self.flash_action = None
        self.last_focused_action = None
        self.active_parent_list = None
        self._status_error_text = ""
        clear_status_bar_outcome(getattr(self, "status_bar_box", None))
        status_label = getattr(self, "status_label", None)
        if status_label is not None:
            status_label.set_text("Ready")
        sync_status = getattr(self, "_sync_status_bar_mode", None)
        if callable(sync_status):
            sync_status()

        # A subflow switch inside one main project restores that document's
        # console, undo state and journal view.  A different main project
        # starts with clean histories.
        restore_history = getattr(self, "_restore_document_history", None)
        reset_history = getattr(self, "_reset_document_history", None)
        if plan.restore_document and callable(restore_history):
            restore_history(plan.restore_document)
        elif callable(reset_history):
            reset_history()
        self.clipboard_action = None
        self._save_error_path = None

        # Forget the previous project's expanded/collapsed rows so big folders start collapsed.
        self.collapsed_vars = set()
        self.seen_var_paths = set()
        if hasattr(self, "_initialized_collapsed"):
            del self._initialized_collapsed
        self.var_filter_text = ""
        if hasattr(self, "var_search_entry"):
            self.var_search_entry.set_text("")

        self.has_unsaved_changes = False
        self.rebuild_var_list()
        try:
            self.rebuild_list_box(preserve_scroll=False)
        except TypeError:
            # A lightweight host (tests, embeds) may only offer the old
            # no-argument rebuild.
            self.rebuild_list_box()
        self.refresh_project_settings()
        refresh_banner = getattr(self, "refresh_subflow_banner", None)
        if callable(refresh_banner):
            refresh_banner()
        invalidate = getattr(self, "invalidate_subflow_panel", None)
        if callable(invalidate):
            invalidate()
        self.apply_project_lock()
        # The project's own built-in profile must drive the browser panel and
        # the header avatar, exactly as it does on a cold start.
        try:
            self._sync_applied_builtin_profile()
            restore_browser = getattr(self, "_restore_browser_session", None)
            if callable(restore_browser):
                try:
                    restore_browser(self.browser_session)
                except Exception as exc:
                    print(f"Could not restore the project's browser tabs: {exc}")
        finally:
            self._pending_browser_session = None
        if self.actions:
            self.main_stack.set_visible_child_name("list")
        else:
            self.main_stack.set_visible_child_name("empty")

    @staticmethod
    def _apply_profile_choice(config, profile_name):
        """Point a loaded project config at an installed profile."""
        config["builtin_profile"] = profile_name

    def show_loading(self, message="Opening project…"):
        """Show the busy overlay while a project is read and adopted."""
        layer = getattr(self, "loading_layer", None)
        if layer is None:
            return
        label = getattr(self, "loading_label", None)
        if label is not None:
            label.set_text(message)
        spinner = getattr(self, "loading_spinner", None)
        if spinner is not None:
            spinner.start()
        layer.set_visible(True)
        try:
            layer.update_property(
                [Gtk.AccessibleProperty.LABEL], [message])
        except Exception:
            pass

    def hide_loading(self):
        """Hide the busy overlay, whether the open succeeded or failed."""
        spinner = getattr(self, "loading_spinner", None)
        if spinner is not None:
            spinner.stop()
        layer = getattr(self, "loading_layer", None)
        if layer is not None:
            layer.set_visible(False)

    def _read_project_async(self, filepath):
        """Read the project on a worker thread, keeping the spinner alive."""
        from isoxya.app.loading import BackgroundRead
        from isoxya.ui.main_context import pump_main_context

        holder = {}

        def read():
            return read_state_file(
                filepath,
                self.default_variables,
                getattr(self, "default_project_config",
                        DEFAULT_PROJECT_CONFIG),
                include_run=True,
                include_mode=True,
                include_project=True,
                include_subflow_inputs=True,
                include_subflow_description=True,
                include_subflow_input_descriptions=True,
                include_subflow_tab=True,
                include_subflow_resolution=True,
                include_local_subflows=True,
                include_extension=True,
                include_view_state=True,
                include_browser_session=True,
            )

        def done(value):
            holder["value"] = value

        def failed(exc):
            holder["error"] = exc

        BackgroundRead(
            read, on_done=done, on_error=failed,
            pump=pump_main_context,
        ).run()
        if "error" in holder:
            raise holder["error"]
        return holder["value"]

    def load_project_from_path(self, filepath, profile_name=None,
                               profile_token=None, transient_for=None):
        """Open ``filepath``.  Returns ``False`` and keeps the current project
        untouched if the file cannot be read."""
        # ``load_app_state`` treats a missing path as a new, unsaved project.
        # Opening a project is different: a stale recent entry or a deleted
        # file must report an error instead of showing a blank editor.
        if not filepath or not os.path.isfile(filepath):
            self._show_error_dialog(
                "Could Not Open Project",
                f"Isoxya could not read:\n{filepath or '(no file)'}\n\n"
                "The project file does not exist or is not a file.\n\n"
                "The current project was left open and unchanged.",
                transient_for=transient_for,
            )
            return False
        self.show_loading("Opening project…")
        try:
            loaded = self._read_project_async(filepath)
        except StateLoadError as exc:
            self.hide_loading()
            self._show_error_dialog(
                "Could Not Open Project",
                f"Isoxya could not read:\n{filepath}\n\n{exc}\n\n"
                "The current project was left open and unchanged.",
                transient_for=transient_for,
            )
            return False
        except Exception as exc:
            self.hide_loading()
            self._show_error_dialog(
                "Could Not Open Project",
                f"Isoxya could not read:\n{filepath}\n\n{exc}\n\n"
                "The current project was left open and unchanged.",
                transient_for=transient_for,
            )
            return False

        try:
            (actions, variables, webdriver_config, locked, chat,
             ai_run, ai_mode, project_inputs,
             project_outputs, subflow_inputs, subflow_description,
             subflow_input_descriptions, subflow_tab_mode,
             subflow_tab_profile, subflow_resolution, local_subflows,
             extension, view_state, variable_meta, browser_session) = loaded

            if profile_name:
                self._apply_profile_choice(
                    webdriver_config, profile_name)

            self._adopt_project(filepath, actions, variables, webdriver_config,
                                locked=locked, chat=chat, ai_run=ai_run,
                                ai_mode=ai_mode,
                                project_inputs=project_inputs,
                                project_outputs=project_outputs,
                                subflow_inputs=subflow_inputs,
                                subflow_description=subflow_description,
                                subflow_input_descriptions=subflow_input_descriptions,
                                subflow_tab_mode=subflow_tab_mode,
                                subflow_tab_profile=subflow_tab_profile,
                                subflow_resolution=subflow_resolution,
                                local_subflows=local_subflows,
                                extension=extension,
                                view_state=view_state,
                                variable_meta=variable_meta,
                                browser_session=browser_session)
        finally:
            self.hide_loading()
        return True

    def _open_project_with_extras(self, filepath, on_loaded,
                                  transient_for=None):
        """Open a bundle, asking about its embedded extras when it has any."""
        from isoxya.ui.projects.bundle_open import open_bundle_project

        def ready(choice):
            if choice is None:
                return
            if self.load_project_from_path(
                    filepath,
                    profile_name=choice.get("profile_name"),
                    profile_token=choice.get("profile_token"),
                    transient_for=transient_for) and on_loaded:
                on_loaded()

        def failed(exc):
            self._show_error_dialog(
                "Could Not Install Project Extras",
                f"The bundle's embedded content could not be "
                f"installed:\n\n{exc}",
                transient_for=transient_for,
            )

        open_bundle_project(
            transient_for or self, filepath, ready, on_error=failed)

    def request_open_project(self, filepath, on_loaded=None, transient_for=None):
        """Open a project from the projects dialog, first protecting unsaved work."""
        active = getattr(self, "state_file_path", None)
        if active and os.path.abspath(filepath) == os.path.abspath(active):
            # Re-opening the active file would only throw away in-memory edits.
            if on_loaded:
                on_loaded()
            return

        if getattr(self, "is_running", False):
            self._show_error_dialog(
                "Automation Running",
                "Stop the running automation before switching projects.",
                transient_for=transient_for,
            )
            return

        def proceed():
            self._open_project_with_extras(
                filepath, on_loaded, transient_for)

        self.guard_unsaved_changes(proceed, "open another project", transient_for=transient_for)
