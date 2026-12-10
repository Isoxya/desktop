# -*- coding: utf-8 -*-
"""Automatic-run and background controls for the Configure/Preferences page."""

import copy

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw

from isoxya.settings.defaults import DEFAULT_UI_PREFERENCES
from isoxya.settings.triggers import (
    MAX_WEBHOOK_PORT, MIN_WEBHOOK_PORT, normalize_triggers,
)
from isoxya.settings.ui_preferences import (
    background_mode_enabled, load_ui_preferences, webhook_port,
)


class AutomaticRunsMixin:
    """The project trigger editor and the application background controls."""

    def _build_trigger_group(self, page):
        self.triggers_group = None
        self.triggers_warning_row = None
        self.trigger_editor = None
        if self.mode != self.MODE_PROJECT or self.is_subflow:
            return
        from isoxya.ui.settings.forms.browser_profile.triggers import (
            InlineTriggerEditor,
        )

        triggers_group = Adw.PreferencesGroup()
        triggers_group.set_title("Automatic Runs")
        triggers_group.set_description(
            "Run the saved project file on a schedule, when a file changes, "
            "when Isoxya starts, or when a local webhook is called. Unsaved "
            "editor changes are not included.")
        self.triggers_group = triggers_group

        warning_row = Adw.ActionRow()
        warning_row.set_title("Automatic Runs Are Paused")
        warning_row.set_subtitle(
            "Turn on Keep Running in the Background in Preferences to use "
            "triggers. Isoxya must stay running for them to fire.")
        warning_row.set_visible(not self._automatic_runs_allowed())
        self.triggers_warning_row = warning_row
        triggers_group.add(warning_row)

        self.trigger_editor = InlineTriggerEditor(
            self,
            triggers_group,
            normalize_triggers(
                self.config_dict.get("triggers"), strict=False),
            webhook_port(self._live_ui_preferences()),
            on_save=self._save_triggers,
        )

        page.add(triggers_group)
        self._refresh_triggers_summary()

    def _build_background_group(self, page):
        background_group = Adw.PreferencesGroup()
        background_group.set_title("Background")
        self.background_group = background_group
        background_row = Adw.SwitchRow()
        background_row.set_title("Keep Running in the Background")
        from isoxya.platform.notifications import background_mode

        if background_mode() == "tray":
            background_row.set_subtitle(
                "Closing the last window leaves Isoxya running, so it opens "
                "at once when you start it again. Quit it for good from its "
                "notification-area icon or with Ctrl+Q.")
        else:
            background_row.set_subtitle(
                "Closing the last window leaves Isoxya running, so it opens "
                "at once when you start it again. Quit it for good from its "
                "notification, with Ctrl+Q, or from the desktop's list of "
                "background apps.")
        background_row.set_active(bool(self.ui_config.get(
            "run_in_background",
            DEFAULT_UI_PREFERENCES["run_in_background"])))
        background_row.connect(
            "notify::active", self._on_background_toggled)
        self.background_row = background_row
        background_group.add(background_row)

        port_row = Adw.SpinRow.new_with_range(
            MIN_WEBHOOK_PORT, MAX_WEBHOOK_PORT, 1)
        port_row.set_digits(0)
        port_row.set_title("Webhook Port")
        port_row.set_subtitle(
            "Local webhook listener for automatic runs; it binds to "
            "127.0.0.1 only. Use a tunnel or reverse proxy for services "
            "outside this computer.")
        port_row.set_value(webhook_port(self.ui_config))
        port_row.connect("notify::value", self._on_webhook_port_changed)
        self.webhook_port_row = port_row
        background_group.add(port_row)
        page.add(background_group)

    def _on_background_toggled(self, row, _pspec):
        """Save whether closing the last window keeps the app running."""
        if getattr(self, "_loading", False) or self.ui_config is None:
            return
        if getattr(self, "_background_toggle_guard", False):
            return
        enabled = bool(row.get_active())
        if not enabled and self._configured_trigger_count():
            dialog = Adw.MessageDialog(
                transient_for=self,
                heading="Pause Automatic Runs?",
                body=(
                    "Automatic runs need Keep Running in the Background. "
                    "Turning it off stops schedules, file watches and "
                    "webhooks now, and they will not work after you close "
                    "Isoxya."))
            dialog.add_response("keep", "Keep Background On")
            dialog.add_response("pause", "Pause Automatic Runs")
            dialog.set_response_appearance(
                "pause", Adw.ResponseAppearance.DESTRUCTIVE)
            dialog.set_default_response("keep")
            dialog.set_close_response("keep")

            def answered(_dialog, response):
                if response == "pause":
                    self._save_background_preference(False)
                else:
                    self._background_toggle_guard = True
                    try:
                        row.set_active(True)
                    finally:
                        self._background_toggle_guard = False

            dialog.connect("response", answered)
            dialog.present()
            return
        self._save_background_preference(enabled)

    def _save_background_preference(self, enabled):
        if self.ui_config is None:
            return
        self.ui_config["run_in_background"] = bool(enabled)
        if callable(self.on_ui_saved):
            self.on_ui_saved(copy.deepcopy(self.ui_config), None)
        self._refresh_triggers_summary()

    def _on_webhook_port_changed(self, row, _pspec):
        if getattr(self, "_loading", False) or self.ui_config is None:
            return
        self.ui_config["webhook_port"] = int(row.get_value())
        editor = getattr(self, "trigger_editor", None)
        if editor is not None:
            editor.set_port(int(row.get_value()))
        if callable(self.on_ui_saved):
            self.on_ui_saved(copy.deepcopy(self.ui_config), None)

    def _live_ui_preferences(self):
        """Preferences already applied in this process, before the disk write."""
        live = getattr(self.parent_window, "ui_preferences", None)
        if isinstance(live, dict):
            return live
        if isinstance(self.ui_config, dict):
            return self.ui_config
        return load_ui_preferences()

    def _automatic_runs_allowed(self):
        from isoxya.platform.notifications import (
            background_preference_supported,
        )
        return background_preference_supported(
            background_mode_enabled(self._live_ui_preferences()))

    def _configured_trigger_count(self):
        """Count enabled triggers in every visible project for the warning."""
        from isoxya.projects.core import load_project_config
        from isoxya.projects.recent import visible_projects
        from isoxya.settings.defaults import DEFAULT_PROJECT_CONFIG

        count = 0
        for path in visible_projects():
            try:
                config = load_project_config(path, DEFAULT_PROJECT_CONFIG)
            except Exception:
                continue
            count += sum(
                1 for trigger in normalize_triggers(
                    config.get("triggers")
                    if isinstance(config, dict) else [],
                    strict=False)
                if trigger["enabled"])
        return count

    def _refresh_triggers_summary(self, triggers=None):
        warning = getattr(self, "triggers_warning_row", None)
        if warning is not None:
            warning.set_visible(not self._automatic_runs_allowed())
        editor = getattr(self, "trigger_editor", None)
        if editor is not None:
            source = (self.config_dict.get("triggers")
                      if triggers is None else triggers)
            editor.set_port(webhook_port(self._live_ui_preferences()))
            editor.sync(source)

    def flush_pending_trigger_edits(self):
        """Save a debounced trigger edit before the window closes."""
        editor = getattr(self, "trigger_editor", None)
        if editor is None:
            return True
        try:
            return editor.flush()
        except Exception as exc:
            print(f"Could not save automatic-run changes: {exc}")
            return False

    def discard_pending_trigger_edits(self):
        """Drop a debounced trigger edit when the project is discarded."""
        editor = getattr(self, "trigger_editor", None)
        if editor is None:
            return True
        try:
            return editor.discard()
        except Exception as exc:
            print(f"Could not discard automatic-run changes: {exc}")
            return False

    def _save_triggers(self, triggers):
        from isoxya.settings.triggers import encode_triggers

        encoded = encode_triggers(triggers)
        saved = self._run_project_settings({"triggers": encoded})
        if saved:
            self._refresh_triggers_summary(triggers)
        return saved


__all__ = ["AutomaticRunsMixin"]
