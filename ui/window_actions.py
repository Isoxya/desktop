# -*- coding: utf-8 -*-
import os
import json
import copy
from gi.repository import Gtk, Adw, Gdk
from webstudio.ui.dialogs import ProjectsDialog, KeyboardShortcutsDialog

class WindowActionsMixin:
    def on_projects_clicked(self, button):
        dialog = ProjectsDialog(parent=self)
        dialog.present()

    def on_save_project_clicked(self, button):
        self.save_app_state()
        proj_name = os.path.basename(self.state_file_path)[:-11] if self.state_file_path.endswith(".webstudio") else os.path.basename(self.state_file_path)
        toast = Adw.Toast.new(f"Project '{proj_name}' saved successfully.")
        self.toast_overlay.add_toast(toast)

    def load_project_from_path(self, filepath):
        self.state_file_path = filepath
        self.load_app_state()
        self.rebuild_var_list()
        self.rebuild_list_box()
        if self.actions:
            self.main_stack.set_visible_child_name("list")
        else:
            self.main_stack.set_visible_child_name("empty")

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
            if self.clipboard_action:
                self.push_undo_state()
                target_list = self.active_parent_list if self.active_parent_list is not None else self.actions
                target_list.append(copy.deepcopy(self.clipboard_action))
                self.rebuild_list_box()
                self.main_stack.set_visible_child_name("list")
                self.save_app_state()
                toast = Adw.Toast.new("Action pasted successfully!")
                self.toast_overlay.add_toast(toast)
            return True
        elif is_ctrl and keyval in [ord('s'), ord('S')]:
            self.save_app_state()
            toast = Adw.Toast.new("Workflow state saved successfully.")
            self.toast_overlay.add_toast(toast)
            return True

        return False

    def perform_undo(self):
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

        self.rebuild_var_list()
        self.rebuild_list_box()
        if self.actions:
            self.main_stack.set_visible_child_name("list")
        else:
            self.main_stack.set_visible_child_name("empty")
        self.save_app_state()

        toast = Adw.Toast.new("Undo performed.")
        self.toast_overlay.add_toast(toast)

    def perform_redo(self):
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

        self.rebuild_var_list()
        self.rebuild_list_box()
        if self.actions:
            self.main_stack.set_visible_child_name("list")
        else:
            self.main_stack.set_visible_child_name("empty")
        self.save_app_state()

        toast = Adw.Toast.new("Redo performed.")
        self.toast_overlay.add_toast(toast)

    def open_shortcuts_dialog(self, button):
        dialog = KeyboardShortcutsDialog(parent=self)
        dialog.present()
