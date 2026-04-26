# -*- coding: utf-8 -*-
import os
import json
import copy
from gi.repository import Gtk, Adw, Gdk
from webstudio.state import load_app_state as read_state_file, StateLoadError
from webstudio import command_handlers
from webstudio import commands


def _collapsed_by_id(actions):
    """The current collapsed flag of every action that can hold children."""
    states = {}
    for action, _parent, _depth in commands.walk_actions(actions):
        action_id = str(action.get("id") or "")
        if action_id and isinstance(action.get("children"), list):
            states[action_id] = bool(action.get("collapsed", False))
    return states


def _history_actions(actions):
    """A copy of the workflow for undo/redo, without cosmetic collapse state."""
    snapshot = copy.deepcopy(actions)
    for action, _parent, _depth in commands.walk_actions(snapshot):
        action.pop("collapsed", None)
    return snapshot


def _restore_collapsed(actions, states):
    """Keep the user's current open/closed rows through undo or redo.

    A block that comes back from history did not exist a moment ago, so it
    starts open.  Blocks that are still on screen keep exactly the state they
    have now.
    """
    for action, _parent, _depth in commands.walk_actions(actions):
        if not isinstance(action.get("children"), list):
            continue
        action_id = str(action.get("id") or "")
        action["collapsed"] = bool(states.get(action_id, False))


class WindowActionsMixin:
    def run_edit_command(self, line, context=None):
        """Carry out an edit command and tell the user what happened."""
        try:
            message = command_handlers.carry_out(self, line, context=context)
        except commands.CommandError as exc:
            self.toast_overlay.add_toast(Adw.Toast.new(str(exc)))
            return False
        if message:
            self.toast_overlay.add_toast(Adw.Toast.new(message))
        return True

    def on_projects_clicked(self, button):
        """Projects now live in the unified Settings window."""
        return self.open_settings_window("project_manager")

    def on_save_project_clicked(self, button):
        return self.run_edit_command("edit\\save")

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
            "actions": _history_actions(self.actions),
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
            self.run_edit_command("edit\\undo")
            return True
        elif is_ctrl and keyval in [ord('y'), ord('Y')]:
            self.run_edit_command("edit\\redo")
            return True
        elif is_ctrl and keyval in [ord('c'), ord('C')]:
            action = self.last_focused_action
            action_id = str(action.get("id") or "") if action else ""
            if action_id:
                line = commands.SEPARATOR.join(
                    ("edit", "copy_to_clipboard", action_id))
                self.run_edit_command(line)
            return True
        elif is_ctrl and keyval in [ord('v'), ord('V')]:
            target_list = (self.active_parent_list
                           if self.active_parent_list is not None
                           else self.actions)
            self.run_edit_command(
                "edit\\paste", context={"target_list": target_list})
            return True
        elif is_ctrl and keyval in [ord('s'), ord('S')]:
            self.run_edit_command("edit\\save")
            return True

        return False

    def perform_undo(self, announce=True):
        if self.refuse_edit():
            return False
        if not self.undo_stack:
            if announce:
                toast = Adw.Toast.new("Nothing to undo.")
                self.toast_overlay.add_toast(toast)
            return False

        collapsed = _collapsed_by_id(self.actions)
        current_state = {
            "actions": _history_actions(self.actions),
            "variables": copy.deepcopy(self.variables)
        }
        self.redo_stack.append(current_state)

        prev_state = self.undo_stack.pop()
        self.actions = prev_state["actions"]
        _restore_collapsed(self.actions, collapsed)
        self.variables = prev_state["variables"]
        self.runtime_variables = dict(self.variables)

        self.rebuild_var_list(animate=True)
        self.rebuild_list_box()
        if self.actions:
            self.main_stack.set_visible_child_name("list")
        else:
            self.main_stack.set_visible_child_name("empty")
        self.save_app_state()

        if announce:
            toast = Adw.Toast.new("Undo performed.")
            self.toast_overlay.add_toast(toast)
        return True

    def perform_redo(self, announce=True):
        if self.refuse_edit():
            return False
        if not self.redo_stack:
            if announce:
                toast = Adw.Toast.new("Nothing to redo.")
                self.toast_overlay.add_toast(toast)
            return False

        collapsed = _collapsed_by_id(self.actions)
        current_state = {
            "actions": _history_actions(self.actions),
            "variables": copy.deepcopy(self.variables)
        }
        self.undo_stack.append(current_state)

        next_state = self.redo_stack.pop()
        self.actions = next_state["actions"]
        _restore_collapsed(self.actions, collapsed)
        self.variables = next_state["variables"]
        self.runtime_variables = dict(self.variables)

        self.rebuild_var_list(animate=True)
        self.rebuild_list_box()
        if self.actions:
            self.main_stack.set_visible_child_name("list")
        else:
            self.main_stack.set_visible_child_name("empty")
        self.save_app_state()

        if announce:
            toast = Adw.Toast.new("Redo performed.")
            self.toast_overlay.add_toast(toast)
        return True

    def open_shortcuts_dialog(self, button):
        """Shortcuts now live in the unified Settings window."""
        return self.open_settings_window("shortcuts")
