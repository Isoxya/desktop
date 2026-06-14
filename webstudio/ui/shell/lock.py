# -*- coding: utf-8 -*-
"""Project locking, interactive state and runtime resets."""

from gi.repository import Adw, GLib

from webstudio.app import reset as app_reset
from webstudio.app.application_state import ApplicationState
from webstudio.command_engine.builders import settings_command
from webstudio.ui.dialog_helpers import _run_bg
from webstudio.ui.shell.errors import report_status_error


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
        self.add_var_btn.set_sensitive(editable)
        empty_add_btn = getattr(self, "empty_add_var_btn", None)
        if empty_add_btn is not None:
            empty_add_btn.set_sensitive(editable)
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

    def reset_app_settings(self):
        """Restore application-wide settings without deleting user data.

        Projects, browser profiles, subflows, recent-project history and user
        provider manifests stay in place.  Saved AI API keys are removed, but
        project secret variables use different keyring entries and are kept.
        """
        if getattr(self, "_reset_in_progress", False):
            return
        if self.is_running:
            self.toast_overlay.add_toast(Adw.Toast.new(
                "Stop the automation before restoring settings."))
            return

        settings_window = getattr(self, "_settings_window", None)
        discard_key = getattr(
            settings_window, "discard_pending_api_key", None)
        if callable(discard_key):
            discard_key()

        # A queued interface write would otherwise recreate the old
        # preferences after the reset file has been written.
        flush_preferences = getattr(self, "_flush_ui_preferences_now", None)
        if callable(flush_preferences):
            try:
                flush_preferences()
            except Exception as exc:
                print(f"Could not flush preferences before reset: {exc}")

        if not app_reset.reset_app_settings():
            report_status_error(
                self,
                "WebStudio could not write the application settings. "
                "Nothing was changed.",
                heading="Could Not Restore Settings",
            )
            return

        self.application_state.reset_to_defaults()

        # Remove only AI provider keys.  The keyring also holds project secret
        # variable values, which belong to user data and must survive.
        from webstudio.ai.provider_keys import clear_provider_api_keys
        key_errors = clear_provider_api_keys()
        if key_errors:
            providers = ", ".join(provider for provider, _error in key_errors)
            report_status_error(
                self,
                "Settings were restored, but WebStudio could not remove the "
                f"saved API keys for: {providers}. Clear them in AI Settings.",
                heading="Could Not Remove AI Keys",
            )

        if hasattr(self, "var_list_box"):
            self.rebuild_var_list()
        apply_debug = getattr(self, "apply_debug_options", None)
        if callable(apply_debug):
            try:
                apply_debug()
            except Exception as exc:
                print(f"Could not apply debug preferences after reset: {exc}")

        # Cached Settings pages still show the values from before the reset.
        reload_pages = getattr(settings_window, "reload_pages", None)
        if callable(reload_pages):
            GLib.idle_add(reload_pages)

    def reset_app_data(self):
        """Delete every WebStudio file after keeping a backup in Downloads.

        Subflows, imported projects, browser profiles, settings and saved
        secrets all live in directories owned by the application, so the reset
        removes those roots instead of only clearing the open project.  The
        backup is written first; an unwritable Downloads folder aborts the
        reset rather than losing the user's work.
        """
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
        if getattr(self, "_reset_in_progress", False):
            return

        # Cancel pending writes before deleting their targets.  Holding the
        # save lock briefly lets an in-flight worker finish, and bumping the
        # generation makes any queued snapshot skip its write instead of
        # recreating a file after the reset.
        cancel_save = getattr(self, "_cancel_pending_save", None)
        if callable(cancel_save):
            cancel_save()
        save_lock = getattr(self, "_save_lock", None)
        if callable(save_lock):
            with save_lock():
                self._save_generation = getattr(
                    self, "_save_generation", 0) + 1
        flush_preferences = getattr(self, "_flush_ui_preferences_now", None)
        if callable(flush_preferences):
            try:
                flush_preferences()
            except Exception as exc:
                print(f"Could not flush preferences before reset: {exc}")

        # Close the automation browser first: its profile directories live in
        # the data and cache roots that are about to be removed.
        driver = getattr(self, "active_driver", None)
        if driver is not None:
            self._quit_driver_once(driver)
            self.active_driver = None

        # Backing up and deleting hundreds of files can take seconds.  Keep it
        # off the GTK main loop so the window keeps painting and responding.
        self._reset_in_progress = True
        toast = Adw.Toast.new(
            "Backing up application data before resetting…")
        toast.set_timeout(0)
        self._reset_toast = toast
        self.toast_overlay.add_toast(toast)
        _run_bg(
            app_reset.reset_app_data,
            self._finish_app_reset,
            self._fail_app_reset,
        )

    def _finish_app_reset(self, result):
        """Rebuild the live window after the background reset finishes."""
        self._reset_in_progress = False
        self._dismiss_reset_toast()

        # The files are gone, so rebuild the live application-wide settings
        # from the defaults instead of keeping the deleted values in memory.
        self.application_state = ApplicationState()
        self.default_webdriver_config = self.application_state.webdriver_config
        self.ai_config = self.application_state.ai_config
        self.ui_preferences = self.application_state.ui_preferences

        # The reset is final; recovery is the backup, not an in-memory undo
        # that would restore a project whose file was just deleted.
        self.undo_stack = []
        self.redo_stack = []
        self._prepare_empty_project()
        self._refresh_subflow_library()

        self.rebuild_var_list(animate=True)
        self.rebuild_list_box()
        self.main_stack.set_visible_child_name("empty")

        # The driver quit closed the browser tabs.  Point the panel at the
        # fresh Default profile so its automatic replacement tab cannot
        # recreate a profile directory that was just deleted.
        self._applied_builtin_profile = None
        refresh_button = getattr(
            self, "refresh_browser_profile_button", None)
        if callable(refresh_button):
            try:
                refresh_button()
            except Exception as exc:
                print(f"Could not refresh the browser profile button: {exc}")

        # Preferences (where Reset lives) is embedded in the Settings window.
        # Close it: its pages still hold the deleted values, and it is modal
        # to the main window, so the result dialog could not be shown.
        settings_window = getattr(self, "_settings_window", None)
        if settings_window is not None:
            close = getattr(settings_window, "close", None)
            if callable(close):
                try:
                    close()
                except Exception as exc:
                    print(f"Could not close the settings window: {exc}")

        application = self.get_application()
        manager = getattr(application, "_project_manager_window", None)
        if manager is not None:
            refresh = getattr(manager, "refresh_projects_list", None)
            if callable(refresh):
                try:
                    refresh()
                except Exception as exc:
                    print(f"Could not refresh the project manager: {exc}")

        self._show_reset_result(result)

    def _fail_app_reset(self, exc):
        self._reset_in_progress = False
        self._dismiss_reset_toast()
        self._show_error_dialog(
            "Could Not Back Up Application Data",
            "The application was not reset because its data could not be "
            f"backed up first:\n\n{exc}",
        )

    def _dismiss_reset_toast(self):
        toast = getattr(self, "_reset_toast", None)
        self._reset_toast = None
        if toast is None:
            return
        try:
            toast.dismiss()
        except Exception:
            pass

    def _show_reset_result(self, result):
        """Tell the user what was deleted and where the backup is."""
        lines = [
            "WebStudio has been reset to its defaults.",
            "Subflows, projects, browser profiles, settings, and saved "
            "secrets were deleted.",
        ]
        if result.backup:
            lines.append("A backup was saved to:\n" + result.backup)
        else:
            lines.append("There was no application data to back up.")
        if result.errors:
            lines.append("Some items could not be deleted:")
            lines.extend(
                f"{path}: {error}" for path, error in result.errors)
            report_status_error(
                self, "\n".join(lines[-len(result.errors) - 1:]),
                heading="Application Reset")
        dialog = Adw.MessageDialog(
            transient_for=self,
            heading="Application Reset",
            body="\n\n".join(lines),
        )
        dialog.add_response("ok", "OK")
        dialog.set_default_response("ok")
        dialog.set_close_response("ok")
        dialog.present()
