# -*- coding: utf-8 -*-
import copy
import threading
import queue
import time
import traceback
import uuid
from webstudio.actions.registry import validate_action
from webstudio.actions.tree import iter_actions
from webstudio.actions.runtime.execution.journal import discard_journal
from webstudio.actions.runtime.debug import DebugController
from webstudio.actions.runtime.interpreter import (
    execute_actions, execute_skipped_action, next_index_after_skip,
    resume_actions,
)
from webstudio.actions.runtime.recovery import continuation_root
from webstudio.actions.runtime.support import snapshot_vars
from webstudio.actions.runtime.process import stop_process
from webstudio.actions.ui.user_prompt import UserPromptDialog
from webstudio.project.subflows import apply_input_defaults
from webstudio.secrets import redact_text, resolve_secret_refs
from webstudio.settings.execution import execution_config
from webstudio.settings.failure import (
    FAILURE_ASK, FAILURE_END, FAILURE_RETRY, FAILURE_SKIP,
    failure_behavior,
)
from webstudio.ui.animation import flash
from gi.repository import Adw, GLib

from webstudio.app.events import (
    ActionStarted, Highlight, RunFailed, RunFinished, RunPaused, RunStarted,
    StatusUpdate, UserPrompt, VariablesUpdated,
)
from webstudio.app.run_outcome import (
    FAILED, RUNNING, outcome_for_failed_event, outcome_for_finished,
)
from webstudio.app.workers import start_daemon_thread
from webstudio.runs.notices import (
    ATTENTION, FAILED as NOTICE_FAILED, STOPPED as NOTICE_STOPPED,
    SUCCESS as NOTICE_SUCCESS,
)
from webstudio.ui.shell.errors import report_status_error
from webstudio.ui.shell.run_stop import WindowRunStopMixin
from webstudio.ui.shell.run_notice import (
    announce_editor_run, finished_detail, safe_line, withdraw_editor_run,
)
from webstudio.ui.shell.status_bar import (
    clear_status_bar_outcome, set_status_bar_outcome,
)

from webstudio.ui.icons import Icon

class WindowRunnerMixin(WindowRunStopMixin):
    def _append_journal_status(self, status, text=None):
        """Add a timeline status when the window provides a journal view."""
        add_status = getattr(self, "add_journal_status", None)
        if callable(add_status):
            add_status(status, text)

    def _sync_status_bar_mode(self):
        """Show command text while idle and run/AI/error status while busy."""
        running = bool(getattr(self, "is_running", False))
        ai_status = bool(str(getattr(self, "_ai_status_text", "") or "").strip())
        error_status = bool(
            str(getattr(self, "_status_error_text", "") or "").strip())
        log_visible = running or ai_status or error_status
        action_visible = not running and not ai_status and not error_status
        log_label = getattr(self, "status_label", None)
        action_label = getattr(self, "command_status_label", None)
        if log_label is not None:
            log_label.set_visible(log_visible)
        log_marquee = getattr(self, "status_marquee", None)
        if log_marquee is not None:
            log_marquee.set_visible(log_visible)
        if action_label is not None:
            action_label.set_visible(action_visible)
        action_marquee = getattr(self, "command_status_marquee", None)
        if action_marquee is not None:
            action_marquee.set_visible(action_visible)

    def _quit_driver_once(self, driver=None):
        """Close the automation browser once, from whichever thread stops it."""
        driver = driver or getattr(self, "active_driver", None)
        if driver is None:
            return
        lock = getattr(self, "_driver_quit_lock", None)
        if lock is None:
            lock = threading.Lock()
            self._driver_quit_lock = lock
        with lock:
            # Track the exact driver, not a global flag: a new run may start
            # while the previous browser is still closing.
            if getattr(self, "_driver_quit_target", None) is driver:
                return
            self._driver_quit_target = driver
        try:
            driver.quit()
        except Exception:
            pass
        finally:
            if getattr(self, "active_driver", None) is driver:
                self.active_driver = None

    def _force_stop_active_work(self):
        """Break the action that is running instead of waiting for it."""
        process = getattr(self, "active_process", None)
        if process is not None:
            try:
                if process.poll() is None:
                    stop_process(process, force=True)
            except Exception:
                pass

        driver = getattr(self, "active_driver", None)
        if driver is not None:
            # Detach it first so a new run cannot pick up a driver that is
            # already being closed.
            self.active_driver = None
            start_daemon_thread(self._quit_driver_once, driver)

    def process_ui_queue(self):
        # Drain everything first and rebuild each tree at most once per tick, so a fast
        # workflow does not trigger one full list rebuild per executed action.
        rebuild_list = False
        rebuild_vars = False
        rebuild_journal = False
        highlight_action = None
        while True:
            try:
                event = self.ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                if isinstance(event, (Highlight, ActionStarted)):
                    # The worker runs a deep copy; use its stable id to find
                    # the live editor object that owns the row.
                    action = getattr(
                        self, "_live_action", lambda value: value)(
                            event.action)
                    self.current_running_action = action
                    name = (action or {}).get("name")
                    if getattr(self, "is_running", False) and name:
                        self.status_label.set_text(f"Running: {name}")
                    highlight_action = action
                    rebuild_journal = True
                elif isinstance(event, StatusUpdate):
                    first_line = event.text.splitlines()[0] if event.text else ""
                    self.status_label.set_text(first_line)
                elif isinstance(event, VariablesUpdated):
                    # The worker made a private copy, safe to read here.
                    if event.snapshot is not None:
                        self.runtime_snapshot = event.snapshot
                    rebuild_vars = True
                elif isinstance(event, UserPrompt):
                    run_parent = getattr(self, "run_ui_parent", None)
                    parent = run_parent() if callable(run_parent) else self
                    dialog = UserPromptDialog(
                        parent=parent,
                        prompt_title=event.title,
                        prompt_message=event.message,
                        on_submitted=event.callback
                    )
                    dialog.present()
                elif isinstance(event, RunPaused):
                    self._apply_debug_pause(event)
                elif isinstance(event, RunStarted):
                    self.debug_paused_path = None
                    self._status_error_text = ""
                    self._hide_debug_controls()
                    set_status_bar_outcome(
                        getattr(self, "status_bar_box", None), RUNNING)
                    self._append_journal_status("running")
                    withdraw_editor_run(self)
                    refresh_journal = getattr(
                        self, "refresh_journal_view", None)
                    if callable(refresh_journal):
                        refresh_journal()
                    self.status_label.set_text("Running automation...")
                elif isinstance(event, RunFailed):
                    # Retrying or skipping cannot recover an exhausted run
                    # budget; Stop is the only useful exit.
                    timed_out = getattr(event.error, "code", "") == "run_timeout"
                    set_status_bar_outcome(
                        getattr(self, "status_bar_box", None),
                        outcome_for_failed_event(error=event.error))
                    self._enter_failed_state(
                        event.failed_index, event.failed_action,
                        event.snapshot, event.error, event.message,
                        timed_out=timed_out)
                    self._append_journal_status("failed")
                    if event.failed_action is not None:
                        rebuild_list = True
                    if getattr(self, "_stop_then", None) is not None:
                        # A quit asked to stop while this failure was on its
                        # way: end the run now instead of waiting for a
                        # decision nobody will make, and do not retry or skip.
                        self._stop_failed_run()
                    else:
                        self._apply_failure_behavior(
                            event, timed_out=timed_out)
                    if self.run_failed_pending:
                        announce_editor_run(
                            self, ATTENTION,
                            f"{safe_line(event.message)} Retry or skip it.")
                    self._notify_test_run_finished(event)
                elif isinstance(event, RunFinished):
                    outcome = outcome_for_finished(
                        stopped=event.stopped, error=event.error,
                        status=event.status)
                    set_status_bar_outcome(
                        getattr(self, "status_bar_box", None), outcome)
                    self.run_failed_pending = False
                    self._set_recovery_buttons(False)
                    self.failed_run_index = None
                    self.failed_run_snapshot = None
                    self.failed_run_error = None
                    if event.stopped:
                        self._exit_run_mode(event.message)
                        self._append_journal_status("stopped")
                        announce_editor_run(self, NOTICE_STOPPED, "Stopped.")
                    else:
                        self._finish_run_success(event.message)
                        self._append_journal_status(
                            "failed" if outcome == FAILED else "success")
                        if outcome == FAILED:
                            announce_editor_run(
                                self, NOTICE_FAILED,
                                safe_line(event.message) or "It failed.")
                        else:
                            announce_editor_run(
                                self, NOTICE_SUCCESS, finished_detail(event))
                    self._notify_test_run_finished(event)
                    # Keep a pending variable rebuild.  A fast final action can
                    # put VariablesUpdated and RunFinished in the same batch;
                    # clearing rebuild_vars here would hide the last change.
                    rebuild_list = False
                    highlight_action = None
            except Exception:
                # An exception escaping this callback would silently cancel the GLib timer.
                traceback.print_exc()
        if highlight_action is not None and not rebuild_list:
            # A normal ActionStarted/Highlight only moves one CSS class and
            # title.  Rebuild only when the row is hidden or has not been
            # built yet, for example inside a collapsed block.
            highlight = getattr(self, "_highlight_action_row", None)
            rebuild_list = (
                highlight is None or not highlight(highlight_action))
        if rebuild_list:
            self.rebuild_list_box()
            if self.is_running:
                # Let the fresh rows get allocated before animating to them.
                GLib.timeout_add(60, self.scroll_to_running_action)
        elif highlight_action is not None and self.is_running:
            GLib.timeout_add(60, self.scroll_to_running_action)
        if rebuild_vars:
            self.rebuild_var_list()
            if self.is_running:
                flash(self.var_list_box, "ws-soft-flash")
        if rebuild_journal:
            self.refresh_journal_view()
        return True

    def check_pause_and_stop(self):
        if self.stop_requested:
            return True
        with self.pause_cond:
            while self.is_paused and not self.stop_requested:
                self.pause_cond.wait()
        return self.stop_requested

    def on_debug_pause(self, path, action, depth, reason="breakpoint"):
        """Called on the worker thread before a breakpoint or step pause."""
        if not self._debug_options_enabled():
            return
        with self.pause_cond:
            self.is_paused = True
        report = getattr(self, "run_report", None)
        if report is not None:
            report.record_pause(True)
        self.ui_queue.put(RunPaused(
            paused=True, reason=reason, path=path, action=action,
            depth=depth))

    def _apply_debug_pause(self, event):
        box = getattr(self, "debug_box", None)
        if not self._debug_options_enabled():
            if box is not None:
                box.set_visible(False)
            self.debug_paused_path = None
            return
        if not event.paused:
            if box is not None:
                box.set_visible(False)
            self.debug_paused_path = None
            return
        self.debug_paused_path = event.path
        if event.reason in ("breakpoint", "step") and box is not None:
            box.set_visible(True)
            step_out = getattr(self, "step_out_btn", None)
            if step_out is not None:
                step_out.set_sensitive(event.depth > 0)
            name = (event.action or {}).get("name", "action")
            self.status_label.set_text(f"Paused before {name}")
            self.pause_btn.set_icon_name(Icon.RUN)
        elif box is not None:
            box.set_visible(False)

    def _debug_step(self, mode):
        if getattr(self, "debug_paused_path", None) is None:
            return
        controller = getattr(self, "debug_controller", None)
        if controller is not None:
            if mode == "over":
                controller.step_over()
            elif mode == "into":
                controller.step_into()
            elif mode == "out":
                controller.step_out()
            else:
                controller.continue_run()
        self._resume_from_debug()

    def _resume_from_debug(self):
        self.debug_paused_path = None
        with self.pause_cond:
            self.is_paused = False
            self.pause_cond.notify_all()
        box = getattr(self, "debug_box", None)
        if box is not None:
            box.set_visible(False)
        self.pause_btn.set_icon_name(Icon.PAUSE)
        self.ui_queue.put(RunPaused(paused=False))

    def _hide_debug_controls(self):
        self.debug_paused_path = None
        box = getattr(self, "debug_box", None)
        if box is not None:
            box.set_visible(False)

    def _set_recovery_buttons(self, visible):
        box = getattr(self, "recovery_box", None)
        if box is not None:
            box.set_visible(bool(visible))

    def _enter_failed_state(self, index, action, snapshot, error, message,
                            timed_out=False):
        """Keep run mode alive with the failed action ready for Retry/Skip."""
        self.is_running = True
        self.run_complete = False
        self.run_failed_pending = True
        self.failed_run_index = index
        self.failed_run_snapshot = snapshot
        self.failed_run_error = error
        self.active_process = None
        self.pause_btn.set_visible(False)
        self.pause_btn.set_sensitive(False)
        self.pause_btn.set_icon_name(Icon.PAUSE)
        self.play_again_btn.set_visible(False)
        with self.pause_cond:
            self.is_paused = False
            self.pause_cond.notify_all()
        self.play_btn.set_label("Stop Automation")
        self.play_btn.set_icon_name(Icon.STOP)
        self.play_btn.set_tooltip_text(
            "Stop the run and return to edit mode")
        self.play_btn.remove_css_class("suggested-action")
        self.play_btn.add_css_class("destructive-action")
        self._set_recovery_buttons(not timed_out)
        self._hide_debug_controls()
        if action is not None:
            self.current_running_action = getattr(
                self, "_live_action", lambda value: value)(action)
        # A failure can quote a resolved secret.  The shared status error
        # helper redacts and leaves the full message on the bar, where it
        # remains visible while the failed action waits for Retry or Skip.
        # Do not also raise a toast: the status bar is the single failure
        # surface for an automation run.
        message = redact_text(str(message or ""))
        report_status_error(
            self, message, heading="Execution Failed", run_failure=True)
        self.refresh_journal_view()
        notify = getattr(self, "_notify_run_ui_observer", None)
        if callable(notify):
            notify()

    def worker_thread_func(self, initial_vars_snapshot, start_index=0,
                           apply_defaults=True, skip_index=None,
                           skip_error=None, reuse_driver=False, journal=None,
                           report=None, continuation=None,
                           actions_override=None):
        # A scoped test run executes an explicit list (one action, a block or
        # its children) without replacing the document the editor shows.
        actions = (actions_override if actions_override is not None
                   else getattr(self, "_run_actions_snapshot", None)
                   or self.actions)
        if continuation is not None:
            # A nested retry continues with the live variable mapping the
            # failed run captured, after its continuation restores the
            # snapshot taken just before the failed action.
            root = continuation_root(continuation)
            self.runtime_variables = (
                root if root is not None
                else copy.deepcopy(initial_vars_snapshot or {}))
        else:
            # Deep copy: list/dict actions mutate in place and must never
            # touch the saved variables.
            self.runtime_variables = copy.deepcopy(initial_vars_snapshot)
            if apply_defaults:
                self.runtime_variables = apply_input_defaults(
                    self.runtime_variables,
                    getattr(self, "project_inputs", []),
                )
        if not reuse_driver:
            self.active_driver = None
        else:
            self.active_driver = getattr(self, "active_driver", None)
        self.ui_queue.put(VariablesUpdated(snapshot_vars(self.runtime_variables)))
        self._last_notified_vars = snapshot_vars(self.runtime_variables)
        self.ui_queue.put(RunStarted(
            run_id=getattr(self, "run_id", ""),
            action_count=len(actions),
            started_at=time.time()))

        driver = None
        finish_msg = "Web automation workflow executed successfully!"
        failure = None
        try:
            if continuation is not None:
                # The failed run already resolved its secret references, and
                # the continuation restores the pre-action snapshot itself.
                driver = self.active_driver if reuse_driver else None
                driver, _ = resume_actions(continuation, driver)
                self.active_driver = driver
            else:
                # Resolve SecretRef values only for the run.  The saved
                # project and the UI variable list keep the reference, never
                # the value.
                self.runtime_variables = resolve_secret_refs(
                    self.runtime_variables)
                if skip_index is not None:
                    driver, start_index = execute_skipped_action(
                        self, actions, skip_index, self.runtime_variables,
                        self.active_driver, skip_error,
                        run_id=getattr(self, "run_id", ""))
                    self.active_driver = driver
                    if journal is not None:
                        journal.record_variables(
                            snapshot_vars(self.runtime_variables))
                driver, _ = execute_actions(
                    self, actions, self.runtime_variables, driver,
                    start_index=start_index, track_recovery=True,
                    run_id=getattr(self, "run_id", ""),
                    run_deadline=getattr(self, "run_deadline", None),
                    journal=journal, run_report=report,
                    debug=getattr(self, "debug_controller", None))
            if self.stop_requested:
                finish_msg = "Automation stopped by user."
            else:
                skipped = getattr(self, "skipped_count", 0)
                if skipped:
                    noun = "action" if skipped == 1 else "actions"
                    finish_msg += f" ({skipped} {noun} skipped)"
        except Exception as e:
            if self.stop_requested:
                finish_msg = "Automation stopped by user."
            else:
                finish_msg = f"Execution failed: {e}"
                failure = e
        finally:
            self.active_process = None
            # A browser started inside a failed block is only reachable through active_driver.
            driver = driver or self.active_driver
            if self.stop_requested:
                self._quit_driver_once(driver)
                self.runtime_variables = copy.deepcopy(self.variables)
                self.ui_queue.put(VariablesUpdated(snapshot_vars(self.runtime_variables)))
                finish_msg = "Automation stopped. Runtime state reset."
                if journal is not None:
                    journal.finish("stopped")
                self._finish_run_report("stopped", finish_msg)

        if failure is not None:
            failed_index = getattr(failure, "top_index", None)
            if failed_index is None:
                failed_index = skip_index if skip_index is not None else 0
            snapshot = getattr(failure, "pre_snapshot", None)
            if snapshot is None:
                snapshot = copy.deepcopy(initial_vars_snapshot)
            failed_action = None
            if 0 <= failed_index < len(actions):
                failed_action = actions[failed_index]
            if journal is not None:
                failed_path = (getattr(failure, "failed_path", "")
                               or str(failed_index))
                journal.record_failure(
                    failed_index,
                    getattr(failure, "failed_action", None) or failed_action,
                    failure, snapshot,
                    snapshot_vars(self.runtime_variables),
                    attempt=getattr(failure, "attempt", 1),
                    path=failed_path,
                    depth=failed_path.count("."))
            self._capture_failure_artifacts(driver)
            self._finish_run_report("failed", finish_msg, error=failure)
            self.ui_queue.put(RunFailed(
                message=finish_msg,
                failed_index=failed_index,
                failed_action=failed_action,
                snapshot=snapshot,
                error=failure,
            ))
            return

        if journal is not None and not self.stop_requested:
            journal.finish("success")
        if not self.stop_requested:
            self._finish_run_report("success", finish_msg)
            # Guarantee the UI sees the post-run state even if the final
            # action mutated variables without notifying or its update was
            # coalesced with RunFinished in the same UI tick.
            final_snapshot = snapshot_vars(self.runtime_variables)
            if final_snapshot != getattr(self, "_last_notified_vars", None):
                self._last_notified_vars = final_snapshot
                self.ui_queue.put(VariablesUpdated(final_snapshot))
        report_status, report_duration, report_path = self._run_report_fields()
        self.ui_queue.put(RunFinished(
            finish_msg, stopped=bool(self.stop_requested),
            run_id=getattr(self, "run_id", ""),
            status=report_status,
            duration=report_duration,
            report_path=report_path,
            error=failure))

    def on_retry_failed_clicked(self, button):
        if not self.run_failed_pending:
            return
        if self.failed_run_index is None or self.failed_run_snapshot is None:
            self.toast_overlay.add_toast(Adw.Toast.new(
                "Cannot retry: the failed action was not recorded."))
            return
        continuation = getattr(
            self.failed_run_error, "retry_continuation", None)
        self._start_recovery(
            self.failed_run_index, self.failed_run_snapshot,
            skip_index=None, skip_error=None, continuation=continuation)

    def on_skip_failed_clicked(self, button):
        if not self.run_failed_pending:
            return
        if self.failed_run_index is None or self.failed_run_snapshot is None:
            self.toast_overlay.add_toast(Adw.Toast.new(
                "Cannot skip: the failed action was not recorded."))
            return
        self._start_recovery(
            self.failed_run_index, self.failed_run_snapshot,
            skip_index=self.failed_run_index,
            skip_error=self.failed_run_error)

    def _apply_failure_behavior(self, event, timed_out=False):
        """Do what the project chose for a failed action.

        The run bar has already entered its failed state when this runs, so
        each branch is exactly the choice the user would have made by hand.
        AI test runs are left to report the failure instead of recovering it.
        """
        if getattr(self, "_test_run_on_finish", None) is not None:
            return False
        behavior = failure_behavior(getattr(self, "webdriver_config", None))
        if behavior == FAILURE_ASK:
            return False
        index = getattr(event, "failed_index", None)
        snapshot = getattr(event, "snapshot", None)
        if not timed_out:
            timed_out = (getattr(getattr(event, "error", None), "code", "")
                         == "run_timeout")
        # A run that exhausted its time budget cannot usefully retry or skip.
        if behavior == FAILURE_END or timed_out:
            self._stop_failed_run()
            return True
        if index is None or snapshot is None:
            self._stop_failed_run()
            return True
        if behavior == FAILURE_SKIP:
            self.on_skip_failed_clicked(None)
            return True
        if behavior == FAILURE_RETRY:
            if getattr(self, "_auto_retry_used", False):
                # A second automatic retry would risk looping forever on a
                # permanent failure; leave the user in charge.
                return False
            self._auto_retry_used = True
            self.on_retry_failed_clicked(None)
            return True
        return False

    def _start_recovery(self, index, snapshot, skip_index, skip_error,
                        continuation=None):
        self.run_failed_pending = False
        self.run_complete = False
        self._test_run_on_finish = getattr(self, "_test_run_callback", None)
        self._set_recovery_buttons(False)
        self._hide_debug_controls()
        self.failed_run_index = None
        self.failed_run_snapshot = None
        self.failed_run_error = None
        self.runtime_variables = copy.deepcopy(snapshot)
        self.runtime_snapshot = copy.deepcopy(snapshot)
        self.ui_queue.put(VariablesUpdated(snapshot_vars(self.runtime_variables)))
        self.status_label.set_text("Resuming automation...")
        set_status_bar_outcome(
            getattr(self, "status_bar_box", None), RUNNING)
        self.stop_requested = False
        self.is_paused = False
        self.pause_btn.set_visible(True)
        self.pause_btn.set_sensitive(True)
        self.pause_btn.set_icon_name(Icon.PAUSE)
        self.play_again_btn.set_visible(False)
        self.play_btn.set_label("Stop Automation")
        self.play_btn.set_icon_name(Icon.STOP)
        self.play_btn.set_tooltip_text("Stop the running automation")
        self.play_btn.remove_css_class("suggested-action")
        self.play_btn.add_css_class("destructive-action")
        self.current_running_action = None
        self.rebuild_list_box()
        journal = getattr(self, "run_journal", None)
        report = getattr(self, "run_report", None)
        if skip_index is None:
            if journal is not None:
                journal.prepare_retry(index, snapshot, self.runtime_variables)
        else:
            actions = self._test_run_action_list()
            action = (actions[index]
                      if 0 <= index < len(actions) else {})
            if journal is not None:
                journal.prepare_skip(
                    index, action, snapshot, self.runtime_variables,
                    next_index=next_index_after_skip(actions, index))
                self.skipped_count = journal.skipped_count
            else:
                self.skipped_count = getattr(self, "skipped_count", 0) + 1
            if report is not None:
                report.action_skipped(index, action, error=skip_error)
        self.refresh_journal_view()
        notify = getattr(self, "_notify_run_ui_observer", None)
        if callable(notify):
            notify()
        start_index = index if skip_index is None else index + 1
        start_daemon_thread(
            self.worker_thread_func, copy.deepcopy(snapshot),
            start_index=start_index, apply_defaults=False,
            skip_index=skip_index, skip_error=skip_error,
            reuse_driver=True, journal=journal, report=report,
            continuation=continuation,
            actions_override=getattr(self, "_test_run_actions", None))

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

    def _exit_run_mode(self, message):
        """Leave run mode, close the run browser and restore saved variables."""
        self.is_running = False
        # Outside run mode the bar is neutral again.  A finished, failed, or
        # stopped run must not keep tinting the editor while the user edits.
        clear_status_bar_outcome(getattr(self, "status_bar_box", None))
        self.run_complete = False
        self.run_failed_pending = False
        self._set_recovery_buttons(False)
        self._hide_debug_controls()
        self.failed_run_index = None
        self.failed_run_snapshot = None
        self.failed_run_error = None
        self.current_running_action = None
        self.active_process = None
        self._force_stop_active_work()
        reset_incognito = getattr(self, "_reset_incognito_profile", None)
        if callable(reset_incognito):
            reset_incognito()
        journal = getattr(self, "run_journal", None)
        if journal is not None:
            # The worker may have already written the terminal status.
            if journal.status not in ("success", "stopped"):
                journal.finish("stopped")
        self.runtime_variables = copy.deepcopy(self.variables)
        self.runtime_snapshot = None
        self.run_deadline = None
        self.stop_requested = False
        self.is_paused = False
        with self.pause_cond:
            self.pause_cond.notify_all()
        self.pause_btn.set_visible(False)
        self.pause_btn.set_sensitive(False)
        self.pause_btn.set_icon_name(Icon.PAUSE)
        self.play_again_btn.set_visible(False)
        self.play_btn.set_label("Run Automation")
        self.play_btn.set_icon_name(Icon.RUN)
        self.play_btn.set_tooltip_text("Run the automation workflow")
        self.play_btn.remove_css_class("destructive-action")
        self.play_btn.add_css_class("suggested-action")
        self._sync_status_bar_mode()
        self.set_app_interactive(True)
        first_line = message.splitlines()[0] if message else ""
        self.status_label.set_text(first_line)
        self.refresh_journal_view()
        notify = getattr(self, "_notify_run_ui_observer", None)
        if callable(notify):
            notify()
        self._continue_after_stop()

    def _stop_failed_run(self):
        self.run_failed_pending = False
        self.run_complete = False
        self._set_recovery_buttons(False)
        self._hide_debug_controls()
        self.failed_run_index = None
        self.failed_run_snapshot = None
        self.failed_run_error = None
        self.stop_requested = True
        self._force_stop_active_work()
        self._finish_run_report(
            "stopped", "Automation stopped. Runtime state reset.")
        report_status, report_duration, report_path = self._run_report_fields()
        self.ui_queue.put(RunFinished(
            "Automation stopped. Runtime state reset.", stopped=True,
            run_id=getattr(self, "run_id", ""),
            status=report_status,
            duration=report_duration,
            report_path=report_path))

    def on_play_again_clicked(self, button):
        if not self.run_complete:
            return
        self._start_run()

    def _compute_run_deadline(self):
        """One deadline for the whole run, including manual Retry/Skip."""
        config = execution_config(self)
        try:
            timeout = int(config.get("run_timeout", 0) or 0)
        except (TypeError, ValueError):
            timeout = 0
        return time.monotonic() + timeout if timeout > 0 else None

    def start_test_run(self, actions, label="", on_finish=None):
        """Run an explicit action list through the visible run mode.

        The assistant uses this to test one action, a block or the whole
        document without replacing the action list the editor shows.  The
        callback receives a ``RunFinished`` or ``RunFailed`` event on the GTK
        main thread.  Returns ``False`` when a run is already in progress.
        """
        if getattr(self, "is_running", False):
            return False
        if not actions:
            return False
        # Drop any stale completion state from a previous run so a late
        # event from it cannot be mistaken for this test run.
        self._test_run_on_finish = None
        self._begin_new_run(
            test_scope=actions, test_label=label, on_finish=on_finish)
        return True

    def stop_test_run(self):
        """Stop or dismiss the run a test started, from any run state."""
        # Once a result has been delivered the run bar is no longer the AI's:
        # a cancel must never stop a run the user started afterwards.
        if getattr(self, "_test_run_on_finish", None) is None:
            return False
        if not (getattr(self, "is_running", False)
                or getattr(self, "run_complete", False)
                or getattr(self, "run_failed_pending", False)):
            return False
        self.on_play_stop_clicked(None)
        return True

    def _notify_test_run_finished(self, event):
        """Hand a terminal run event to the test run that asked for it."""
        callback = getattr(self, "_test_run_on_finish", None)
        self._test_run_on_finish = None
        if not callable(callback):
            return
        try:
            callback(event)
        except Exception:
            traceback.print_exc()
        # A test run is a probe, not the user's session: return to editing so
        # the assistant can act on the result and test again.
        if not getattr(event, "stopped", False):
            self._exit_run_mode("Test run finished. Back to editing.")

    def _test_run_action_list(self):
        """The scoped action list of a test run, or the document's own."""
        actions = getattr(self, "_test_run_actions", None)
        return actions if actions is not None else self.actions

    def _editor_run_problems(self):
        """Required settings missing from a full editor run.

        Creation and graph wiring deliberately allow unfinished actions.  The
        editor run is the boundary where a workflow must actually be runnable.
        """
        problems = []
        variables = getattr(self, "variables", None) or {}
        subflows = getattr(self, "subflows", None)
        for action in iter_actions(self.actions):
            action_id = str(action.get("id") or "")
            for problem in validate_action(
                    action, variables=variables, subflows=subflows):
                problems.append(
                    f"{action_id}: {problem}" if action_id else problem)
        return problems

    def _start_run(self):
        if not self.actions:
            self.toast_overlay.add_toast(
                Adw.Toast.new("No actions to run! Please add actions first."))
            return
        problems = self._editor_run_problems()
        if problems:
            detail = " ".join(problems[:5])
            if len(problems) > 5:
                detail += f" …and {len(problems) - 5} more."
            report_status_error(
                self, detail, heading="Action Settings Needed")
            return
        if self.has_unsaved_changes and not self.save_app_state():
            return
        journal = self._resumable_journal()
        if journal is not None:
            self._present_resume_dialog(journal)
            return
        self._begin_new_run()

    def _begin_new_run(self, discard_existing=True, test_scope=None,
                       test_label="", on_finish=None):
        if test_scope is not None:
            # A probe is not the user's real run: never replace the project's
            # resumable journal or its run report with test data.
            discard_existing = False
        if discard_existing:
            discard_journal(getattr(self, "state_file_path", None))
        self._test_run_actions = (
            list(test_scope) if test_scope is not None else None)
        self._test_run_label = str(test_label or "")
        self._test_run_callback = on_finish
        self._test_run_on_finish = on_finish
        self._auto_retry_used = False
        if self.is_running:
            # A finished run may have left its browser open.
            self._force_stop_active_work()
        reset_incognito = getattr(self, "_reset_incognito_profile", None)
        if callable(reset_incognito):
            reset_incognito()
        self.is_running = True
        # The worker owns an immutable snapshot; edits and graph builds never
        # share the tree the interpreter walks.
        self._run_actions_snapshot = copy.deepcopy(self._test_run_action_list())
        self.run_complete = False
        self.run_failed_pending = False
        self._set_recovery_buttons(False)
        self.failed_run_index = None
        self.failed_run_snapshot = None
        self.failed_run_error = None
        self.skipped_count = 0
        previous_run_id = getattr(self, "run_id", "")
        if previous_run_id:
            from webstudio.actions.runtime.vfs import cleanup_run
            cleanup_run(previous_run_id)
            # The previous run's notice no longer describes anything.
            withdraw_editor_run(self, previous_run_id)
        self.run_id = uuid.uuid4().hex
        if self._debug_options_enabled():
            self.debug_controller = DebugController(
                getattr(self, "breakpoints", set()))
        else:
            self.debug_controller = None
        self._hide_debug_controls()
        self.run_deadline = self._compute_run_deadline()
        initial_variables = apply_input_defaults(
            copy.deepcopy(self.variables),
            getattr(self, "project_inputs", []))
        self.runtime_variables = copy.deepcopy(initial_variables)
        self.runtime_snapshot = copy.deepcopy(self.runtime_variables)
        # A new run replaces any idle error that was still on the bar.
        self._status_error_text = ""
        self.status_label.set_text("Starting automation...")
        set_status_bar_outcome(
            getattr(self, "status_bar_box", None), RUNNING)
        self._sync_status_bar_mode()
        self.is_paused = False
        self.stop_requested = False
        self.active_process = None
        self.current_running_action = None
        self.clear_journal_view(clear_snapshot=True)
        self.play_btn.set_label("Stop Automation")
        self.play_btn.set_icon_name(Icon.STOP)
        self.play_btn.set_tooltip_text("Stop the running automation")
        self.play_btn.remove_css_class("suggested-action")
        self.play_btn.add_css_class("destructive-action")
        self.pause_btn.set_visible(True)
        self.pause_btn.set_sensitive(True)
        self.pause_btn.set_icon_name(Icon.PAUSE)
        self.play_again_btn.set_visible(False)
        self.set_app_interactive(False)
        if test_scope is not None:
            self.run_journal = None
            self.run_report = None
        else:
            self.run_journal = self._new_journal()
            if self.run_journal is not None:
                if not self.run_journal.start(
                        snapshot_vars(self.runtime_variables)):
                    self.run_journal = None
            self.run_report = self._new_run_report()
            if self.run_report is not None:
                self.run_report.start(snapshot_vars(self.runtime_variables))
        self.refresh_journal_view()
        notify = getattr(self, "_notify_run_ui_observer", None)
        if callable(notify):
            notify()
        start_daemon_thread(
            self.worker_thread_func, initial_variables,
            apply_defaults=False, journal=getattr(
                self, "run_journal", None),
            report=getattr(self, "run_report", None),
            actions_override=getattr(self, "_test_run_actions", None))

    def on_play_stop_clicked(self, button):
        if self.run_complete:
            clear_status_bar_outcome(
                getattr(self, "status_bar_box", None))
            self._exit_run_mode("Run finished. Back to editing.")
            return
        if self.run_failed_pending:
            self._stop_failed_run()
            return
        if not self.is_running:
            self._start_run()
            return
        self.stop_requested = True
        self._hide_debug_controls()
        with self.pause_cond:
            self.is_paused = False
            self.pause_cond.notify_all()
        self._force_stop_active_work()

    def on_pause_clicked(self, button):
        if not self.is_paused:
            with self.pause_cond:
                self.is_paused = True
            self.pause_btn.set_icon_name(Icon.RUN)
            report = getattr(self, "run_report", None)
            if report is not None:
                report.record_pause(True)
            self.ui_queue.put(RunPaused(paused=True))
            return

        controller = getattr(self, "debug_controller", None)
        if controller is not None and getattr(
                self, "debug_paused_path", None) is not None:
            controller.continue_run()
        self.debug_paused_path = None
        with self.pause_cond:
            self.is_paused = False
            self.pause_cond.notify_all()
        self.pause_btn.set_icon_name(Icon.PAUSE)
        self.ui_queue.put(RunPaused(paused=False))
