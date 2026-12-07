# -*- coding: utf-8 -*-
"""Where a called subflow runs and how its separate tab is configured."""

from gi.repository import Adw, Gtk

from isoxya.projects.core.subflows import (
    SUBFLOW_TAB_MODE_LABELS, SUBFLOW_TAB_MODES, SUBFLOW_TAB_SAME,
    SUBFLOW_TAB_SEPARATE, normalize_subflow_tab_mode,
)
from isoxya.settings.project_resolution import (
    SUBFLOW_RESOLUTION_ERROR, format_project_resolution,
    parse_project_resolution, project_resolution_label, resolution_label,
)
from isoxya.ui.shell.errors import report_status_error


class SubflowCallMixin:
    def _build_subflow_call_group(self):
        """Choose where a Call_Subflow block runs this subflow."""
        group = Adw.PreferencesGroup()
        group.set_title("When Called")
        group.set_description(
            "Choose where Call_Subflow runs this subflow and which browser "
            "profile and viewport a separate tab uses.")

        labels = [SUBFLOW_TAB_MODE_LABELS[mode]
                  for mode in self._subflow_tab_mode_values]
        mode_row = Adw.ComboRow()
        mode_row.set_title("Tab")
        mode_row.set_subtitle(
            "Same tab keeps the caller's page. Separate tab starts a "
            "temporary tab, then closes it and returns to the caller's tab "
            "when the subflow finishes.")
        mode_row.set_use_subtitle(True)
        mode_row.set_model(Gtk.StringList.new(labels))
        try:
            selected = self._subflow_tab_mode_values.index(
                self.subflow_tab_mode)
        except ValueError:
            selected = 0
        mode_row.set_selected(selected)
        mode_row.connect("notify::selected", self._on_subflow_tab_mode_changed)
        self.subflow_tab_mode_row = mode_row
        group.add(mode_row)

        profile_row = Adw.ComboRow()
        profile_row.set_title("Separate Tab Profile")
        profile_row.set_subtitle(
            "Profile used by the temporary tab. Available only when Tab is "
            "set to Separate tab.")
        profile_row.set_use_subtitle(True)
        profile_row.set_model(Gtk.StringList.new(["Default"]))
        profile_row.connect(
            "notify::selected", self._on_subflow_tab_profile_changed)
        self.subflow_tab_profile_row = profile_row
        group.add(profile_row)

        resolution_row = Adw.EntryRow()
        resolution_row.set_title("Separate Tab Resolution")
        resolution_row.set_show_apply_button(True)
        resolution_row.set_tooltip_text(
            "Width × Height in pixels for the temporary tab's fixed "
            "viewport. Leave empty to use the project resolution. Available "
            "only when Tab is set to Separate tab.")
        resolution_row.set_placeholder_text(
            project_resolution_label(self.config_dict))
        resolution_row.set_text(self._subflow_resolution_text())
        resolution_row.connect(
            "apply", self.on_subflow_resolution_applied)
        self.subflow_resolution_row = resolution_row
        group.add(resolution_row)

        self._sync_subflow_tab_profile_sensitivity()
        return group

    def _subflow_resolution_text(self):
        """The configured subflow resolution as a user-facing label."""
        try:
            parsed = parse_project_resolution(self.subflow_resolution)
        except Exception:
            parsed = None
        return resolution_label(*parsed) if parsed else ""

    def _sync_subflow_resolution_row(self):
        row = getattr(self, "subflow_resolution_row", None)
        if row is not None:
            row.set_text(self._subflow_resolution_text())

    def on_subflow_resolution_applied(self, row):
        """Validate and save the separate tab's viewport resolution."""
        if getattr(self, "_loading", False) or not self.is_subflow:
            return
        text = str(row.get_text() or "").strip()
        parsed = parse_project_resolution(text) if text else None
        if text and parsed is None:
            self._sync_subflow_resolution_row()
            report_status_error(
                self, SUBFLOW_RESOLUTION_ERROR,
                heading="Invalid Subflow Resolution")
            dialog = Adw.MessageDialog(
                transient_for=getattr(self, "parent_window", None) or self,
                heading="Invalid Subflow Resolution",
                body=SUBFLOW_RESOLUTION_ERROR,
            )
            dialog.add_response("ok", "OK")
            dialog.set_default_response("ok")
            dialog.set_close_response("ok")
            dialog.present()
            self._subflow_resolution_error_dialog = dialog
            return
        resolution = format_project_resolution(*parsed) if parsed else None
        if resolution == self.subflow_resolution:
            self._sync_subflow_resolution_row()
            return
        handler = self.on_subflow_resolution_saved
        if callable(handler) and handler(resolution) is False:
            self._sync_subflow_resolution_row()
            return
        self.subflow_resolution = resolution

    def _selected_subflow_tab_mode(self):
        row = getattr(self, "subflow_tab_mode_row", None)
        if row is None:
            return self.subflow_tab_mode
        index = row.get_selected()
        if 0 <= index < len(self._subflow_tab_mode_values):
            return self._subflow_tab_mode_values[index]
        return SUBFLOW_TAB_SAME

    def _selected_subflow_tab_profile(self):
        names = getattr(self, "_subflow_profile_names", [])
        row = getattr(self, "subflow_tab_profile_row", None)
        if row is None:
            return self.subflow_tab_profile
        index = row.get_selected()
        if 0 <= index < len(names):
            return names[index]
        return ""

    def _sync_subflow_tab_profile_sensitivity(self):
        sensitive = (
            self._selected_subflow_tab_mode() == SUBFLOW_TAB_SEPARATE)
        for name in ("subflow_tab_profile_row", "subflow_resolution_row"):
            row = getattr(self, name, None)
            if row is not None:
                row.set_sensitive(sensitive)

    def _on_subflow_tab_mode_changed(self, row, _pspec):
        if getattr(self, "_loading", False) or not self.is_subflow:
            return
        mode = self._selected_subflow_tab_mode()
        handler = self.on_subflow_tab_mode_saved
        if callable(handler) and handler(mode) is False:
            self._loading = True
            try:
                try:
                    saved = normalize_subflow_tab_mode(getattr(
                        self.parent_window, "subflow_tab_mode", None))
                except Exception:
                    saved = SUBFLOW_TAB_SAME
                saved = saved or SUBFLOW_TAB_SAME
                try:
                    index = self._subflow_tab_mode_values.index(saved)
                except ValueError:
                    index = 0
                row.set_selected(index)
            finally:
                self._loading = False
        else:
            self.subflow_tab_mode = mode
        self._sync_subflow_tab_profile_sensitivity()

    def _on_subflow_tab_profile_changed(self, row, _pspec):
        if getattr(self, "_loading", False) or not self.is_subflow:
            return
        if self._selected_subflow_tab_mode() != SUBFLOW_TAB_SEPARATE:
            return
        profile = self._selected_subflow_tab_profile()
        if not profile:
            return
        handler = self.on_subflow_tab_profile_saved
        if callable(handler) and handler(profile) is False:
            self._loading = True
            try:
                self.select_subflow_profile_by_name(getattr(
                    self.parent_window, "subflow_tab_profile", None))
            finally:
                self._loading = False
        else:
            self.subflow_tab_profile = profile
