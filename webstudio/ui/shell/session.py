# -*- coding: utf-8 -*-
"""Opening, saving, closing and renaming the current project."""

import os
import json
import copy

from gi.repository import Gtk, Adw, GLib

from webstudio.project import (
    StateLoadError,
    backup_state_file,
    load_app_state as read_state_file,
    save_app_state as write_state_file,
)
from webstudio.project.naming import is_safe_project_name
from webstudio.project.subflows import (
    load_library, missing_subflow_references,
)
from webstudio.projects.recent import forget_project, remember_project
from webstudio.settings.ui.window import SettingsWindow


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
        dialog = Adw.MessageDialog(
            transient_for=transient_for or self,
            heading=heading,
            body=body,
        )
        dialog.add_response("ok", "OK")
        dialog.present()

    def _recovery_state_path(self, original_path):
        """A fresh path used when the original project could not be decoded.

        New work is saved here so the unreadable (but possibly recoverable)
        original file is never overwritten.
        """
        directory = os.path.dirname(original_path) or "."
        base = os.path.basename(original_path)
        stem, ext = os.path.splitext(base)
        if not ext:
            ext = ".webstudio"
        candidate = os.path.join(directory, f"{stem}.recovered{ext}")
        counter = 1
        while os.path.exists(candidate):
            candidate = os.path.join(directory, f"{stem}.recovered-{counter}{ext}")
            counter += 1
        return candidate

    def _load_initial_state(self):
        try:
            (self.actions, self.variables, self.webdriver_config,
             self.project_locked, self.ai_chat,
             self.ai_run, self.ai_mode,
             self.project_inputs, self.project_outputs) = read_state_file(
                self.state_file_path,
                self.default_variables,
                self.default_webdriver_config,
                include_run=True,
                include_mode=True,
                include_project=True,
            )
            self.subflows = load_library()
        except StateLoadError as exc:
            original = self.state_file_path
            backup = None
            try:
                backup = backup_state_file(original, reason="corrupt")
            except Exception as backup_error:
                print(f"Could not back up unreadable project: {backup_error}")
            self.state_file_path = self._recovery_state_path(original)
            self.actions = []
            self.variables = copy.deepcopy(self.default_variables)
            self.webdriver_config = copy.deepcopy(self.default_webdriver_config)
            self.subflows = load_library()
            self.project_inputs = []
            self.project_outputs = []
            self.project_locked = False
            self.ai_run = None
            self.ai_mode = "build"
            self._pending_load_error = (original, backup, self.state_file_path, str(exc))
        # Keep the project manager's recent list in step with the file the
        # application opened at startup.
        remember_project(self.state_file_path)
        if not (isinstance(self.ai_run, dict)
                and self.ai_run.get("active")
                and not self.ai_run.get("cancelled")):
            self.ai_run = None

        self.runtime_variables = copy.deepcopy(self.variables)
        self.has_unsaved_changes = False

    def _show_pending_load_error(self):
        if not self._pending_load_error:
            return False
        original, backup, recovered, detail = self._pending_load_error
        self._pending_load_error = None

        backup_line = f"\n\nA copy was saved to:\n{backup}" if backup else ""
        self._show_error_dialog(
            "Could Not Read Project",
            f"WebStudio could not read:\n{original}\n\n{detail}{backup_line}\n\n"
            f"The original file was left untouched. New work will be saved to:\n{recovered}",
        )
        return False

    def save_app_state(self):
        """Persist the project. Returns ``True`` when the file was written.

        ``has_unsaved_changes`` is only cleared after a successful write, so a
        disk error can never make the close prompt skip the save.
        """
        path = getattr(self, "state_file_path", None)
        if not path:
            self.has_unsaved_changes = True
            self._show_error_dialog(
                "Cannot Save Project",
                "No project file is selected. Open or create a project first.",
            )
            return False

        if write_state_file(path, self.actions, self.variables, self.webdriver_config,
                            locked=self.edits_locked(), chat=self.ai_chat,
                            ai_run=getattr(self, "ai_run", None),
                            ai_mode=getattr(self, "ai_mode", "build"),
                            project_inputs=getattr(self, "project_inputs", []),
                            project_outputs=getattr(self, "project_outputs", [])):
            self.has_unsaved_changes = False
            self._save_error_path = None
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
        # Keep the newest streamed text and the unfinished run on disk.  Do
        # not write over unsaved editor changes here: closing may still be
        # cancelled, and the normal save/discard prompt must stay in charge.
        if ((getattr(self, "ai_busy", False) or self._ai_has_active_run())
                and not self.has_unsaved_changes):
            try:
                self._ai_checkpoint(force=True)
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
            self.destroy()
            return
        self._ask_to_save_on_close()

    def _ask_to_save_on_close(self):
        """Offer to save unsaved editor changes before the window closes."""
        if self._close_dialog_open:
            return True
        self._close_dialog_open = True

        dialog = Adw.MessageDialog(
            transient_for=self,
            heading="Unsaved Changes",
            body=f"You have unsaved changes in '{self._project_name()}'. "
                 "Do you want to save before quitting?",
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
                    self.destroy()
                else:
                    self._shutting_down = False
            elif response_id == "discard":
                self.has_unsaved_changes = False
                self.destroy()
            else:
                self._shutting_down = False

        dialog.connect("response", on_response)
        dialog.present()
        return True

    def on_app_settings_saved(self, new_config, _new_name=None):
        """Persist the application-wide settings; leave the open project alone.

        Editing *Preferences* changes what future projects start from.  The
        project that is currently open keeps its own settings.
        """
        if not self.application_state.save_webdriver_config(new_config):
            self._show_error_dialog(
                "Could Not Save Preferences",
                "WebStudio could not write the application settings. "
                "Your changes are still applied for this session.",
            )
        # Preferences only change the template for future projects.  Sync here
        # solely to repair a header/tab mismatch left by an older build; the
        # open project keeps its own built-in profile.
        self._sync_applied_builtin_profile()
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
        """Persist interface preferences and refresh the visible variables."""
        if not self.application_state.save_ui_preferences(new_config):
            self._show_error_dialog(
                "Could Not Save Preferences",
                "WebStudio could not write the application settings. "
                "Your changes are still applied for this session.",
            )
        if hasattr(self, "var_list_box"):
            self.rebuild_var_list()
        return True

    def project_name(self):
        """The current project's bare name (file name without extension)."""
        return os.path.basename(self.state_file_path).removesuffix(".webstudio")

    def on_project_settings_saved(self, new_config, _new_name=None):
        """Apply project settings to this project only (rename handled apart).

        The config dict is updated *in place* so the dialog, which holds the
        same object, keeps writing to the live project config on every edit.
        """
        if isinstance(self.webdriver_config, dict) and isinstance(new_config, dict):
            self.webdriver_config.clear()
            self.webdriver_config.update(copy.deepcopy(new_config))
        else:
            self.webdriver_config = copy.deepcopy(new_config)
        self._sync_applied_builtin_profile()
        return self.save_app_state()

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
        forget_project(old_path)
        remember_project(new_path)
        return True

    def open_settings_window(self, initial="project_manager"):
        """Open (or raise) the Settings window with its sidebar of pages."""
        existing = getattr(self, "_settings_window", None)
        if existing is not None:
            try:
                existing.present()
                existing.select(initial)
                return existing
            except Exception:
                # The window was closed/destroyed; fall through and rebuild.
                self._settings_window = None
        window = SettingsWindow(self, initial=initial)
        self._settings_window = window
        window.connect("close-request",
                       lambda w: (setattr(self, "_settings_window", None), False)[1])
        window.present()
        return window

    def on_projects_clicked(self, button):
        """Projects now live in the unified Settings window."""
        return self.open_settings_window("project_manager")

    def _adopt_project(self, filepath, actions, variables, webdriver_config, locked=False,
                       chat=None, ai_run=None, ai_mode="build",
                       project_inputs=None, project_outputs=None):
        """Switch the whole editor over to a project that has already loaded."""
        # A worker from the old project must be stopped while the old project
        # is still the active file, so its cancelled run is written there and
        # not into the project we are about to open.
        if getattr(self, "ai_busy", False):
            self.on_ai_stop_clicked(None)
        self.state_file_path = filepath
        remember_project(filepath)
        self.actions = actions
        self.variables = variables
        self.subflows = load_library()
        self._warn_about_missing_subflows()
        self.project_inputs = list(project_inputs or [])
        self.project_outputs = list(project_outputs or [])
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
        self.flash_action = None
        self.last_focused_action = None
        self.active_parent_list = None

        # Undo history belongs to the project that was open, not this one.
        self.undo_stack.clear()
        self.redo_stack.clear()
        self._clear_command_history()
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
        self.rebuild_list_box()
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
        from webstudio.browser import profiles as browser_profiles

        token = token or browser_profiles.browser_token(
            config.get("browser"), config.get("browser_type"))
        key = ("builtin_profile"
               if token == browser_profiles.BUILTIN_TOKEN else "profile")
        config[key] = profile_name

    def load_project_from_path(self, filepath, profile_name=None,
                               profile_token=None):
        """Open ``filepath``.  Returns ``False`` and keeps the current project
        untouched if the file cannot be read."""
        try:
            (actions, variables, webdriver_config, locked, chat,
             ai_run, ai_mode, project_inputs,
             project_outputs) = read_state_file(
                filepath,
                self.default_variables,
                self.default_webdriver_config,
                include_run=True,
                include_mode=True,
                include_project=True,
            )
        except StateLoadError as exc:
            self._show_error_dialog(
                "Could Not Open Project",
                f"WebStudio could not read:\n{filepath}\n\n{exc}\n\n"
                "The current project was left open and unchanged.",
            )
            return False

        if profile_name:
            self._apply_profile_choice(
                webdriver_config, profile_name, profile_token)

        self._adopt_project(filepath, actions, variables, webdriver_config,
                            locked=locked, chat=chat, ai_run=ai_run,
                            ai_mode=ai_mode,
                            project_inputs=project_inputs,
                            project_outputs=project_outputs)
        return True

    def _open_project_with_profile_choice(self, filepath, on_loaded,
                                          transient_for=None):
        """Open a bundle, asking about its embedded profile when it has one."""
        from webstudio.project.bundle import bundle_profile

        profile = bundle_profile(filepath)
        if profile is None:
            if self.load_project_from_path(filepath) and on_loaded:
                on_loaded()
            return

        from webstudio.browser.ui.profile_prompt import prompt_embedded_profile

        def on_choice(action, name, token):
            if action == "cancel":
                return
            if action == "install":
                from webstudio.project.bundle import install_bundle_extras

                try:
                    installed = install_bundle_extras(
                        filepath, install_subflows=False,
                        install_profile=True)
                except Exception as exc:
                    self._show_error_dialog(
                        "Could Not Install Profile",
                        f"The embedded browser profile could not be "
                        f"installed:\n\n{exc}",
                        transient_for=transient_for,
                    )
                    return
                record = installed.get("profile") or {}
                name = record.get("name") or profile.get("name")
                token = record.get("token") or profile.get("token")
            if self.load_project_from_path(
                    filepath, profile_name=name, profile_token=token) and on_loaded:
                on_loaded()

        prompt_embedded_profile(
            transient_for or self, profile, on_choice)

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
            self._open_project_with_profile_choice(
                filepath, on_loaded, transient_for)

        self.guard_unsaved_changes(proceed, "open another project", transient_for=transient_for)
