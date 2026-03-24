# -*- coding: utf-8 -*-
import copy
import threading
import queue
import time
import traceback
from webstudio.actions.executor import execute_actions, snapshot_vars
from webstudio.ui.dialogs import UserPromptDialog
from webstudio.ui.animation import flash
from gi.repository import Adw, GLib

class WindowRunnerMixin:
    def process_ui_queue(self):
        # Drain everything first and rebuild each tree at most once per tick, so a fast
        # workflow does not trigger one full list rebuild per executed action.
        rebuild_list = False
        rebuild_vars = False
        while True:
            try:
                msg_type, data = self.ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                if msg_type == "highlight":
                    self.current_running_action = data
                    rebuild_list = True
                elif msg_type == "status_update":
                    first_line = data.splitlines()[0] if data else ""
                    self.status_label.set_text(first_line)
                elif msg_type == "log_append":
                    end_iter = self.log_buffer.get_end_iter()
                    self.log_buffer.insert(end_iter, data + "\n")
                    first_line = data.splitlines()[0] if data else ""
                    self.status_label.set_text(first_line)
                elif msg_type == "vars_updated":
                    # `data` is a private copy made by the worker thread, safe to read here.
                    if data is not None:
                        self.runtime_snapshot = data
                    rebuild_vars = True
                elif msg_type == "user_prompt":
                    prompt_title, prompt_msg, callback = data
                    dialog = UserPromptDialog(
                        parent=self,
                        prompt_title=prompt_title,
                        prompt_message=prompt_msg,
                        on_submitted=callback
                    )
                    dialog.present()
                elif msg_type == "finished":
                    self.is_running = False
                    self.current_running_action = None
                    self.runtime_snapshot = None
                    self.play_btn.set_label("Run Automation")
                    self.play_btn.set_icon_name("media-playback-start-symbolic")
                    self.play_btn.remove_css_class("destructive-action")
                    self.play_btn.add_css_class("suggested-action")
                    self.pause_btn.set_sensitive(False)
                    self.set_app_interactive(True)
                    self.var_reset_btn.set_visible(True)
                    self.rebuild_var_list()
                    first_line = data.splitlines()[0] if data else ""
                    self.status_label.set_text(first_line)
                    self.toast_overlay.add_toast(Adw.Toast.new(data))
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
        self.runtime_variables = copy.deepcopy(initial_vars_snapshot)
        self.active_driver = None
        self.ui_queue.put(("vars_updated", snapshot_vars(self.runtime_variables)))
        self.log_message("--- Executing Automation Sequence ---")

        driver = None
        finish_msg = "Web automation workflow executed successfully!"
        try:
            driver, _ = execute_actions(self, self.actions, self.runtime_variables, driver)
            if self.stop_requested:
                finish_msg = "Automation stopped by user."
        except Exception as e:
            self.log_message(f"Execution Error: {e}")
            finish_msg = f"Execution failed: {e}"
        finally:
            # A browser started inside a failed block is only reachable through active_driver.
            driver = driver or self.active_driver
            if self.stop_requested:
                if driver:
                    try:
                        driver.quit()
                    except Exception:
                        pass
                self.runtime_variables = copy.deepcopy(self.variables)
                self.ui_queue.put(("vars_updated", snapshot_vars(self.runtime_variables)))
                finish_msg = "Automation stopped. Runtime state reset."

        self.log_message("--- Execution Complete ---")
        self.ui_queue.put(("finished", finish_msg))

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
            self.is_paused = False
            self.stop_requested = False
            self.var_reset_btn.set_visible(False)
            self.log_buffer.set_text("")

            self.play_btn.set_label("Stop Automation")
            self.play_btn.set_icon_name("media-playback-stop-symbolic")
            self.play_btn.remove_css_class("suggested-action")
            self.play_btn.add_css_class("destructive-action")
            
            self.pause_btn.set_sensitive(True)
            self.pause_btn.set_icon_name("media-playback-pause-symbolic")

            self.set_app_interactive(False)

            initial_vars_snapshot = copy.deepcopy(self.variables)
            self.runtime_snapshot = copy.deepcopy(initial_vars_snapshot)
            t = threading.Thread(target=self.worker_thread_func, args=(initial_vars_snapshot,), daemon=True)
            t.start()
        else:
            self.log_message("--- Stop Requested --- -->")
            self.stop_requested = True
            with self.pause_cond:
                self.is_paused = False
                self.pause_cond.notify_all()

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
