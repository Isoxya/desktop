# -*- coding: utf-8 -*-
"""Project locking, interactive state and runtime resets."""

import copy
import os

from gi.repository import Gtk, Adw, GLib

from webstudio.app.command_history import trim_undo_stack
from webstudio.command_engine.builders import settings_command
from webstudio.project import backup_state_file
from webstudio.project.subflows import load_library
from webstudio.settings.defaults import DEFAULT_PROJECT_CONFIG


class WindowLockMixin:
    def set_app_interactive(self, interactive):
        # A locked project stays read-only even after an automation finishes.
        editable = interactive and not self.edits_locked()
        self.list_add_btn.set_sensitive(editable)
        self.center_add_btn.set_sensitive(editable)
        settings_btn = getattr(self, "settings_btn", None)
        if settings_btn is not None:
            settings_btn.set_sensitive(interactive)
        projects_btn = getattr(self, "projects_btn", None)
        if projects_btn is not None:
            projects_btn.set_sensitive(interactive)
        search_btn = getattr(self, "search_btn", None)
        if search_btn is not None:
            search_btn.set_sensitive(interactive)
        # Project settings must not change underneath a running automation.
        # The view stays readable, but every control inside it is disabled.
        configure_view = getattr(self, "configure_view", None)
        if configure_view is not None:
            configure_view.set_sensitive(interactive)
        self.var_type_dropdown.set_sensitive(editable)
        self.add_var_btn.set_sensitive(editable)
        self.rebuild_var_list()
        self.rebuild_list_box()
        update_ai_send = getattr(self, "_ai_update_send_button", None)
        if callable(update_ai_send):
            update_ai_send()

    def edits_locked(self):
        """True while the open project is locked against edits."""
        return bool(getattr(self, "project_locked", False))

    def refuse_edit(self):
        """Explain why an edit was blocked.  Returns True when locked.

        Every mutating entry point funnels through this, so a locked project
        can never be changed even if a code path misses the visual feedback.
        """
        if not self.edits_locked():
            return False
        toast = Adw.Toast.new("This project is locked. Unlock it to edit.")
        self.toast_overlay.add_toast(toast)
        return True

    def apply_project_lock(self):
        """Reflect the lock state on the header button and editing controls."""
        locked = self.edits_locked()
        self.lock_btn.set_icon_name("changes-prevent-symbolic" if locked else "changes-allow-symbolic")
        self.lock_btn.set_tooltip_text(
            "Unlock Editing on This Project" if locked else "Lock Editing on This Project"
        )
        self.lock_btn.remove_css_class("warning")
        if locked:
            self.lock_btn.add_css_class("warning")
        # Keep the Configure page's lock switch in step with the real state.
        ref = getattr(self, "_project_settings_ref", None)
        dlg = ref() if ref is not None else None
        sync = getattr(dlg, "sync_lock_switch", None)
        if sync is not None:
            try:
                sync(locked)
            except Exception as exc:
                print(f"Could not update the Configure lock switch: {exc}")
        settings_window = getattr(self, "_settings_window", None)
        refresh = getattr(settings_window, "refresh_subflows", None)
        if callable(refresh):
            try:
                refresh()
            except Exception as exc:
                print(f"Could not update the subflow page: {exc}")
        self.set_app_interactive(not self.is_running)

    def on_toggle_project_lock_clicked(self, button, use_command=False):
        locking = not self.edits_locked()
        heading = "Lock This Project?" if locking else "Unlock This Project?"
        body = (
            "Actions and variables become read-only, so a working automation "
            "cannot be damaged by a stray click, drag or delete. Running the "
            "automation and the embedded browser keep working."
            if locking else
            "Editing becomes possible again. Any change you make is saved to "
            "the project file like usual."
        )
        dialog = Adw.MessageDialog(
            transient_for=self,
            heading=heading,
            body=body,
        )
        dialog.add_response("cancel", "Cancel")
        # Only the chosen action is added, so only it gets an appearance.
        confirm_id = "lock" if locking else "unlock"
        dialog.add_response(confirm_id, "Lock" if locking else "Unlock")
        dialog.set_response_appearance(
            confirm_id,
            Adw.ResponseAppearance.SUGGESTED if locking
            else Adw.ResponseAppearance.DESTRUCTIVE,
        )
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")

        def on_response(dlg, response_id):
            if response_id == "cancel":
                # Snap the Configure lock switch back to the real state.
                self.apply_project_lock()
                return
            if use_command:
                # The Configure switch goes through the same command as the
                # palette; the header button keeps its direct path.
                line = settings_command([
                    ("lock", "true" if locking else "false"),
                ])
                if not self.run_edit_command(
                        line, context={"from_settings_dialog": True}):
                    self.apply_project_lock()
                return
            self.project_locked = locking
            self.apply_project_lock()
            # Persist right away: the whole point of locking is that it sticks
            # across restarts, and a save failure must not silently drop it
            # (save_app_state reports the failure and keeps the flag set).
            self.save_app_state()
            toast = Adw.Toast.new(
                "Project locked. Editing is disabled." if locking
                else "Project unlocked. Editing is enabled."
            )
            self.toast_overlay.add_toast(toast)

        dialog.connect("response", on_response)
        dialog.present()

    def reset_app_data(self):
        # A locked project is protected from the nuclear option too: unlocking
        # is an explicit, confirmed step, wiping is not.
        if self.refuse_edit():
            return
        # The runner holds references to the live action list and variables.
        # Replacing them underneath a run would make the next step read a
        # half-reset project, so the reset waits for the run to stop.
        if self.is_running:
            self.toast_overlay.add_toast(Adw.Toast.new(
                "Stop the automation before resetting the application."))
            return
        # Keep the pre-reset project instead of deleting it outright.  The
        # timestamped copy is made before the reset is written, so it survives
        # any number of subsequent saves.  If it cannot be made, do not reset:
        # the user asked for a recoverable reset, not an irreversible wipe.
        backup = None
        try:
            backup = backup_state_file(self.state_file_path, reason="before-reset")
        except Exception as e:
            self._show_error_dialog(
                "Could Not Back Up Project",
                f"The application was not reset because the current project could not "
                f"be backed up first:\n\n{e}",
            )
            return

        self.push_undo_state()
        trim_undo_stack(self.undo_stack)
        self.actions = []
        self.variables = copy.deepcopy(self.default_variables)
        self.subflows = load_library()
        self.project_inputs = []
        self.project_outputs = []
        self.runtime_variables = copy.deepcopy(self.variables)
        self.webdriver_config = copy.deepcopy(getattr(
            self, "default_project_config", DEFAULT_PROJECT_CONFIG))

        self.rebuild_var_list(animate=True)
        self.rebuild_list_box()
        self.main_stack.set_visible_child_name("empty")

        # Also re-homes the browser panel if the reset changed the profile.
        if not self.on_webdriver_config_saved():
            return

        if backup:
            message = f"Application reset. Previous project backed up to {os.path.basename(backup)}."
        else:
            message = "Application has been reset to defaults."
        toast = Adw.Toast.new(message)
        self.toast_overlay.add_toast(toast)
