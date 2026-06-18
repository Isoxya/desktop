# -*- coding: utf-8 -*-
import copy
import threading
import queue
import traceback
from webstudio.actions.runtime.interpreter import execute_actions
from webstudio.actions.runtime.logging import snapshot_vars
from webstudio.actions.runtime.process import stop_process
from webstudio.actions.ui.user_prompt import UserPromptDialog
from webstudio.project.subflows import apply_input_defaults
from webstudio.ui.animation import flash
from gi.repository import Adw, GLib

from webstudio.app.events import (
    Highlight, LogAppend, RunFinished, StatusUpdate, UserPrompt, VariablesUpdated,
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
            if getattr(self, "_driver_quit_started", False):
                return
            self._driver_quit_started = True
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
        while True:
            try:
                event = self.ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                if isinstance(event, Highlight):
                    self.current_running_action = event.action
                    rebuild_list = True
                elif isinstance(event, StatusUpdate):
                    first_line = event.text.splitlines()[0] if event.text else ""
                    self.status_label.set_text(first_line)
                elif isinstance(event, LogAppend):
                    end_iter = self.log_buffer.get_end_iter()
                    self.log_buffer.insert(end_iter, event.text + "\n")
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
                elif isinstance(event, RunFinished):
                    message = event.message
                    self.is_running = False
                    self._sync_status_bar_mode()
                    self.current_running_action = None
                    self.runtime_snapshot = None
                    self.active_process = None
                    self.play_btn.set_label("Run Automation")
                    self.play_btn.set_icon_name("media-playback-start-symbolic")
                    self.play_btn.set_tooltip_text(
                        "Run the automation workflow")
                    self.play_btn.remove_css_class("destructive-action")
                    self.play_btn.add_css_class("suggested-action")
                    self.pause_btn.set_sensitive(False)
                    self.set_app_interactive(True)
                    self.var_reset_btn.set_visible(True)
                    self.rebuild_var_list()
                    first_line = message.splitlines()[0] if message else ""
                    self.status_label.set_text(first_line)
                    self.toast_overlay.add_toast(Adw.Toast.new(message))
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
        return True

    def check_pause_and_stop(self):
        if self.stop_requested:
            return True
        with self.pause_cond:
            while self.is_paused and not self.stop_requested:
                self.pause_cond.wait()
        return self.stop_requested

    def worker_thread_func(self, initial_vars_snapshot):
        # Deep copy: list/dict actions mutate in place and must never touch the saved variables.
        self.runtime_variables = apply_input_defaults(
            copy.deepcopy(initial_vars_snapshot),
            getattr(self, "project_inputs", []),
        )
        self.active_driver = None
        self.ui_queue.put(VariablesUpdated(snapshot_vars(self.runtime_variables)))
        self.log_message("--- Executing Automation Sequence ---")

        driver = None
        finish_msg = "Web automation workflow executed successfully!"
        try:
            driver, _ = execute_actions(self, self.actions, self.runtime_variables, driver)
            if self.stop_requested:
                finish_msg = "Automation stopped by user."
        except Exception as e:
            if self.stop_requested:
                finish_msg = "Automation stopped by user."
            else:
                self.log_message(f"Execution Error: {e}")
                finish_msg = f"Execution failed: {e}"
        finally:
            self.active_process = None
            # A browser started inside a failed block is only reachable through active_driver.
            driver = driver or self.active_driver
            if self.stop_requested:
                self._quit_driver_once(driver)
                self.runtime_variables = copy.deepcopy(self.variables)
                self.ui_queue.put(VariablesUpdated(snapshot_vars(self.runtime_variables)))
                finish_msg = "Automation stopped. Runtime state reset."

        self.log_message("--- Execution Complete ---")
        self.ui_queue.put(RunFinished(finish_msg))

    def on_play_stop_clicked(self, button):
        if not self.is_running:
            if not self.actions:
                toast = Adw.Toast.new("No actions to run! Please add actions first.")
                self.toast_overlay.add_toast(toast)
                return

            # Persist any pending edit first: if the app or machine dies during
            # the run, the project on disk must already contain this state.
            if self.has_unsaved_changes and not self.save_app_state():
                return

            self.is_running = True
            self.status_label.set_text("Starting automation...")
            self._sync_status_bar_mode()
            self.is_paused = False
            self.stop_requested = False
            self.active_process = None
            self._driver_quit_started = False
            self.var_reset_btn.set_visible(False)
            self.log_buffer.set_text("")

            self.play_btn.set_label("Stop Automation")
            self.play_btn.set_icon_name("media-playback-stop-symbolic")
            self.play_btn.set_tooltip_text("Stop the running automation")
            self.play_btn.remove_css_class("suggested-action")
            self.play_btn.add_css_class("destructive-action")
            
            self.pause_btn.set_sensitive(True)
            self.pause_btn.set_icon_name("media-playback-pause-symbolic")

            self.set_app_interactive(False)

            initial_vars_snapshot = copy.deepcopy(self.variables)
            self.runtime_snapshot = copy.deepcopy(initial_vars_snapshot)
            start_daemon_thread(
                self.worker_thread_func, initial_vars_snapshot)
        else:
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
