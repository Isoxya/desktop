# -*- coding: utf-8 -*-
"""Command history, undo, redo, clipboard and keyboard shortcuts."""

import copy

from gi.repository import Adw, Gdk, GLib, Gtk, Pango

from webstudio.actions.runtime.execution.journal import discard_journal
from webstudio.actions.tree import walk_actions
from webstudio.app.command_history import (
    UNDO_SIZE_KEY, batch_undo_needed, estimate_state_size,
    trim_command_history, trim_undo_stack,
)
from webstudio.app.document_sessions import DocumentSessions
from webstudio.app.timestamps import command_timestamp
from webstudio.app.shortcuts import edit_command_for_key
from webstudio.app.session import command_target
from webstudio.command_engine.engine import carry_out
from webstudio.secrets import redact_text
from webstudio.command_engine.language import (
    SEPARATOR, CommandError,
)
from webstudio.ui.shell.errors import clear_status_error, show_error_toast


def _debug_step_mode_for_key(keyval, state):
    """The debug command for a paused-run shortcut, if any."""
    if keyval == Gdk.KEY_F5:
        return "continue"
    if keyval == Gdk.KEY_F10:
        return "over"
    if keyval == Gdk.KEY_F11:
        if state & Gdk.ModifierType.SHIFT_MASK:
            return "out"
        return "into"
    return None


def _collapsed_by_id(actions):
    """The current collapsed flag of every action that can hold children."""
    states = {}
    for action, _parent, _depth in walk_actions(actions):
        action_id = str(action.get("id") or "")
        if action_id and isinstance(action.get("children"), list):
            states[action_id] = bool(action.get("collapsed", False))
    return states


def _history_actions(actions):
    """A copy of the workflow for undo/redo, without cosmetic collapse state."""
    snapshot = copy.deepcopy(actions)
    for action, _parent, _depth in walk_actions(snapshot):
        action.pop("collapsed", None)
    return snapshot


def _restore_collapsed(actions, states):
    """Keep the user's current open/closed rows through undo or redo."""
    for action, _parent, _depth in walk_actions(actions):
        if not isinstance(action.get("children"), list):
            continue
        action_id = str(action.get("id") or "")
        action["collapsed"] = bool(states.get(action_id, False))


class CommandHistoryRow(Gtk.ListBoxRow):
    """One compact row for a successful command."""

    def __init__(self, entry):
        super().__init__()
        self.set_activatable(False)
        self.set_selectable(False)
        self.add_css_class("command-history-row")

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        box.add_css_class("command-history-content")

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        stamp = Gtk.Label(label=f"[{entry.get('time') or '--:--:--'}]")
        stamp.set_valign(Gtk.Align.START)
        stamp.add_css_class("command-history-time")
        top.append(stamp)

        text = str(entry.get("text") or "")
        command = Gtk.Label(label=text)
        command.set_xalign(0)
        command.set_hexpand(True)
        command.set_ellipsize(Pango.EllipsizeMode.END)
        command.add_css_class("command-history-text")
        command.set_tooltip_text(text)
        top.append(command)
        box.append(top)

        message = str(entry.get("message") or "")
        if message:
            note = Gtk.Label(label=f"→ {message}")
            note.set_xalign(0)
            note.set_ellipsize(Pango.EllipsizeMode.END)
            note.add_css_class("command-history-message")
            note.set_tooltip_text(message)
            box.append(note)

        self.set_child(box)


class WindowHistoryMixin:
    def run_edit_command(self, line, context=None):
        """Carry out an edit command and tell the user what happened."""
        try:
            message = carry_out(command_target(self), line, context=context)
        except CommandError as exc:
            show_error_toast(self, str(exc))
            return False
        said = getattr(self, "command_said", None)
        if message and callable(said):
            # Only non-visual results, such as a clipboard copy, need a toast.
            said(message)
        return True

    def record_command_history(self, command, text, message, undo_before):
        """Keep a shared log of every successful command.

        The command engine calls this for the palette, the AI and every
        dialog, so all three appear in the same console.  A command that took
        an undo snapshot is tied to that snapshot: undoing or redoing the
        change removes or restores the matching line in the history.
        """
        command_id = str((command or {}).get("id") or "")
        if command_id in ("edit/undo", "edit/redo"):
            # Undo and redo move through history instead of becoming entries
            # in it; otherwise the next undo would only undo the undo command.
            return

        entries = getattr(self, "command_history", None)
        if entries is None:
            entries = []
            self.command_history = entries
        sequence = getattr(self, "_command_history_seq", 0) + 1
        self._command_history_seq = sequence

        entry = {
            "id": sequence,
            "command_id": command_id,
            "text": redact_text(str(text or "")),
            "message": redact_text(str(message or "")),
            "time": command_timestamp(),
            "undoable": False,
        }

        undo_stack = getattr(self, "undo_stack", None) or []
        try:
            first_new = max(0, int(undo_before))
        except (TypeError, ValueError):
            first_new = len(undo_stack)
        new_states = undo_stack[first_new:] if first_new <= len(undo_stack) else []
        if new_states:
            entry["undoable"] = True
            for state in new_states:
                if isinstance(state, dict):
                    state["command_history_id"] = sequence

        # Trim only after the newest state is tied to this history row.
        trim_undo_stack(undo_stack)
        entries.append(entry)
        self._trim_command_history()
        self._update_command_status(entry)
        self._append_command_history_row(entry)
        # A successful command is newer than the error it followed.
        clear_status_error(self)

    def _trim_command_history(self):
        """Drop the oldest entries when the console reaches its cap."""
        entries = getattr(self, "command_history", None)
        if not entries:
            return 0
        overflow = trim_command_history(entries)
        if overflow <= 0:
            return 0
        list_box = getattr(self, "command_history_list", None)
        if list_box is not None:
            for _ in range(overflow):
                child = list_box.get_first_child()
                if child is None:
                    break
                list_box.remove(child)
        return overflow

    def _append_command_history_row(self, entry):
        """Add one row without rebuilding the whole console."""
        list_box = getattr(self, "command_history_list", None)
        if list_box is None:
            return
        list_box.append(CommandHistoryRow(entry))
        self._set_command_history_status(
            list(getattr(self, "command_history", None) or []))
        self._scroll_command_history_to_bottom()

    def _command_history_index(self, entry_id):
        if entry_id is None:
            return None
        for index, entry in enumerate(
                getattr(self, "command_history", None) or []):
            if entry.get("id") == entry_id:
                return index
        return None

    def _update_command_status(self, entry=None):
        """Show the newest command in the status bar, with its full text in a tooltip."""
        label = getattr(self, "command_status_label", None)
        if label is None:
            return
        if entry is None:
            entries = getattr(self, "command_history", None) or []
            entry = entries[-1] if entries else None
        if entry is None:
            label.set_text("No commands in session")
            label.set_tooltip_text(
                "Commands run by you, the AI, or a dialog appear here.")
            label.add_css_class("dim-label")
            return
        text = str(entry.get("text") or "")
        label.set_text("Command: " + text)
        message = str(entry.get("message") or "")
        label.set_tooltip_text(text + (f"\n{message}" if message else ""))
        label.remove_css_class("dim-label")

    def _refresh_command_history_console(self):
        """Redraw the compact command-history list after a command, undo or redo."""
        list_box = getattr(self, "command_history_list", None)
        if list_box is None:
            return

        child = list_box.get_first_child()
        while child is not None:
            next_child = child.get_next_sibling()
            list_box.remove(child)
            child = next_child

        entries = list(getattr(self, "command_history", None) or [])
        self._set_command_history_status(entries)
        for entry in entries:
            if isinstance(entry, dict):
                list_box.append(CommandHistoryRow(entry))
        self._scroll_command_history_to_bottom()

    def _set_command_history_status(self, entries):
        """Mirror the journal's header bar: title plus session status."""
        label = getattr(self, "command_history_status_label", None)
        if label is None:
            return
        count = len(entries)
        if not count:
            label.set_text("No commands yet")
            label.remove_css_class("success")
            label.add_css_class("dim-label")
            label.set_tooltip_text(
                "Commands run by you, the AI, or a dialog appear here.")
            return
        label.set_text("Complete")
        label.remove_css_class("dim-label")
        label.add_css_class("success")
        label.set_tooltip_text(
            f"{count} command{'s' if count != 1 else ''} in this session.")

    def _scroll_command_history_to_bottom(self):
        """Keep the newest command in view after the list is laid out."""
        scrolled = getattr(self, "command_history_scrolled", None)
        if scrolled is None:
            return

        def scroll():
            adjustment = scrolled.get_vadjustment()
            if adjustment is not None:
                adjustment.set_value(max(
                    0.0,
                    adjustment.get_upper() - adjustment.get_page_size()))
            return False

        GLib.idle_add(scroll)

    def on_command_history_clicked(self, button):
        """Show or hide the command history below either center view."""
        revealer = getattr(self, "command_history_revealer", None)
        if revealer is None:
            return
        showing = not revealer.get_reveal_child()
        revealer.set_reveal_child(showing)
        if showing:
            self._refresh_command_history_console()
            button.set_tooltip_text("Hide Command History")
        else:
            button.set_tooltip_text("Show Command History")

    def _document_sessions_store(self):
        store = getattr(self, "_document_sessions", None)
        if store is None:
            store = DocumentSessions()
            self._document_sessions = store
        return store

    def _journal_view_data(self):
        """The journal view as it should look after switching back."""
        journal = getattr(self, "run_journal", None)
        if journal is not None:
            try:
                return journal.view_snapshot()
            except Exception as exc:
                print(f"Could not snapshot the run journal view: {exc}")
        return copy.deepcopy(
            getattr(self, "_journal_view_snapshot", None) or {})

    def _save_document_history(self, document_path=None):
        """Remember the console, undo state and journal view for a document."""
        path = document_path or getattr(self, "state_file_path", None)
        if not path:
            return False
        main_path = getattr(self, "_main_project_path", None) or path
        state = {
            "command_history": list(
                getattr(self, "command_history", None) or []),
            "sequence": int(getattr(self, "_command_history_seq", 0) or 0),
            "undo_stack": list(getattr(self, "undo_stack", None) or []),
            "redo_stack": list(getattr(self, "redo_stack", None) or []),
            "journal_view": self._journal_view_data(),
        }
        return self._document_sessions_store().save(path, main_path, state)

    def _restore_document_history(self, document_path):
        """Restore a document's console, undo state and journal view."""
        state = self._document_sessions_store().restore(document_path)
        if not isinstance(state, dict):
            self._reset_document_history()
            return False
        self.command_history = list(state.get("command_history") or [])
        self._command_history_seq = int(state.get("sequence") or 0)
        self.undo_stack = list(state.get("undo_stack") or [])
        self.redo_stack = list(state.get("redo_stack") or [])
        # The saved rows are display state; a run in this document is not
        # resumed until the user asks for it.
        self.run_journal = None
        self._journal_view_snapshot = copy.deepcopy(
            state.get("journal_view") or {})
        self.clear_journal_view()
        self.refresh_journal_view()
        self._update_command_status()
        self._refresh_command_history_console()
        return True

    def _reset_document_history(self):
        """Forget the histories that belonged to the document being left."""
        self.command_history = []
        self._command_history_seq = 0
        self.undo_stack = []
        self.redo_stack = []
        self.run_journal = None
        self._journal_view_snapshot = {}
        self.clear_journal_view()
        self._update_command_status()
        self._refresh_command_history_console()

    def _forget_main_project(self, main_path):
        """Flush every saved document that belonged to an old main project."""
        if not main_path:
            return
        store = self._document_sessions_store()
        for document_path in store.paths_for_main(main_path):
            discard_journal(document_path)
        discard_journal(main_path)
        store.discard_main(main_path)

    def copy_action_id(self, action_id):
        """Put an action id on the clipboard, for the command palette."""
        Gdk.Display.get_default().get_clipboard().set(action_id)
        self.toast_overlay.add_toast(Adw.Toast.new(f"Copied id {action_id}"))

    def _project_history_state(self):
        """The parts of a project an undo step must restore together."""
        state = {
            "actions": _history_actions(self.actions),
            "variables": copy.deepcopy(self.variables),
            "project_inputs": copy.deepcopy(
                getattr(self, "project_inputs", [])),
            "project_outputs": copy.deepcopy(
                getattr(self, "project_outputs", [])),
        }
        state[UNDO_SIZE_KEY] = estimate_state_size(state)
        return state

    def push_undo_state(self):
        depth = getattr(self, "_command_batch_depth", 0)
        already_pushed = bool(
            getattr(self, "_command_batch_undo_pushed", False))
        if not batch_undo_needed(depth, already_pushed):
            return
        if depth:
            self._command_batch_undo_pushed = True
        state = self._project_history_state()
        self.undo_stack.append(state)
        self.redo_stack.clear()
        self.has_unsaved_changes = True

    def on_key_pressed(self, controller, keyval, _keycode, state):
        if self.is_running:
            # Debug shortcuts only act while paused, so normal running keys
            # (and typing in prompts) keep their usual behavior.
            mode = _debug_step_mode_for_key(keyval, state)
            if mode and getattr(self, "debug_paused_path", None) is not None:
                self._debug_step(mode)
                return True
            return False

        is_ctrl = (state & Gdk.ModifierType.CONTROL_MASK) != 0

        command = edit_command_for_key(keyval, is_ctrl)
        if command is not None:
            self.run_edit_command(command)
            return True
        if is_ctrl and keyval in [ord('c'), ord('C')]:
            action = self.last_focused_action
            action_id = str(action.get("id") or "") if action else ""
            if action_id:
                line = SEPARATOR.join(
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
        current_state = self._project_history_state()

        prev_state = self.undo_stack.pop()
        history_id = prev_state.get("command_history_id")
        history_index = self._command_history_index(history_id)
        history_entry = None
        if history_index is not None:
            history_entry = self.command_history.pop(history_index)
        # The redo state is the state after the change, plus the row that was
        # taken out of the history.  Redoing can therefore put the row back at
        # its old place, even when save/copy rows follow it.
        current_state["command_history_id"] = history_id
        current_state["command_history_entry"] = history_entry
        current_state["command_history_index"] = history_index
        self.redo_stack.append(current_state)

        self.actions = prev_state["actions"]
        _restore_collapsed(self.actions, collapsed)
        self.variables = prev_state["variables"]
        self.project_inputs = prev_state.get("project_inputs", getattr(
            self, "project_inputs", []))
        self.project_outputs = prev_state.get("project_outputs", getattr(
            self, "project_outputs", []))
        self.runtime_variables = dict(self.variables)

        self.rebuild_var_list(animate=True)
        self.rebuild_list_box()
        if self.actions:
            self.main_stack.set_visible_child_name("list")
        else:
            self.main_stack.set_visible_child_name("empty")
        self.save_app_state()
        self._update_command_status()
        self._refresh_command_history_console()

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
        current_state = self._project_history_state()

        next_state = self.redo_stack.pop()
        history_id = next_state.get("command_history_id")
        history_entry = next_state.get("command_history_entry")
        history_index = next_state.get("command_history_index")
        current_state["command_history_id"] = history_id
        self.undo_stack.append(current_state)
        trim_undo_stack(self.undo_stack)

        self.actions = next_state["actions"]
        _restore_collapsed(self.actions, collapsed)
        self.variables = next_state["variables"]
        self.project_inputs = next_state.get("project_inputs", getattr(
            self, "project_inputs", []))
        self.project_outputs = next_state.get("project_outputs", getattr(
            self, "project_outputs", []))
        self.runtime_variables = dict(self.variables)

        if history_entry is not None and self._command_history_index(history_id) is None:
            entries = getattr(self, "command_history", None)
            if entries is None:
                entries = []
                self.command_history = entries
            if not isinstance(history_index, int):
                history_index = len(entries)
            history_index = max(0, min(history_index, len(entries)))
            entries.insert(history_index, history_entry)

        self.rebuild_var_list(animate=True)
        self.rebuild_list_box()
        if self.actions:
            self.main_stack.set_visible_child_name("list")
        else:
            self.main_stack.set_visible_child_name("empty")
        self.save_app_state()
        self._update_command_status()
        self._refresh_command_history_console()

        return True
