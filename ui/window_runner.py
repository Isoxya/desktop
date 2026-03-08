# -*- coding: utf-8 -*-
import threading
import queue
import time
from webstudio.actions.executor import execute_actions
from webstudio.ui.dialogs import UserPromptDialog
from gi.repository import Adw

class WindowRunnerMixin:
    def process_ui_queue(self):
        try:
            while True:
                msg_type, data = self.ui_queue.get_nowait()
                if msg_type == "highlight":
                    self.current_running_action = data
                    self.rebuild_list_box()
                elif msg_type == "status_update":
                    first_line = data.splitlines()[0] if data else ""
                    self.status_label.set_text(first_line)
                elif msg_type == "log_append":
                    end_iter = self.log_buffer.get_end_iter()
                    self.log_buffer.insert(end_iter, data + "\n")
                    first_line = data.splitlines()[0] if data else ""
                    self.status_label.set_text(first_line)
                elif msg_type == "vars_updated":
                    self.rebuild_var_list()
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
                    toast = Adw.Toast.new(data)
                    self.toast_overlay.add_toast(toast)
        except queue.Empty:
            pass
        return True

    def check_pause_and_stop(self):
        if self.stop_requested:
            return True
        with self.pause_cond:
            while self.is_paused and not self.stop_requested:
                self.pause_cond.wait()
        return self.stop_requested

    def worker_thread_func(self, initial_vars_snapshot):
        self.runtime_variables = dict(initial_vars_snapshot)
        self.ui_queue.put(("vars_updated", None))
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
            if self.stop_requested:
                if driver:
                    try:
                        driver.quit()
                    except Exception:
                        pass
                self.runtime_variables = dict(self.variables)
                self.ui_queue.put(("vars_updated", None))
                finish_msg = "Automation stopped. Runtime state reset."

        self.log_message("--- Execution Complete ---")
        self.ui_queue.put(("finished", finish_msg))

    def on_play_stop_clicked(self, button):
        if not self.is_running:
            if not self.actions:
                toast = Adw.Toast.new("No actions to run! Please add actions first.")
                self.toast_overlay.add_toast(toast)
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

            initial_vars_snapshot = dict(self.variables)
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
