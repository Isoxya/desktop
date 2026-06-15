# -*- coding: utf-8 -*-
import os
import json
import copy
from gi.repository import Gtk, Adw, Gdk
from webstudio.state import load_app_state as read_state_file, StateLoadError
from webstudio.utils.helpers import strip_action_ids

class WindowActionsMixin:
    def on_projects_clicked(self, button):
        """Projects now live in the unified Settings window."""
        return self.open_settings_window("project_manager")

    def on_save_project_clicked(self, button):
        if not self.save_app_state():
            return
        proj_name = os.path.basename(self.state_file_path).removesuffix(".webstudio")
        toast = Adw.Toast.new(f"Project '{proj_name}' saved successfully.")
        self.toast_overlay.add_toast(toast)

    def _adopt_project(self, filepath, actions, variables, webdriver_config, locked=False,
                       chat=None):
        """Switch the whole editor over to a project that has already loaded."""
        self.state_file_path = filepath
        self.actions = actions
        self.variables = variables
        self.webdriver_config = webdriver_config
        self.project_locked = bool(locked)
        # The AI conversation belongs to the project, so it is replaced with
        # the one that came with it.
        self.set_ai_chat(chat)
        self.runtime_variables = copy.deepcopy(variables)
        self.runtime_snapshot = None
        self.current_running_action = None
        self.flash_action = None
        self.last_focused_action = None
        self.active_parent_list = None

        # Undo history belongs to the project that was open, not this one.
        self.undo_stack.clear()
        self.redo_stack.clear()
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

    def load_project_from_path(self, filepath):
        """Open ``filepath``.  Returns ``False`` and keeps the current project
        untouched if the file cannot be read."""
        try:
            actions, variables, webdriver_config, locked, chat = read_state_file(
                filepath,
                self.default_variables,
                self.default_webdriver_config,
            )
        except StateLoadError as exc:
            self._show_error_dialog(
                "Could Not Open Project",
                f"WebStudio could not read:\n{filepath}\n\n{exc}\n\n"
                "The current project was left open and unchanged.",
            )
            return False

        self._adopt_project(filepath, actions, variables, webdriver_config,
                            locked=locked, chat=chat)
        return True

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
            if self.load_project_from_path(filepath) and on_loaded:
                on_loaded()

        self.guard_unsaved_changes(proceed, "open another project", transient_for=transient_for)

    def copy_action_id(self, action_id):
        """Put an action id on the clipboard, for the command palette."""
        Gdk.Display.get_default().get_clipboard().set(action_id)
        self.toast_overlay.add_toast(Adw.Toast.new(f"Copied id {action_id}"))

    def push_undo_state(self):
        state = {
            "actions": copy.deepcopy(self.actions),
            "variables": copy.deepcopy(self.variables)
        }
        self.undo_stack.append(state)
        self.redo_stack.clear()
        self.has_unsaved_changes = True

    def on_key_pressed(self, controller, keyval, keycode, state):
        if self.is_running:
            return False

        is_ctrl = (state & Gdk.ModifierType.CONTROL_MASK) != 0

        if is_ctrl and keyval in [ord('z'), ord('Z')]:
            self.perform_undo()
            return True
        elif is_ctrl and keyval in [ord('y'), ord('Y')]:
            self.perform_redo()
            return True
        elif is_ctrl and keyval in [ord('c'), ord('C')]:
            if self.last_focused_action:
                self.clipboard_action = copy.deepcopy(self.last_focused_action)
                toast = Adw.Toast.new("Action copied to clipboard.")
                self.toast_overlay.add_toast(toast)
            return True
        elif is_ctrl and keyval in [ord('v'), ord('V')]:
            if self.refuse_edit():
                return True
            if self.clipboard_action:
                self.push_undo_state()
                target_list = self.active_parent_list if self.active_parent_list is not None else self.actions
                pasted = copy.deepcopy(self.clipboard_action)
                strip_action_ids(pasted)
                target_list.append(pasted)
                self.rebuild_list_box()
                self.main_stack.set_visible_child_name("list")
                self.save_app_state()
                toast = Adw.Toast.new("Action pasted successfully!")
                self.toast_overlay.add_toast(toast)
            return True
        elif is_ctrl and keyval in [ord('s'), ord('S')]:
            if self.save_app_state():
                toast = Adw.Toast.new("Workflow state saved successfully.")
                self.toast_overlay.add_toast(toast)
            return True

        return False

    def perform_undo(self):
        if self.refuse_edit():
            return
        if not self.undo_stack:
            toast = Adw.Toast.new("Nothing to undo.")
            self.toast_overlay.add_toast(toast)
            return

        current_state = {
            "actions": copy.deepcopy(self.actions),
            "variables": copy.deepcopy(self.variables)
        }
        self.redo_stack.append(current_state)

        prev_state = self.undo_stack.pop()
        self.actions = prev_state["actions"]
        self.variables = prev_state["variables"]
        self.runtime_variables = dict(self.variables)

        self.rebuild_var_list(animate=True)
        self.rebuild_list_box()
        if self.actions:
            self.main_stack.set_visible_child_name("list")
        else:
            self.main_stack.set_visible_child_name("empty")
        self.save_app_state()

        toast = Adw.Toast.new("Undo performed.")
        self.toast_overlay.add_toast(toast)

    def perform_redo(self):
        if self.refuse_edit():
            return
        if not self.redo_stack:
            toast = Adw.Toast.new("Nothing to redo.")
            self.toast_overlay.add_toast(toast)
            return

        current_state = {
            "actions": copy.deepcopy(self.actions),
            "variables": copy.deepcopy(self.variables)
        }
        self.undo_stack.append(current_state)

        next_state = self.redo_stack.pop()
        self.actions = next_state["actions"]
        self.variables = next_state["variables"]
        self.runtime_variables = dict(self.variables)

        self.rebuild_var_list(animate=True)
        self.rebuild_list_box()
        if self.actions:
            self.main_stack.set_visible_child_name("list")
        else:
            self.main_stack.set_visible_child_name("empty")
        self.save_app_state()

        toast = Adw.Toast.new("Redo performed.")
        self.toast_overlay.add_toast(toast)

    def open_shortcuts_dialog(self, button):
        """Shortcuts now live in the unified Settings window."""
        return self.open_settings_window("shortcuts")
