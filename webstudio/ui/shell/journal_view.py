# -*- coding: utf-8 -*-
"""The compact run-journal timeline.

The timeline interleaves the run's lifecycle statuses with its top-level
actions, so the opening "Run started" status sits above the first action and
the terminal status sits below the last one.  Action rows are updated in
place as the journal advances.  This is the only execution record in the
window; verbose logging has been removed.
"""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Pango

_ACTION_ICONS = {
    "completed": "object-select-symbolic",
    "skipped": "media-skip-forward-symbolic",
    "running": "media-playback-start-symbolic",
    "failed": "dialog-warning-symbolic",
    "stopped": "media-playback-stop-symbolic",
}

_STATUS_ICONS = {
    "running": "media-playback-start-symbolic",
    "success": "object-select-symbolic",
    "failed": "dialog-warning-symbolic",
    "stopped": "media-playback-stop-symbolic",
}

_STATUS_TEXT = {
    "running": "Run started",
    "success": "Run ended successfully",
    "failed": "Run failed",
    "stopped": "Run interrupted",
}


class JournalActionRow(Gtk.ListBoxRow):
    """One compact row for a top-level action."""

    def __init__(self):
        super().__init__()
        self.set_activatable(False)
        self.set_selectable(False)
        self._state = None
        self.action_name = ""

        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        box.add_css_class("journal-row-content")
        self.icon = Gtk.Image()
        self.icon.set_pixel_size(14)
        self.icon.set_valign(Gtk.Align.START)
        box.append(self.icon)

        text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        text_box.set_hexpand(True)
        self.title_label = Gtk.Label()
        self.title_label.set_xalign(0)
        self.title_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.title_label.add_css_class("journal-row-title")
        text_box.append(self.title_label)
        self.subtitle_label = Gtk.Label()
        self.subtitle_label.set_xalign(0)
        self.subtitle_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.subtitle_label.add_css_class("journal-row-subtitle")
        text_box.append(self.subtitle_label)
        box.append(text_box)
        self.set_child(box)

    @property
    def state(self):
        return self._state

    def update(self, entry):
        state = entry.get("state", "completed")
        if self._state is not None and self._state != state:
            self.remove_css_class(f"journal-entry-{self._state}")
        self.add_css_class(f"journal-entry-{state}")
        self._state = state
        self.icon.set_from_icon_name(
            _ACTION_ICONS.get(state, "dialog-information-symbolic"))
        index = entry.get("index")
        name = entry.get("name") or "Action"
        self.action_name = name
        title = f"{index + 1}. {name}" if isinstance(index, int) else name
        self.title_label.set_text(title)
        self.title_label.set_tooltip_text(title)
        subtitle = _action_subtitle(entry, state)
        self.subtitle_label.set_text(subtitle)
        self.subtitle_label.set_visible(bool(subtitle))
        self.set_tooltip_text(subtitle or None)


class JournalStatusRow(Gtk.ListBoxRow):
    """A run lifecycle status in the journal timeline."""

    def __init__(self, status, text=None):
        super().__init__()
        self.set_activatable(False)
        self.set_selectable(False)
        self.status = status
        self.add_css_class("journal-status-row")
        self.add_css_class(f"journal-status-{status}")

        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        box.add_css_class("journal-status-content")
        icon = Gtk.Image.new_from_icon_name(
            _STATUS_ICONS.get(status, "dialog-information-symbolic"))
        icon.set_pixel_size(14)
        icon.set_valign(Gtk.Align.START)
        box.append(icon)
        label = Gtk.Label(
            label=str(text or _STATUS_TEXT.get(status, status.title())))
        label.set_xalign(0)
        label.set_hexpand(True)
        label.add_css_class("journal-status-text")
        box.append(label)
        self.set_child(box)


def _action_subtitle(entry, state):
    if state == "completed":
        attempt = entry.get("attempt", 1)
        if isinstance(attempt, int) and attempt > 1:
            return f"Attempt {attempt}"
        return ""
    if state == "skipped":
        return "Skipped"
    if state == "running":
        return "Running"
    if state == "failed":
        error = str(entry.get("error") or "")
        return f"Failed: {error}" if error else "Failed"
    if state == "stopped":
        return "Stopped"
    return ""


class WindowJournalViewMixin:
    def clear_journal_view(self):
        """Reset the timeline and its row bookkeeping for a new run."""
        if hasattr(self, "journal_timeline"):
            self._clear_box(self.journal_timeline)
        self.journal_action_rows = {}
        self.journal_status_rows = []
        if hasattr(self, "journal_status_label"):
            self.journal_status_label.set_text("No run yet")
            self._set_journal_status_class(None)

    def add_journal_status(self, status, text=None):
        """Append one run lifecycle status to the timeline."""
        if not hasattr(self, "journal_timeline"):
            return
        row = JournalStatusRow(status, text)
        self.journal_timeline.append(row)
        rows = getattr(self, "journal_status_rows", None)
        if rows is None:
            rows = self.journal_status_rows = []
        rows.append(row)

    def refresh_journal_view(self):
        """Synchronize action rows with the current journal data."""
        if not hasattr(self, "journal_timeline"):
            return
        journal = getattr(self, "run_journal", None)
        data = journal.view_snapshot() if journal is not None else {}
        entries = self._journal_entries(data)
        rows = getattr(self, "journal_action_rows", None)
        if rows is None:
            rows = self.journal_action_rows = {}
        desired = set()
        for entry in entries:
            index = entry.get("index")
            if not isinstance(index, int):
                continue
            desired.add(index)
            row = rows.get(index)
            if row is None:
                row = JournalActionRow()
                rows[index] = row
                self.journal_timeline.append(row)
            row.update(entry)
        # The journal keeps only its newest completed entries; drop rows for
        # actions that have fallen out of that bounded timeline.
        for index in list(rows):
            row = rows[index]
            if index not in desired and row.state != "running":
                self.journal_timeline.remove(row)
                rows.pop(index, None)
        # A run stopped mid-action leaves a running row with no journal entry.
        for index, row in rows.items():
            if index not in desired and row.state == "running":
                row.update({
                    "index": index,
                    "name": row.action_name,
                    "state": "stopped",
                })
        self._set_journal_status(data.get("status") or "")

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

    def _set_journal_status(self, status):
        if not hasattr(self, "journal_status_label"):
            return
        labels = {
            "running": "Running",
            "failed": "Failed",
            "success": "Complete",
            "stopped": "Interrupted",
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
