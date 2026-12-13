# -*- coding: utf-8 -*-
"""How the editor's visible run ends or starts again."""

from isoxya.runs.restart import restart_budget
from isoxya.runs.retry import retry_budget
from isoxya.settings.success import (
    SUCCESS_RESTART, notify_on_failure, success_behavior,
)


class RunSuccessMixin:
    """Success, automatic failure restart, and end handling for the editor."""

    def _finish_run_success(self, message):
        """Stay in run mode after a successful run until the user leaves."""
        self.is_running = True
        self.run_complete = True
        self.run_failed_pending = False
        self._set_recovery_buttons(False)
        self._hide_debug_controls()
        self.failed_run_index = None
        self.failed_run_snapshot = None
        self.failed_run_error = None
        self.current_running_action = None
        self.active_process = None
        self.stop_requested = False
        self.is_paused = False
        with self.pause_cond:
            self.pause_cond.notify_all()
        self.pause_btn.set_visible(False)
        self.pause_btn.set_sensitive(False)
        self.play_again_btn.set_visible(True)
        self.play_again_btn.set_sensitive(True)
        self.play_btn.set_label("Success")
        # The success text already says what happened; a check icon would
        # duplicate the run outcome shown by the status bar tint.
        self.play_btn.set_icon_name("")
        self.play_btn.set_tooltip_text(
            "The run finished. Press to return to edit mode.")
        self.play_btn.remove_css_class("destructive-action")
        self.play_btn.add_css_class("suggested-action")
        self.rebuild_list_box()
        first_line = message.splitlines()[0] if message else ""
        self.status_label.set_text(first_line)
        self.refresh_journal_view()
        notify = getattr(self, "_notify_run_ui_observer", None)
        if callable(notify):
            notify()
        self._continue_after_stop()

    def _restart_run(self, *, keep_restart_budget=False,
                     keep_retry_budget=False):
        """Start the same run again from the beginning."""
        scope = getattr(self, "_run_scope_actions", None)
        scoped = bool(getattr(self, "_run_scoped", False)) and scope is not None
        if not scoped:
            # A document restart is the historical path; keep its call shape
            # stable for lightweight host implementations.
            self._begin_new_run(
                keep_restart_budget=keep_restart_budget,
                keep_retry_budget=keep_retry_budget)
            return True
        self._begin_new_run(
            test_scope=(list(scope) if scope is not None else None),
            test_label=getattr(self, "_test_run_label", ""),
            scoped=True, durable_journal=False, reuse_driver=True,
            keep_restart_budget=keep_restart_budget,
            keep_retry_budget=keep_retry_budget)
        return True

    def _apply_success_behavior(self, message):
        """End or restart after success; return whether a restart began.

        A probe keeps the old success state and is then returned to editing by
        ``_notify_test_run_finished``.  A restart reuses the same restart
        budget, while the failure retry budget and the run report are fresh
        for each new run.
        """
        if getattr(self, "_test_run_on_finish", None) is not None:
            self._finish_run_success(message)
            return False
        if (getattr(self, "_stop_then", None) is not None
                or getattr(self, "stop_requested", False)):
            # A close or a quit is waiting for this run to let go.  Do not
            # start another one underneath it.
            self._exit_run_mode(message)
            return False
        config = getattr(self, "webdriver_config", None)
        if success_behavior(config) == SUCCESS_RESTART:
            budget = getattr(self, "_restart_budget", None)
            if budget is None:
                budget = restart_budget(config)
                self._restart_budget = budget
            if budget.allow():
                budget.consume()
                return self._restart_run(keep_restart_budget=True)
        self._exit_run_mode(message)
        return False

    def _restart_failed_run(self, message):
        """Restart after an automatic failure Retry, or end when exhausted.

        The manual Retry button keeps its action-level recovery.  This method
        is only for the project setting ``on_run_end_fail=retry``.
        """
        config = getattr(self, "webdriver_config", None)
        budget = getattr(self, "_retry_budget", None)
        if budget is None:
            budget = retry_budget(config)
            self._retry_budget = budget
        if not budget.allow():
            self._end_failed_run(str(message or ""))
            return False
        budget.consume()
        return self._restart_run(keep_retry_budget=True)

    def _failure_alert_enabled(self):
        """Whether this project asked for a failure notice."""
        return notify_on_failure(getattr(self, "webdriver_config", None))

    def _end_failed_run(self, message):
        """End a failed run and remember why, for its failure notice."""
        self._failure_end_message = str(message or "")
        self._stop_failed_run()
