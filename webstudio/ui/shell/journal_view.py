# -*- coding: utf-8 -*-
# -*- coding: utf-8 -*-
"""The structured run-journal view that replaced the raw log console.

The durable journal records the top-level actions of a run.  This mixin turns
that data into rows, adds the action that is currently running, and keeps the
run's messages in a separate "Details" section so they do not bury the action
timeline.  The journal exists in memory for every run; the durable setting only
decides whether it is also written to disk.
"""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw

MAX_JOURNAL_MESSAGES = 500

_ACTION_ICONS = {
    "completed": "object-select-symbolic",
    "skipped": "media-skip-forward-symbolic",
    "running": "media-playback-start-symbolic",
    "failed": "dialog-warning-symbolic",
}


class WindowJournalViewMixin:
    def clear_journal_view(self):
        """Reset the view and its message list for a new run."""
        self.journal_messages = []
        if hasattr(self, "journal_actions_box"):
            self._clear_box(self.journal_actions_box)
        if hasattr(self, "journal_messages_box"):
            self._clear_box(self.journal_messages_box)
        if hasattr(self, "journal_status_label"):
            self.journal_status_label.set_text("No run yet")
            self._set_journal_status_class(None)
        self._sync_journal_messages_header()

    def add_journal_message(self, text):
        """Append one message to the journal's Details section."""
        messages = getattr(self, "journal_messages", None)
        if messages is None:
            messages = self.journal_messages = []
        messages.append(text)
        if len(messages) > MAX_JOURNAL_MESSAGES:
            del messages[:len(messages) - MAX_JOURNAL_MESSAGES]
            self._rebuild_journal_messages()
        elif hasattr(self, "journal_messages_box"):
            self.journal_messages_box.append(self._journal_message_row(text))
        self._sync_journal_messages_header()

    def refresh_journal_view(self):
        """Rebuild the action timeline from the current journal."""
        if not hasattr(self, "journal_actions_box"):
            return
        self._clear_box(self.journal_actions_box)
        journal = getattr(self, "run_journal", None)
        data = journal.view_snapshot() if journal is not None else {}
        entries = self._journal_entries(data)
        for entry in entries:
            self.journal_actions_box.append(self._journal_action_row(entry))
        if not entries:
            empty = Adw.ActionRow(
                title="No actions recorded yet",
                subtitle="Start a run to record each action here.")
            empty.set_activatable(False)
            empty.add_css_class("dim-label")
            self.journal_actions_box.append(empty)
        self._set_journal_status(data.get("status") or "")
        self._sync_journal_messages_header()

    def _journal_entries(self, data):
        """Completed, skipped, running and failed actions in index order."""
        entries = []
        for entry in data.get("completed", []):
            if not isinstance(entry, dict):
                continue
            entries.append(dict(
                entry,
                state="skipped" if entry.get("skipped") else "completed"))

        failed_index = data.get("failed_index")
        if failed_index is not None:
            try:
                failed_index = int(failed_index)
            except (TypeError, ValueError):
                failed_index = None
        failed_action = data.get("failed_action") or {}
        error = data.get("error") or {}
        if failed_index is not None:
            if not any(entry.get("index") == failed_index for entry in entries):
                entries.append({
                    "index": failed_index,
                    "name": failed_action.get("name", ""),
                    "state": "failed",
                    "error": error.get("message", ""),
                })

        running = getattr(self, "current_running_action", None)
        running_index = self._running_action_index(running)
        if (running is not None and running_index is not None
                and running_index != failed_index
                and not any(entry.get("index") == running_index
                            for entry in entries)):
            entries.append({
                "index": running_index,
                "name": running.get("name", ""),
                "state": "running",
            })

        entries.sort(key=lambda entry: (
            entry.get("index") is None, entry.get("index", 0)))
        return entries

    def _running_action_index(self, action):
        if action is None:
            return None
        for index, candidate in enumerate(getattr(self, "actions", [])):
            if candidate is action:
                return index
        return None

    def _journal_action_row(self, entry):
        state = entry.get("state", "completed")
        row = Adw.ActionRow()
        index = entry.get("index")
        name = entry.get("name") or "Action"
        if isinstance(index, int):
            row.set_title(f"{index + 1}. {name}")
        else:
            row.set_title(name)

        if state == "completed":
            attempt = entry.get("attempt", 1)
            subtitle = (f"Completed on attempt {attempt}"
                        if isinstance(attempt, int) and attempt > 1 else "")
        elif state == "skipped":
            subtitle = "Skipped"
        elif state == "running":
            subtitle = "Running now"
        elif state == "failed":
            error_text = str(entry.get("error") or "")
            subtitle = f"Failed: {error_text}" if error_text else "Failed"
        else:
            subtitle = ""
        row.set_subtitle(subtitle)

        icon = Gtk.Image.new_from_icon_name(
            _ACTION_ICONS.get(state, "dialog-information-symbolic"))
        row.add_prefix(icon)
        row.set_activatable(False)
        row.set_selectable(False)
        row.add_css_class(f"journal-entry-{state}")
        return row

    def _journal_message_row(self, text):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.add_css_class("journal-message-row")
        row.set_margin_top(3)
        row.set_margin_bottom(3)
        row.set_margin_start(4)
        row.set_margin_end(4)
        icon = Gtk.Image.new_from_icon_name("utilities-terminal-symbolic")
        icon.set_valign(Gtk.Align.START)
        row.append(icon)
        label = Gtk.Label(label=str(text))
        label.set_wrap(True)
        label.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        label.set_xalign(0)
        label.set_hexpand(True)
        label.add_css_class("journal-message")
        row.append(label)
        return row

    def _rebuild_journal_messages(self):
        if not hasattr(self, "journal_messages_box"):
            return
        self._clear_box(self.journal_messages_box)
        for message in getattr(self, "journal_messages", []):
            self.journal_messages_box.append(
                self._journal_message_row(message))

    def _sync_journal_messages_header(self):
        if not hasattr(self, "journal_messages_header"):
            return
        has_messages = (
            hasattr(self, "journal_messages_box")
            and self.journal_messages_box.get_first_child() is not None)
        self.journal_messages_header.set_visible(has_messages)

    def _set_journal_status(self, status):
        if not hasattr(self, "journal_status_label"):
            return
        labels = {
            "running": "Running",
            "failed": "Failed",
            "success": "Complete",
            "stopped": "Stopped",
        }
        self.journal_status_label.set_text(labels.get(status, "No run yet"))
        self._set_journal_status_class(status)

    def _set_journal_status_class(self, status):
        if not hasattr(self, "journal_status_label"):
            return
        for css in ("accent", "success", "warning", "error", "dim-label"):
            self.journal_status_label.remove_css_class(css)
        css = {
            "running": "accent",
            "success": "success",
            "failed": "error",
            "stopped": "warning",
        }.get(status)
        self.journal_status_label.add_css_class(css or "dim-label")

    @staticmethod
    def _clear_box(box):
        child = box.get_first_child()
        while child is not None:
            next_child = child.get_next_sibling()
            box.remove(child)
            child = next_child
