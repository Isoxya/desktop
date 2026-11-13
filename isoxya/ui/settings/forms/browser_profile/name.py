# -*- coding: utf-8 -*-
"""Browser and WebDriver settings form."""


import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib

from isoxya.projects.core.naming import is_safe_project_name, strip_project_extension
from isoxya.ui.shell.errors import report_status_error


class BrowserProfileNameMixin:
    def _on_name_changed(self, row):
        """Debounce typing in the name row, then rename."""
        if getattr(self, "_ignore_name_change", False) \
                or getattr(self, "_loading", False):
            return
        source = getattr(self, "_name_debounce_id", None)
        if source is not None:
            try:
                GLib.source_remove(source)
            except Exception:
                pass
        # 600 ms of quiet before touching the filesystem.
        self._name_debounce_id = GLib.timeout_add(600, self._commit_name_from_row)

    def _commit_name_from_row(self):
        self._name_debounce_id = None
        row = getattr(self, "name_entry", None)
        if row is not None:
            self.on_name_applied(row)
        return False

    def on_name_applied(self, row):
        """Rename the project from the name row (or restore it if invalid)."""
        if getattr(self, "_loading", False):
            return
        candidate = strip_project_extension((row.get_text() or "").strip())
        if not candidate or candidate == self.project_name:
            return
        if not is_safe_project_name(candidate):
            self._set_name_text(self.project_name or "")
            body = "Use a single file name without '/' or '\\' characters."
            report_status_error(self, body, heading="Invalid Project Name")
            error = Adw.MessageDialog(
                transient_for=self,
                heading="Invalid Project Name",
                body=body,
            )
            error.add_response("ok", "OK")
            error.set_default_response("ok")
            error.set_close_response("ok")
            error.present()
            self._name_error_dialog = error
            return
        if self.mode == self.MODE_PROJECT:
            self._run_project_settings([("project_name", candidate)])
            return
        if self.on_rename is not None and self.on_rename(candidate) is False:
            self._set_name_text(self.project_name or "")
            return
        self.project_name = candidate

    def _set_name_text(self, text):
        """Set the name row without re-triggering the debounced rename."""
        row = getattr(self, "name_entry", None)
        if row is None:
            return
        self._ignore_name_change = True
        try:
            row.set_text(text)
        finally:
            self._ignore_name_change = False
