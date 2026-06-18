# -*- coding: utf-8 -*-
"""Browser and WebDriver settings form."""

import copy
import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw, Gdk, Gio, GLib

from webstudio.browser.config import BROWSER_TYPE as BUILTIN_BROWSER_TYPE
from webstudio.browser.ui.import_from_browser import ImportFromBrowserDialog
from webstudio.command_engine.builders import settings_command
from webstudio.project import (
    backup_state_file,
    is_safe_project_name,
    save_app_state as write_state_file,
    strip_project_extension,
)
from webstudio.settings.defaults import DEFAULT_SELECTORS
from webstudio.settings.encoding import canonical_selector
from webstudio.ui.a11y import describe_icon_controls
from webstudio.ui.dialog_helpers import (
    _call_on_saved, _is_safe_project_name, _open_wsp_file, _run_bg,
    _strip_project_extension, _toast,
)
from webstudio.utils.files import atomic_copy_file
from webstudio import variables as variable_module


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
        candidate = _strip_project_extension((row.get_text() or "").strip())
        if not candidate or candidate == self.project_name:
            return
        if not _is_safe_project_name(candidate):
            self._set_name_text(self.project_name or "")
            error = Adw.MessageDialog(
                transient_for=self,
                heading="Invalid Project Name",
                body="Use a single file name without '/' or '\\' characters.",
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
