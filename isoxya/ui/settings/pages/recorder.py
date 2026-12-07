# -*- coding: utf-8 -*-
"""Settings page for the browser recorder: which action types to ignore."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw

from isoxya.settings.recorder_preferences import (
    load_recorder_ignore_actions, save_recorder_ignore_actions,
)
from isoxya.ui.shell.errors import report_status_error

# Action types the browser recorder can record.  Each entry is
# (action_name, human_label).  Users can choose which ones to ignore in
# Preferences so the recorder does not write them into the project.
RECORDER_ACTION_CHOICES = (
    ("Press_Element", "Click element"),
    ("Double_Click_Element", "Double-click element"),
    ("Right_Click_Element", "Right-click element"),
    ("Hover_Over_Element", "Hover element"),
    ("Type_Text", "Type text"),
    ("Press_Key", "Press key"),
    ("Select_Dropdown_Option", "Select dropdown option"),
    ("Check_Box", "Toggle checkbox"),
    ("Scroll_by_Pixels", "Scroll by pixels"),
    ("Drag_and_Drop_Element", "Drag and drop element"),
    ("Click_Coordinates", "Click coordinates"),
    ("Hover_Coordinates", "Hover coordinates"),
    ("Press_Keys", "Press keys"),
    ("Drag_and_Drop_Coordinates", "Drag and drop coordinates"),
    ("Upload_File", "Upload file"),
    ("Open_New_Tab", "Open new tab"),
    ("Close_Tab", "Close tab"),
)


class RecorderPage:
    """Recorder preferences: toggle which action types the recorder ignores."""

    def __init__(self, parent_window, settings_window=None):
        self.parent_window = parent_window
        self.settings_window = settings_window
        self.page = None
        self.recorder_ignored = {}

    def build_page(self):
        """Build the recorder preferences page."""
        existing = getattr(self, "_page", None)
        if existing is not None:
            return existing

        page = Adw.PreferencesPage()
        self.page = page

        group = Adw.PreferencesGroup()
        group.set_title("Recorder")
        group.set_description(
            "Choose which action types the browser recorder ignores. "
            "Ignored actions are still performed when recording but are not "
            "written into the project as actions.")
        page.add(group)

        self.recorder_ignored = {}
        ignored = set(load_recorder_ignore_actions())

        for action_name, label in RECORDER_ACTION_CHOICES:
            row = Adw.SwitchRow()
            row.set_title(label)
            row.set_subtitle(f"Ignore {action_name} when recording")
            row.set_active(action_name in ignored)
            row.connect("notify::active", self._on_recorder_ignored_toggled)
            group.add(row)
            self.recorder_ignored[action_name] = row

        self._page = page
        return page

    def _on_recorder_ignored_toggled(self, row, _pspec):
        """Persist recorder filters directly in the application settings."""
        if getattr(self, "_loading", False):
            return
        ignored = sorted(
            name for name, switch in self.recorder_ignored.items()
            if switch.get_active())
        if not save_recorder_ignore_actions(ignored):
            report_status_error(
                self.parent_window,
                "Isoxya could not write the recorder preferences.",
                heading="Could Not Save Recorder Settings")

    def _dialog_parent(self):
        """Keep dialogs above the Settings window when this page is embedded."""
        return self.settings_window or self.parent_window

    def build_bottom_bar(self):
        """No bottom bar for the recorder page."""
        return None


__all__ = ["RecorderPage", "RECORDER_ACTION_CHOICES"]
