# -*- coding: utf-8 -*-
"""Opening, saving, closing and renaming the current project."""

import os
import copy
import threading

from gi.repository import Gtk, Adw, GLib

from webstudio.app.document_sessions import switch_plan
from webstudio.project import (
    StateLoadError,
    backup_state_file,
    load_app_state as read_state_file,
    save_app_state as write_state_file,
)
from webstudio.project.naming import is_safe_project_name
from webstudio.project.subflows import (
    find_subflow, is_library_path, load_library, missing_subflow_references,
    subflow_name,
)
from webstudio.projects.recent import forget_project, remember_project
from webstudio.settings.defaults import DEFAULT_PROJECT_CONFIG
from webstudio.settings.execution import strip_execution_settings
from webstudio.settings.ui.window import SettingsWindow
from webstudio.ui.shell.errors import report_status_error
from webstudio.ui.shell.status_bar import clear_status_bar_outcome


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
            "Import the project file in Settings → Subflows.")
        toast.set_timeout(10)

        def show():
            overlay.add_toast(toast)
            return False

        GLib.idle_add(show)

    def _project_name(self):
        if not self.state_file_path:
            return "project"
        return os.path.basename(self.state_file_path).removesuffix(".webstudio")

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
        return {
            "state_file_path": self.state_file_path,
            "actions": copy.deepcopy(self.actions),
            "variables": copy.deepcopy(self.variables),
            "webdriver_config": copy.deepcopy(self.webdriver_config),
            "locked": self.edits_locked(),
            "chat": copy.deepcopy(self.ai_chat),
            "ai_run": copy.deepcopy(getattr(self, "ai_run", None)),
            "ai_mode": getattr(self, "ai_mode", "build"),
            "project_inputs": copy.deepcopy(
                getattr(self, "project_inputs", [])),
            "project_outputs": copy.deepcopy(
                getattr(self, "project_outputs", [])),
            "subflow_inputs": copy.deepcopy(
                getattr(self, "subflow_inputs", None)),
            "subflow_protected": copy.deepcopy(
                getattr(self, "subflow_protected", None)),
            "subflow_description": (
                getattr(self, "subflow_description", "") or None),
            "subflow_input_descriptions": copy.deepcopy(
                getattr(self, "subflow_input_descriptions", {}) or None),
            "subflow_tab_mode": copy.deepcopy(
                getattr(self, "subflow_tab_mode", None)),
            "subflow_tab_profile": copy.deepcopy(
                getattr(self, "subflow_tab_profile", None)),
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
            name="webstudio-project-save",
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
                    f"WebStudio could not write to:\n{path}\n\n"
                    "Your changes are still in memory. Check that the folder "
                    "exists and is writable, then try again (Ctrl+S).",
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
                f"WebStudio could not write to:\n{path}\n\n"
                "Your changes are still in memory. Check that the folder exists and is "
                "writable, then try again (Ctrl+S).",
            )
        return False

    def guard_unsaved_changes(self, on_proceed, action="continue", transient_for=None):
        """Run ``on_proceed`` after offering to save any unsaved changes.

        Cancelling leaves the current project untouched.  If saving fails the
        action is aborted rather than discarded.
        """
        if not self.has_unsaved_changes:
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
                if self.save_app_state():
                    on_proceed()
            elif response_id == "discard":
                on_proceed()

        dialog.connect("response", on_response)
        dialog.present()

    def on_close_request(self, window):
        # Tabs may close while the window is shutting down; never turn that
        # into recorded workflow actions.
        self._shutting_down = True
        # A debounced preference write may still be waiting; close is the last
        # chance to keep the user's choice.
        if getattr(self, "_ui_preferences_save_source", None) is not None:
            self._flush_ui_preferences_now()
        # Keep the newest streamed text and the unfinished run on disk.  Do
        # not write over unsaved editor changes here: closing may still be
        # cancelled, and the normal save/discard prompt must stay in charge.
        # The checkpoint blocks here because the window may be destroyed
        # before a worker finishes; it also waits for an in-flight checkpoint
        # that a run transition started earlier.
        pending_save = (getattr(self, "_save_in_flight", False)
                        or getattr(self, "_save_pending_after_worker", False))
        if ((getattr(self, "ai_busy", False) or self._ai_has_active_run()
                or pending_save) and not self.has_unsaved_changes):
            try:
                self._ai_checkpoint(force=True, blocking=True)
            except Exception as exc:
                print(f"Could not save the AI run before closing: {exc}")
        # Profiles may hold mutations from browsing or from a run that was
        # interrupted.  Snapshot them on a worker thread and finish closing
        # once the last write landed: zipping them inline froze the window and
        # made quitting look hung.  The snapshot also runs when the close is
        # cancelled -- it is idempotent, nothing is lost either way.
        if getattr(self, "_close_after_profiles", False):
            return True
        self._close_after_profiles = True
        self._set_profile_saving_status(True)
        self._sync_profiles_then(self._resume_close_after_profiles)
        return True

    def _resume_close_after_profiles(self, _error=None):
        """Continue a close that waited for the profile snapshot."""
        self._close_after_profiles = False
        self._set_profile_saving_status(False)
        if not self.has_unsaved_changes:
            self._return_to_project_manager()
            return
        self._ask_to_save_on_close()

    def _return_to_project_manager(self):
        """Close the editor and let the project manager take over again."""
        application = self.get_application()
        opener = getattr(application, "return_to_project_manager", None)
        if callable(opener):
            opener(self)
            return
        self.destroy()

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
                if self.save_app_state():
                    self._return_to_project_manager()
                else:
                    self._shutting_down = False
            elif response_id == "discard":
                self.has_unsaved_changes = False
                self._return_to_project_manager()
            else:
                self._shutting_down = False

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
                "WebStudio could not write the application settings. "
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
                "WebStudio could not write the AI settings. "
                "Your changes are still applied for this session.",
            )
        return True

    def on_ui_preferences_saved(self, new_config, _new_name=None):
        """Apply interface preferences and coalesce their file write."""
        self.application_state.set_ui_preferences(new_config)
        self._schedule_ui_preferences_save()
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
                "WebStudio could not write the application settings. "
                "Your changes are still applied for this session.",
            )
        return GLib.SOURCE_REMOVE

    def project_name(self):
        """The current project's bare name (file name without extension)."""
        return os.path.basename(self.state_file_path).removesuffix(".webstudio")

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
        self._sync_applied_builtin_profile()
        return self.save_app_state()

    def on_subflow_inputs_saved(self, selected):
        """Save which variables a library subflow exposes to callers.

        The subflow library is application-level state, so this writes its
        project file directly instead of going through the project command
        engine.  Normal project Configure changes keep their command path.
        """
        if not is_library_path(getattr(self, "state_file_path", None)):
            return False
        previous = copy.deepcopy(getattr(self, "subflow_inputs", None))
        self.subflow_inputs = [str(name) for name in selected or []]
        if not self.save_app_state():
            self.subflow_inputs = previous
            return False
        self._refresh_subflow_library()
        return True

    def on_subflow_protected_saved(self, protected):
        """Save the reserved protection flag on a library subflow."""
        if not is_library_path(getattr(self, "state_file_path", None)):
            return False
        previous = copy.deepcopy(getattr(self, "subflow_protected", None))
        self.subflow_protected = bool(protected)
        if not self.save_app_state():
            self.subflow_protected = previous
            return False
        self._refresh_subflow_library()
        return True

    def on_subflow_description_saved(self, description):
        """Save the human-readable description of a library subflow."""
        if not is_library_path(getattr(self, "state_file_path", None)):
            return False
        previous = getattr(self, "subflow_description", "")
        self.subflow_description = str(description or "").strip()
        if not self.save_app_state():
            self.subflow_description = previous
            return False
        self._refresh_subflow_library()
        return True

    def on_subflow_input_descriptions_saved(self, descriptions):
        """Save the per-input descriptions of a library subflow."""
        if not is_library_path(getattr(self, "state_file_path", None)):
            return False
        previous = copy.deepcopy(
            getattr(self, "subflow_input_descriptions", {}))
        self.subflow_input_descriptions = dict(descriptions or {})
        if not self.save_app_state():
            self.subflow_input_descriptions = previous
            return False
        self._refresh_subflow_library()
        return True

    def switch_to_subflow(self, reference):
        """Open a library subflow in the editor.

        Protection is a command-engine rule, not an editor rule: the user can
        still open a protected subflow from the library, while
        ``subflows\\switch_to`` refuses it so AI cannot edit it.

        The project that was open stays remembered so ``switch_back_to_project``
        can return to it.  The caller is responsible for asking about unsaved
        changes; commands refuse to switch instead of discarding them.
        """
        if getattr(self, "is_running", False):
            return False
        subflow = find_subflow(getattr(self, "subflows", None) or [], reference)
        if subflow is None:
            return False
        path = str(subflow.get("path") or "")
        if not is_library_path(path):
            return False
        current = getattr(self, "state_file_path", None)
        if current and not is_library_path(current):
            self._main_project_path = current
        if not self.load_project_from_path(path):
            return False
        return True

    def switch_back_to_project(self):
        """Return the editor from a subflow to the project it was opened from."""
        if getattr(self, "is_running", False):
            return False
        path = getattr(self, "_main_project_path", None)
        if not path or not os.path.isfile(path):
            return False
        if not is_library_path(path) and self.load_project_from_path(path):
            return True
        return False

    def _refresh_subflow_library(self):
        """Reload subflow records after changing one of their files."""
        self.subflows = load_library()
        settings_window = getattr(self, "_settings_window", None)
        if settings_window is not None:
            settings_window.refresh_subflows()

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
        new_path = os.path.join(directory, f"{new_name}.webstudio")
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
        if is_library_path(new_path):
            self.editor_context = "subflow"
            self.active_subflow_id = subflow_name(new_path)
        else:
            self.editor_context = "project"
            self.active_subflow_id = None
            self._main_project_path = new_path
        forget_project(old_path)
        remember_project(new_path)
        return True

    def open_settings_window(self, initial="preferences", *, transient_for=None):
        """Open (or raise) the Settings window with its sidebar of pages."""
        # Project settings moved into the main window's Configure view.  Keep
        # the old destination name working for saved shortcuts.
        if initial == "project_settings":
            self.show_center_view("configure")
            return None
        # Project management is now its own window.  Keep the old name working
        # for shortcuts or callers that still ask Settings for it.
        if initial == "project_manager":
            return self.open_project_manager_window()
        existing = getattr(self, "_settings_window", None)
        if existing is not None:
            try:
                existing.present()
                existing.select(initial)
                return existing
            except Exception:
                # The window was closed/destroyed; fall through and rebuild.
                self._settings_window = None
        window = SettingsWindow(
            self, initial=initial, transient_for=transient_for)
        self._settings_window = window
        window.connect("close-request",
                       lambda _w: (setattr(self, "_settings_window", None), False)[1])
        window.present()
        return window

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
                       subflow_inputs=None, subflow_protected=None,
                       subflow_description=None,
                       subflow_input_descriptions=None,
                       subflow_tab_mode=None, subflow_tab_profile=None):
        """Switch the whole editor over to a project that has already loaded."""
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
        on_subflow = is_library_path(filepath)
        if on_subflow:
            next_main = previous_main
            if (not next_main and previous_path
                    and not is_library_path(previous_path)):
                next_main = previous_path
        else:
            next_main = filepath
        plan = switch_plan(
            previous_path, previous_main, filepath, next_main)
        save_history = getattr(self, "_save_document_history", None)
        if plan.save_document and callable(save_history):
            save_history(plan.save_document)
        forget_main = getattr(self, "_forget_main_project", None)
        if plan.discard_main and callable(forget_main):
            forget_main(plan.discard_main)
        if on_subflow:
            self.editor_context = "subflow"
            self.active_subflow_id = subflow_name(filepath)
            if (not getattr(self, "_main_project_path", None)
                    and previous_path
                    and not is_library_path(previous_path)):
                self._main_project_path = previous_path
        else:
            self.editor_context = "project"
            self.active_subflow_id = None
            self._main_project_path = filepath
        self.state_file_path = filepath
        remember_project(filepath)
        self.actions = actions
        self.variables = variables
        self.subflows = load_library()
        self._warn_about_missing_subflows()
        self.project_inputs = list(project_inputs or [])
        self.project_outputs = list(project_outputs or [])
        self.subflow_inputs = (list(subflow_inputs)
                               if subflow_inputs is not None else None)
        self.subflow_protected = (bool(subflow_protected)
                                  if subflow_protected is not None else None)
        self.subflow_description = str(subflow_description or "")
        self.subflow_input_descriptions = dict(
            subflow_input_descriptions or {})
        self.subflow_tab_mode = subflow_tab_mode
        self.subflow_tab_profile = subflow_tab_profile
        settings_window = getattr(self, "_settings_window", None)
        if settings_window is not None:
            settings_window.refresh_subflows()
        self.webdriver_config = webdriver_config
        self.project_locked = bool(locked)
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
        self.apply_project_lock()
        # The project's own built-in profile must drive the browser panel and
        # the header avatar, exactly as it does on a cold start.
        self._sync_applied_builtin_profile()
        if self.actions:
            self.main_stack.set_visible_child_name("list")
        else:
            self.main_stack.set_visible_child_name("empty")

    @staticmethod
    def _apply_profile_choice(config, profile_name, token=None):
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
        from webstudio.app.loading import BackgroundRead
        from webstudio.ui.main_context import pump_main_context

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
                include_subflow_protected=True,
                include_subflow_description=True,
                include_subflow_input_descriptions=True,
                include_subflow_tab=True,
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
                f"WebStudio could not read:\n{filepath or '(no file)'}\n\n"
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
                f"WebStudio could not read:\n{filepath}\n\n{exc}\n\n"
                "The current project was left open and unchanged.",
                transient_for=transient_for,
            )
            return False
        except Exception as exc:
            self.hide_loading()
            self._show_error_dialog(
                "Could Not Open Project",
                f"WebStudio could not read:\n{filepath}\n\n{exc}\n\n"
                "The current project was left open and unchanged.",
                transient_for=transient_for,
            )
            return False

        try:
            (actions, variables, webdriver_config, locked, chat,
             ai_run, ai_mode, project_inputs,
             project_outputs, subflow_inputs,
             subflow_protected, subflow_description,
             subflow_input_descriptions, subflow_tab_mode,
             subflow_tab_profile) = loaded

            if profile_name:
                self._apply_profile_choice(
                    webdriver_config, profile_name, profile_token)

            self._adopt_project(filepath, actions, variables, webdriver_config,
                                locked=locked, chat=chat, ai_run=ai_run,
                                ai_mode=ai_mode,
                                project_inputs=project_inputs,
                                project_outputs=project_outputs,
                                subflow_inputs=subflow_inputs,
                                subflow_protected=subflow_protected,
                                subflow_description=subflow_description,
                                subflow_input_descriptions=subflow_input_descriptions,
                                subflow_tab_mode=subflow_tab_mode,
                                subflow_tab_profile=subflow_tab_profile)
        finally:
            self.hide_loading()
        return True

    def _open_project_with_extras(self, filepath, on_loaded,
                                  transient_for=None):
        """Open a bundle, asking about its embedded extras when it has any."""
        from webstudio.projects.ui.bundle_open import open_bundle_project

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
