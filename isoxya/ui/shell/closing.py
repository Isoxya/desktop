# -*- coding: utf-8 -*-
"""Closing and quitting a window while flows are running.

The editor holds a run of its own, so it cannot close mid-run; the project
manager's flows belong to the application and can outlive their window.  This
mixin owns the order of those questions, which every path out of a window
shares: the close button, Ctrl+Q, and the project manager's own close.
"""


class WindowClosingMixin:
    # Set while a close is being re-run after the user agreed to stop the
    # application's flows, so the question is not asked twice.
    _runs_confirmed = False

    def on_close_request(self, window):
        # A run that belongs to this window cannot outlive it: there would be
        # nowhere to show its progress or ask what to do about a failure.
        if self._run_in_progress():
            application = self.get_application()
            if not getattr(application, "_quitting", False):
                self._show_error_dialog(
                    "Automation Running",
                    "Stop the running automation before closing this "
                    "project.",
                    transient_for=window)
                self._cancel_quit()
                return True
            # Quitting: offer to stop this run and quit, instead of refusing
            # and leaving the user with no way out.
            if getattr(self, "_stop_then", None) is not None:
                return True
            confirm = getattr(application, "confirm_closing", None)
            if callable(confirm) and confirm(self, self._close_after_runs):
                return True
            self.stop_run_then(self._close_after_runs)
            return True
        # Flows started from the project manager keep running without this
        # window, unless closing it ends the application.  Ask before
        # anything else, so cancelling leaves the editor exactly as it was.
        if self._runs_confirmed:
            self._runs_confirmed = False
        else:
            confirm = getattr(self.get_application(), "confirm_closing", None)
            if callable(confirm) and confirm(self, self._close_after_runs):
                return True
        # Tabs may close while the window is shutting down; never turn that
        # into recorded workflow actions.
        self._shutting_down = True
        # A finished run keeps its browser tab and temporary profile open.
        # The window is going away, so release them before the snapshot.
        if getattr(self, "run_complete", False):
            exit_run = getattr(self, "_exit_run_mode", None)
            if callable(exit_run):
                exit_run("")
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

    def _close_after_runs(self):
        """The user agreed to stop the running flows: close for real."""
        self._runs_confirmed = True
        self.close()

    def _resume_close_after_profiles(self, _error=None):
        """Continue a close that waited for the profile snapshot."""
        self._close_after_profiles = False
        self._set_profile_saving_status(False)
        if not self.has_unsaved_changes:
            self._flush_pending_configure_edits()
            flush_browser = getattr(self, "_flush_browser_session_save", None)
            if callable(flush_browser):
                try:
                    flush_browser()
                except Exception as exc:
                    print(f"Could not save the open browser tabs: {exc}")
            self._return_to_project_manager()
            return
        self._ask_to_save_on_close()

    def _flush_pending_configure_edits(self):
        """Keep a debounced trigger edit when the project is about to close."""
        dialog = getattr(self, "_configure_dialog", None)
        flush = getattr(dialog, "flush_pending_trigger_edits", None)
        if not callable(flush):
            return True
        try:
            return flush() is not False
        except Exception as exc:
            print(f"Could not save automatic-run changes: {exc}")
            return False

    def _discard_pending_configure_edits(self):
        """Drop a debounced trigger edit when the project is discarded."""
        dialog = getattr(self, "_configure_dialog", None)
        discard = getattr(dialog, "discard_pending_trigger_edits", None)
        if not callable(discard):
            return True
        try:
            return discard() is not False
        except Exception as exc:
            print(f"Could not discard automatic-run changes: {exc}")
            return False

    def _return_to_project_manager(self):
        """Close the editor and let the application take over: it ends when
        nothing else is open, and shows the project manager when something
        is."""
        application = self.get_application()
        for name in ("close_editor", "return_to_project_manager"):
            opener = getattr(application, name, None)
            if callable(opener):
                opener(self)
                return
        self.destroy()

    def _cancel_quit(self):
        """A quit that was waiting on this window is off."""
        cancel = getattr(self.get_application(), "cancel_quit", None)
        if callable(cancel):
            cancel()

