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


class BrowserProfileActionsMixin:
    def on_lock_switch_toggled(self, switch, pspec):
        """Forward the lock switch to the window's confirmed lock flow.

        The confirmation is asynchronous, so the switch is not snapped back
        here: the window re-syncs it (via ``sync_lock_switch``) once the
        project's real lock state changes, including when the user cancels.
        """
        if getattr(self, "_ignore_lock_switch", False):
            return
        handler = self.on_lock_toggle
        if handler is None:
            return
        handler(None)

    def sync_lock_switch(self, locked):
        """Reflect the project's real lock state without re-triggering the flow."""
        switch = getattr(self, "lock_switch", None)
        if switch is None:
            return
        self._ignore_lock_switch = True
        try:
            switch.set_active(bool(locked))
        finally:
            self._ignore_lock_switch = False

    def copy_to_clipboard(self, text):
        display = Gdk.Display.get_default()
        clipboard = display.get_clipboard()
        clipboard.set(text)
        toast = Adw.Toast.new("Command copied to clipboard!")
        self.parent_window.toast_overlay.add_toast(toast)

    def run_shell_cmd(self, cmd, success_msg):
        import subprocess
        try:
            in_flatpak = os.path.exists("/.flatpak-info")
            full_cmd = f"flatpak-spawn --host {cmd}" if in_flatpak else cmd
            res = subprocess.run(full_cmd, shell=True, capture_output=True, text=True, timeout=5)
            if res.returncode == 0:
                toast = Adw.Toast.new(success_msg)
            else:
                toast = Adw.Toast.new(f"Command failed: {res.stderr.strip() or res.stdout.strip()}")
            self.parent_window.toast_overlay.add_toast(toast)
        except Exception as e:
            toast = Adw.Toast.new(f"Error executing command: {e}")
            self.parent_window.toast_overlay.add_toast(toast)
