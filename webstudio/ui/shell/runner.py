# -*- coding: utf-8 -*-
import copy
import threading
import queue
import time
import traceback
import uuid
from webstudio.actions.runtime.execution.journal import discard_journal
from webstudio.actions.runtime.interpreter import (
    execute_actions, execute_skipped_action, next_index_after_skip,
)
from webstudio.actions.runtime.logging import snapshot_vars
from webstudio.actions.runtime.process import stop_process
from webstudio.actions.ui.user_prompt import UserPromptDialog
from webstudio.project.subflows import apply_input_defaults
from webstudio.ui.animation import flash
from gi.repository import Adw, GLib

from webstudio.app.events import (
    Highlight, JournalMessage, RunFailed, RunFinished, StatusUpdate,
    UserPrompt, VariablesUpdated,
)
from webstudio.app.workers import start_daemon_thread

class WindowRunnerMixin:
    def _sync_status_bar_mode(self):
        """Show action text while idle and log text while the run is active."""
        running = bool(getattr(self, "is_running", False))
        log_label = getattr(self, "status_label", None)
        action_label = getattr(self, "command_status_label", None)
        if log_label is not None:
            log_label.set_visible(running)
        if action_label is not None:
            action_label.set_visible(not running)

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
        while True:
            try:
                event = self.ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                if isinstance(event, Highlight):
                    self.current_running_action = event.action
                    rebuild_list = True
                    rebuild_journal = True
                elif isinstance(event, StatusUpdate):
                    first_line = event.text.splitlines()[0] if event.text else ""
                    self.status_label.set_text(first_line)
                elif isinstance(event, JournalMessage):
                    self.add_journal_message(event.text)
                    first_line = event.text.splitlines()[0] if event.text else ""
                    self.status_label.set_text(first_line)
                elif isinstance(event, VariablesUpdated):
                    # The worker made a private copy, safe to read here.
                    if event.snapshot is not None:
                        self.runtime_snapshot = event.snapshot
                    rebuild_vars = True
                elif isinstance(event, UserPrompt):
                    dialog = UserPromptDialog(
                        parent=self,
                        prompt_title=event.title,
                        prompt_message=event.message,
                        on_submitted=event.callback
                    )
                    dialog.present()
                elif isinstance(event, RunFailed):
                    # Retrying or skipping cannot recover an exhausted run
                    # budget; Stop is the only useful exit.
                    timed_out = getattr(event.error, "code", "") == "run_timeout"
                    self._enter_failed_state(
                        event.failed_index, event.failed_action,
                        event.snapshot, event.error, event.message,
                        timed_out=timed_out)
                    if event.failed_action is not None:
                        rebuild_list = True
                elif isinstance(event, RunFinished):
                    self.run_failed_pending = False
                    self._set_recovery_buttons(False)
                    self.failed_run_index = None
                    self.failed_run_action = None
                    self.failed_run_snapshot = None
                    self.failed_run_error = None
                    if event.stopped:
                        self._exit_run_mode(event.message)
                    else:
                        self._finish_run_success(event.message)
                    rebuild_list = rebuild_vars = False
            except Exception:
                # An exception escaping this callback would silently cancel the GLib timer.
                traceback.print_exc()
        if rebuild_list:
            self.rebuild_list_box()
            if self.is_running:
                # Let the fresh rows get allocated before animating to them.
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
        self.failed_run_action = action
        self.failed_run_snapshot = snapshot
        self.failed_run_error = error
        self.active_process = None
        self.pause_btn.set_visible(True)
        self.pause_btn.set_sensitive(False)
        self.pause_btn.set_icon_name("media-playback-pause-symbolic")
        self.play_again_btn.set_visible(False)
        with self.pause_cond:
            self.is_paused = False
            self.pause_cond.notify_all()
        self.play_btn.set_label("Stop Automation")
        self.play_btn.set_icon_name("media-playback-stop-symbolic")
        self.play_btn.set_tooltip_text(
            "Stop the run and return to edit mode")
        self.play_btn.remove_css_class("suggested-action")
        self.play_btn.add_css_class("destructive-action")
        self._set_recovery_buttons(not timed_out)
        if action is not None:
            self.current_running_action = action
        first_line = message.splitlines()[0] if message else ""
        self.status_label.set_text(first_line)
        self._sync_status_bar_mode()
        self.refresh_journal_view()
        self.toast_overlay.add_toast(Adw.Toast.new(message))

    def worker_thread_func(self, initial_vars_snapshot, start_index=0,
                           apply_defaults=True, skip_index=None,
                           skip_error=None, reuse_driver=False, journal=None):
        # Deep copy: list/dict actions mutate in place and must never touch the saved variables.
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
        self.log_message("--- Executing Automation Sequence ---")

        driver = None
        finish_msg = "Web automation workflow executed successfully!"
        failure = None
        try:
            if skip_index is not None:
                driver, start_index = execute_skipped_action(
                    self, self.actions, skip_index, self.runtime_variables,
                    self.active_driver, skip_error,
                    run_id=getattr(self, "run_id", ""))
                self.active_driver = driver
                if journal is not None:
                    journal.record_variables(
                        snapshot_vars(self.runtime_variables))
            driver, _ = execute_actions(
                self, self.actions, self.runtime_variables, driver,
                start_index=start_index, track_recovery=True,
                run_id=getattr(self, "run_id", ""),
                run_deadline=getattr(self, "run_deadline", None),
                journal=journal)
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
                self.log_message(f"Execution Error: {e}")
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

        if failure is not None:
            failed_index = getattr(failure, "top_index", None)
            if failed_index is None:
                failed_index = skip_index if skip_index is not None else 0
            snapshot = getattr(failure, "pre_snapshot", None)
            if snapshot is None:
                snapshot = copy.deepcopy(initial_vars_snapshot)
            failed_action = None
            if 0 <= failed_index < len(self.actions):
                failed_action = self.actions[failed_index]
            if journal is not None:
                journal.record_failure(
                    failed_index, failed_action, failure, snapshot,
                    snapshot_vars(self.runtime_variables),
                    attempt=getattr(failure, "attempt", 1))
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
        self.log_message("--- Execution Complete ---")
        self.ui_queue.put(RunFinished(
            finish_msg, stopped=bool(self.stop_requested)))

    def on_retry_failed_clicked(self, button):
        if not self.run_failed_pending:
            return
        if self.failed_run_index is None or self.failed_run_snapshot is None:
            self.toast_overlay.add_toast(Adw.Toast.new(
                "Cannot retry: the failed action was not recorded."))
            return
        self._start_recovery(
            self.failed_run_index, self.failed_run_snapshot,
            skip_index=None, skip_error=None,
            message="--- Retrying from the failed action ---")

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
            skip_error=self.failed_run_error,
            message="--- Skipping the failed action and continuing ---")

    def _start_recovery(self, index, snapshot, skip_index, skip_error, message):
        self.run_failed_pending = False
        self.run_complete = False
        self._set_recovery_buttons(False)
        self.failed_run_index = None
        self.failed_run_action = None
        self.failed_run_snapshot = None
        self.failed_run_error = None
        self.runtime_variables = copy.deepcopy(snapshot)
        self.runtime_snapshot = copy.deepcopy(snapshot)
        self.ui_queue.put(VariablesUpdated(snapshot_vars(self.runtime_variables)))
        self.log_message(message)
        self.status_label.set_text("Resuming automation...")
        self.stop_requested = False
        self.is_paused = False
        self.pause_btn.set_visible(True)
        self.pause_btn.set_sensitive(True)
        self.pause_btn.set_icon_name("media-playback-pause-symbolic")
        self.play_again_btn.set_visible(False)
        self.play_btn.set_label("Stop Automation")
        self.play_btn.set_icon_name("media-playback-stop-symbolic")
        self.play_btn.set_tooltip_text("Stop the running automation")
        self.play_btn.remove_css_class("suggested-action")
        self.play_btn.add_css_class("destructive-action")
        self.current_running_action = None
        self.rebuild_list_box()
        journal = getattr(self, "run_journal", None)
        if skip_index is None:
            if journal is not None:
                journal.prepare_retry(index, snapshot, self.runtime_variables)
        else:
            if journal is not None:
                action = (self.actions[index]
                          if 0 <= index < len(self.actions) else {})
                journal.prepare_skip(
                    index, action, snapshot, self.runtime_variables,
                    next_index=next_index_after_skip(self.actions, index))
                self.skipped_count = journal.skipped_count
            else:
                self.skipped_count = getattr(self, "skipped_count", 0) + 1
        self.refresh_journal_view()
        start_index = index if skip_index is None else index + 1
        start_daemon_thread(
            self.worker_thread_func, copy.deepcopy(snapshot),
            start_index=start_index, apply_defaults=False,
            skip_index=skip_index, skip_error=skip_error,
            reuse_driver=True, journal=journal)

    def _finish_run_success(self, message):
        """Stay in run mode after a successful run until the user leaves."""
        self.is_running = True
        self.run_complete = True
        self.run_failed_pending = False
        self._set_recovery_buttons(False)
        self.failed_run_index = None
        self.failed_run_action = None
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
        self.play_btn.set_icon_name("object-select-symbolic")
        self.play_btn.set_tooltip_text(
            "The run finished. Press to return to edit mode.")
        self.play_btn.remove_css_class("destructive-action")
        self.play_btn.add_css_class("suggested-action")
        self.rebuild_list_box()
        first_line = message.splitlines()[0] if message else ""
        self.status_label.set_text(first_line)
        self.refresh_journal_view()
        self.toast_overlay.add_toast(Adw.Toast.new(message))

    def _exit_run_mode(self, message):
        """Leave run mode, close the run browser and restore saved variables."""
        self.is_running = False
        self.run_complete = False
        self.run_failed_pending = False
        self._set_recovery_buttons(False)
        self.failed_run_index = None
        self.failed_run_action = None
        self.failed_run_snapshot = None
        self.failed_run_error = None
        self.current_running_action = None
        self.active_process = None
        self._force_stop_active_work()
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
        self.pause_btn.set_visible(True)
        self.pause_btn.set_sensitive(False)
        self.pause_btn.set_icon_name("media-playback-pause-symbolic")
        self.play_again_btn.set_visible(False)
        self.play_btn.set_label("Run Automation")
        self.play_btn.set_icon_name("media-playback-start-symbolic")
        self.play_btn.set_tooltip_text("Run the automation workflow")
        self.play_btn.remove_css_class("destructive-action")
        self.play_btn.add_css_class("suggested-action")
        self._sync_status_bar_mode()
        self.set_app_interactive(True)
        first_line = message.splitlines()[0] if message else ""
        self.status_label.set_text(first_line)
        self.refresh_journal_view()
        self.toast_overlay.add_toast(Adw.Toast.new(message))

    def _stop_failed_run(self):
        self.run_failed_pending = False
        self.run_complete = False
        self._set_recovery_buttons(False)
        self.failed_run_index = None
        self.failed_run_action = None
        self.failed_run_snapshot = None
        self.failed_run_error = None
        self.log_message("--- Stop Requested --- -->")
        self.stop_requested = True
        self._force_stop_active_work()
        self.ui_queue.put(RunFinished(
            "Automation stopped. Runtime state reset.", stopped=True))

    def on_play_again_clicked(self, button):
        if not self.run_complete:
            return
        self._start_run()

    def _compute_run_deadline(self):
        """One deadline for the whole run, including manual Retry/Skip."""
        config = getattr(self, "webdriver_config", None) or {}
        try:
            timeout = int(config.get("run_timeout", 0) or 0)
        except (TypeError, ValueError):
            timeout = 0
        return time.monotonic() + timeout if timeout > 0 else None

    def _start_run(self):
        if not self.actions:
            self.toast_overlay.add_toast(
                Adw.Toast.new("No actions to run! Please add actions first."))
            return
        if self.has_unsaved_changes and not self.save_app_state():
            return
        journal = self._resumable_journal()
        if journal is not None:
            self._present_resume_dialog(journal)
            return
        self._begin_new_run()

    def _begin_new_run(self, discard_existing=True):
        if discard_existing:
            discard_journal(getattr(self, "state_file_path", None))
        if self.is_running:
            # A finished run may have left its browser open.
            self._force_stop_active_work()
        self.is_running = True
        self.run_complete = False
        self.run_failed_pending = False
        self._set_recovery_buttons(False)
        self.failed_run_index = None
        self.failed_run_action = None
        self.failed_run_snapshot = None
        self.failed_run_error = None
        self.skipped_count = 0
        self.run_id = uuid.uuid4().hex
        self.run_deadline = self._compute_run_deadline()
        initial_variables = apply_input_defaults(
            copy.deepcopy(self.variables),
            getattr(self, "project_inputs", []))
        self.runtime_variables = copy.deepcopy(initial_variables)
        self.runtime_snapshot = copy.deepcopy(self.runtime_variables)
        self.status_label.set_text("Starting automation...")
        self._sync_status_bar_mode()
        self.is_paused = False
        self.stop_requested = False
        self.active_process = None
        self.current_running_action = None
        self.clear_journal_view()
        self.play_btn.set_label("Stop Automation")
        self.play_btn.set_icon_name("media-playback-stop-symbolic")
        self.play_btn.set_tooltip_text("Stop the running automation")
        self.play_btn.remove_css_class("suggested-action")
        self.play_btn.add_css_class("destructive-action")
        self.pause_btn.set_visible(True)
        self.pause_btn.set_sensitive(True)
        self.pause_btn.set_icon_name("media-playback-pause-symbolic")
        self.play_again_btn.set_visible(False)
        self.set_app_interactive(False)
        self.run_journal = self._new_journal()
        if self.run_journal is not None:
            if not self.run_journal.start(
                    snapshot_vars(self.runtime_variables)):
                self.run_journal = None
        self.refresh_journal_view()
        start_daemon_thread(
            self.worker_thread_func, initial_variables,
            apply_defaults=False, journal=getattr(
                self, "run_journal", None))

    def on_play_stop_clicked(self, button):
        if self.run_complete:
            self._exit_run_mode("Run finished. Back to editing.")
            return
        if self.run_failed_pending:
            self._stop_failed_run()
            return
        if not self.is_running:
            self._start_run()
            return
        self.log_message("--- Stop Requested --- -->")
        self.stop_requested = True
        with self.pause_cond:
            self.is_paused = False
            self.pause_cond.notify_all()
        self._force_stop_active_work()

    def on_pause_clicked(self, button):
        with self.pause_cond:
            self.is_paused = not self.is_paused
            if self.is_paused:
                self.pause_btn.set_icon_name("media-playback-start-symbolic")
                self.log_message("--- Execution Paused ---")
            else:
                self.pause_btn.set_icon_name("media-playback-pause-symbolic")
                self.pause_cond.notify_all()
                self.log_message("--- Execution Resumed ---")
