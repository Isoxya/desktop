# -*- coding: utf-8 -*-
"""The automatic-run trigger editor embedded in the Configure page."""

import copy
import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, GLib, Gtk

from isoxya.settings.triggers import (
    MAX_DEBOUNCE_SECONDS, MAX_INTERVAL_MINUTES, TRIGGER_APP_START,
    TRIGGER_DAILY, TRIGGER_FILE_CHANGE, TRIGGER_INTERVAL, TRIGGER_KINDS,
    TRIGGER_LABELS, TRIGGER_WEBHOOK, TriggerError, new_trigger,
    new_webhook_secret, normalize_triggers, trigger_summary,
    webhook_endpoint,
)
from isoxya.ui.icons import Icon

_WEEKDAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


class TriggerRow:
    """One expander row and the widgets that edit its trigger."""

    def __init__(self, dialog, trigger):
        self.dialog = dialog
        self.trigger = trigger
        self._updating = False
        self.row = Adw.ExpanderRow()
        self.row.set_title(TRIGGER_LABELS.get(
            trigger.get("kind"), "Automatic run"))
        self.row.set_subtitle(trigger_summary(trigger))

        self.switch = Gtk.Switch()
        self.switch.set_active(bool(trigger.get("enabled")))
        self.switch.set_valign(Gtk.Align.CENTER)
        self.switch.connect("notify::active", self._on_enabled)
        self.row.add_suffix(self.switch)

        remove = Gtk.Button(icon_name=Icon.DELETE)
        remove.set_tooltip_text("Remove this trigger")
        remove.add_css_class("flat")
        remove.set_valign(Gtk.Align.CENTER)
        remove.connect(
            "clicked", lambda _button: self.dialog.remove_trigger(self))
        self.row.add_suffix(remove)

        kind = trigger.get("kind")
        if kind == TRIGGER_INTERVAL:
            self._build_interval()
        elif kind == TRIGGER_DAILY:
            self._build_daily()
        elif kind == TRIGGER_FILE_CHANGE:
            self._build_file_change()
        elif kind == TRIGGER_APP_START:
            self._build_app_start()
        elif kind == TRIGGER_WEBHOOK:
            self._build_webhook()

    def _changed(self):
        self.row.set_subtitle(trigger_summary(self.trigger))
        self.dialog.trigger_changed(self)

    def _set(self, key, value):
        if self._updating or self.trigger.get(key) == value:
            return
        self.trigger[key] = value
        if key == "path":
            self._refresh_file_warning()
        self._changed()

    def _on_enabled(self, switch, _pspec):
        if self._updating:
            return
        enabled = bool(switch.get_active())
        if (enabled and self.trigger.get("kind") == TRIGGER_FILE_CHANGE
                and not str(self.trigger.get("path") or "").strip()):
            self._updating = True
            try:
                switch.set_active(False)
            finally:
                self._updating = False
            self.dialog.show_error(
                "Choose a file or folder for this trigger before turning it "
                "on.")
            return
        self.trigger["enabled"] = enabled
        self._changed()

    def _build_interval(self):
        row = Adw.SpinRow.new_with_range(1, MAX_INTERVAL_MINUTES, 1)
        row.set_digits(0)
        row.set_title("Every N Minutes")
        row.set_subtitle(
            "How often the project runs while Isoxya is in the background")
        row.set_value(int(self.trigger.get("every_minutes") or 60))
        row.connect("notify::value", lambda r, _p: self._set(
            "every_minutes", int(r.get_value())))
        self.row.add_row(row)

    def _build_daily(self):
        time_row = Adw.EntryRow()
        time_row.set_title("Time (HH:MM)")
        time_row.set_text(str(self.trigger.get("time") or "08:00"))
        time_row.connect("changed", lambda r: self._set(
            "time", r.get_text().strip()))
        self.row.add_row(time_row)

        day_row = Adw.ActionRow()
        day_row.set_title("Days")
        day_row.set_subtitle("Leave every day off to run seven days a week")
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        selected = set(self.trigger.get("weekdays") or [])
        buttons = []
        for day, name in enumerate(_WEEKDAY_NAMES):
            button = Gtk.ToggleButton(label=name)
            button.add_css_class("flat")
            button.set_tooltip_text(name)
            button.set_active(day in selected)
            button.connect("toggled", lambda _b: self._weekdays_changed(buttons))
            buttons.append(button)
            box.append(button)
        day_row.add_suffix(box)
        self.row.add_row(day_row)

    def _weekdays_changed(self, buttons):
        if self._updating:
            return
        days = [index for index, button in enumerate(buttons)
                if button.get_active()]
        self._set("weekdays", days)

    def _build_file_change(self):
        path_row = Adw.EntryRow()
        path_row.set_title("File or Folder")
        path_row.set_text(str(self.trigger.get("path") or ""))
        path_row.connect("changed", lambda r: self._set(
            "path", r.get_text().strip()))
        self.row.add_row(path_row)

        self.file_warning = Adw.ActionRow()
        self.file_warning.set_title("Path Not Found")
        self.file_warning.set_subtitle(
            "The trigger stays inactive until this path exists and automatic "
            "runs reload.")
        self.file_warning.set_activatable(False)
        self.file_warning.set_visible(False)
        self.row.add_row(self.file_warning)
        self._refresh_file_warning()

        pattern_row = Adw.EntryRow()
        pattern_row.set_title("Name Pattern (optional)")
        pattern_row.set_text(str(self.trigger.get("pattern") or ""))
        pattern_row.connect("changed", lambda r: self._set(
            "pattern", r.get_text().strip()))
        self.row.add_row(pattern_row)

        debounce_row = Adw.SpinRow.new_with_range(
            0, MAX_DEBOUNCE_SECONDS, 1)
        debounce_row.set_digits(0)
        debounce_row.set_title("Wait After a Change (seconds)")
        debounce_row.set_subtitle(
            "Wait this long after the last change before starting")
        debounce_row.set_value(int(
            self.trigger.get("debounce_seconds") or 0))
        debounce_row.connect("notify::value", lambda r, _p: self._set(
            "debounce_seconds", int(r.get_value())))
        self.row.add_row(debounce_row)

    def _refresh_file_warning(self):
        warning = getattr(self, "file_warning", None)
        if warning is None:
            return
        path = str(self.trigger.get("path") or "").strip()
        if not path:
            warning.set_visible(False)
            return
        warning.set_visible(not os.path.exists(os.path.expanduser(path)))

    def _build_app_start(self):
        row = Adw.ActionRow()
        row.set_title("Starts once each time Isoxya starts")
        row.set_subtitle(
            "Only one application-start run happens per session; saving the "
            "project does not fire it again.")
        row.set_activatable(False)
        self.row.add_row(row)

    def _build_webhook(self):
        endpoint_row = Adw.ActionRow()
        endpoint_row.set_title("Endpoint")
        endpoint_row.set_subtitle(
            "POST JSON, text or form data to this local address. The body is "
            "available to the project as webhook_body, webhook_json and "
            "webhook_headers.")
        entry = Gtk.Entry()
        entry.set_hexpand(True)
        entry.set_width_chars(42)
        entry.set_editable(False)
        self.endpoint_entry = entry
        endpoint_row.add_suffix(entry)

        copy = Gtk.Button(icon_name=Icon.COPY)
        copy.set_tooltip_text("Copy webhook address")
        copy.add_css_class("flat")
        copy.connect("clicked", lambda _b: self._copy_endpoint())
        endpoint_row.add_suffix(copy)

        regenerate = Gtk.Button(icon_name=Icon.REFRESH)
        regenerate.set_tooltip_text("Generate a new secret")
        regenerate.add_css_class("flat")
        regenerate.connect("clicked", lambda _b: self._regenerate_secret())
        endpoint_row.add_suffix(regenerate)
        self.row.add_row(endpoint_row)
        self._refresh_endpoint()

        debounce_row = Adw.SpinRow.new_with_range(
            0, MAX_DEBOUNCE_SECONDS, 1)
        debounce_row.set_digits(0)
        debounce_row.set_title("Wait Between Calls (seconds)")
        debounce_row.set_subtitle(
            "Calls inside this window start one run, not several")
        debounce_row.set_value(int(
            self.trigger.get("debounce_seconds") or 0))
        debounce_row.connect("notify::value", lambda r, _p: self._set(
            "debounce_seconds", int(r.get_value())))
        self.row.add_row(debounce_row)

        note = Adw.ActionRow()
        note.set_title("Local only")
        note.set_subtitle(
            "The listener binds to 127.0.0.1. Use a tunnel or reverse proxy "
            "to accept requests from another computer.")
        note.set_activatable(False)
        self.row.add_row(note)

    def _refresh_endpoint(self):
        entry = getattr(self, "endpoint_entry", None)
        if entry is not None:
            entry.set_text(webhook_endpoint(self.trigger, self.dialog.port))

    def _copy_endpoint(self):
        display = Gdk.Display.get_default()
        if display is None:
            return
        display.get_clipboard().set(
            webhook_endpoint(self.trigger, self.dialog.port))
        self.dialog.show_toast("Webhook address copied")

    def _regenerate_secret(self):
        self.trigger["secret"] = new_webhook_secret()
        self._refresh_endpoint()
        self._changed()


class InlineTriggerEditor:
    """The automatic-run list shown directly on the Configure page.

    Rows are edited in place and saved through the same command-backed path as
    the rest of the project settings.  A change is debounced so typing in a
    path or time does not start a command for every keystroke.
    """

    def __init__(self, parent, group, triggers, port, on_save=None):
        self.parent = parent
        self.group = group
        self.port = int(port)
        self.on_save = on_save
        self.triggers = [
            copy.deepcopy(trigger)
            for trigger in normalize_triggers(triggers, strict=False)
        ]
        self.trigger_rows = []
        self._dirty = False
        self._save_timeout_id = None
        self._status_timeout_id = None
        self._status_error = False

        self.empty_row = Adw.ActionRow()
        self.empty_row.set_title("No automatic runs yet")
        self.empty_row.set_subtitle(
            "Use Add to schedule, watch a file, start with Isoxya, or listen "
            "for a webhook.")
        self.empty_row.set_activatable(False)

        self.add_row = Adw.ActionRow()
        self.add_row.set_title("Add Trigger")
        self.add_row.set_subtitle(
            "Schedule, file watch, application start, or local webhook")
        self.add_row.set_activatable(False)
        add_button = Gtk.MenuButton()
        add_button.set_label("Add")
        add_button.set_valign(Gtk.Align.CENTER)
        add_button.add_css_class("flat")
        popover = Gtk.Popover()
        choices = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        for kind in TRIGGER_KINDS:
            button = Gtk.Button(label=TRIGGER_LABELS[kind])
            button.add_css_class("flat")
            button.connect(
                "clicked",
                lambda _button, kind=kind, popover=popover:
                    self._add_from_popover(kind, popover))
            choices.append(button)
        popover.set_child(choices)
        add_button.set_popover(popover)
        self.add_row.add_suffix(add_button)

        self.status_row = Adw.ActionRow()
        self.status_row.set_activatable(False)
        self.status_row.set_visible(False)

        self._rebuild_rows()

    # -- list management --------------------------------------------------- #
    def _rebuild_rows(self):
        for row in self.trigger_rows:
            if row.row.get_parent() is not None:
                self.group.remove(row.row)
        self.trigger_rows = [
            TriggerRow(self, trigger) for trigger in self.triggers
        ]
        self.empty_row.set_visible(not self.triggers)
        self._place_rows()

    def _place_rows(self):
        for row in (self.empty_row, self.add_row, self.status_row):
            if row.get_parent() is not None:
                self.group.remove(row)
        self.group.add(self.empty_row)
        for row in self.trigger_rows:
            self.group.add(row.row)
        self.group.add(self.add_row)
        self.group.add(self.status_row)

    def _add_from_popover(self, kind, popover):
        popover.popdown()
        self.add_trigger(kind)

    def add_trigger(self, kind):
        self.triggers.append(new_trigger(kind))
        self._rebuild_rows()
        self.trigger_rows[-1].row.set_expanded(True)
        self._dirty = True
        self._schedule_save(0)

    def remove_trigger(self, row):
        self.triggers = [
            trigger for trigger in self.triggers
            if trigger is not row.trigger
        ]
        self._rebuild_rows()
        self._dirty = True
        self._schedule_save(0)

    def trigger_changed(self, _row):
        self._dirty = True
        self._schedule_save()

    def sync(self, triggers):
        """Mirror a change made outside this editor without losing edits."""
        if self._dirty or self._save_timeout_id is not None:
            return
        wanted = normalize_triggers(triggers, strict=False)
        current = normalize_triggers(self.triggers, strict=False)
        if wanted == current:
            return
        self.triggers = [copy.deepcopy(trigger) for trigger in wanted]
        self._rebuild_rows()

    def set_port(self, port):
        self.port = int(port)
        for row in self.trigger_rows:
            row._refresh_endpoint()

    # -- save -------------------------------------------------------------- #
    def _schedule_save(self, delay=400):
        if self._save_timeout_id is not None:
            GLib.source_remove(self._save_timeout_id)
        self._save_timeout_id = GLib.timeout_add(delay, self._save)

    def flush(self):
        """Save a pending change now. Returns False if it could not save."""
        if self._save_timeout_id is not None:
            GLib.source_remove(self._save_timeout_id)
            self._save_timeout_id = None
        return self._save_now()

    def discard(self):
        """Drop a pending debounced edit without saving it."""
        if self._save_timeout_id is not None:
            GLib.source_remove(self._save_timeout_id)
            self._save_timeout_id = None
        self._dirty = False
        self._hide_status()
        return True

    def _save(self):
        """GLib timeout callback: save once and remove the timer."""
        self._save_timeout_id = None
        self._save_now()
        return False

    def _save_now(self):
        if not self._dirty:
            return True
        for trigger in self.triggers:
            if (trigger.get("kind") == TRIGGER_FILE_CHANGE
                    and trigger.get("enabled")
                    and not str(trigger.get("path") or "").strip()):
                self.show_error(
                    "Choose a file or folder for every enabled file-change "
                    "trigger.")
                return False
        try:
            triggers = normalize_triggers(self.triggers, strict=True)
        except TriggerError as exc:
            self.show_error(str(exc))
            return False
        if callable(self.on_save):
            try:
                saved = self.on_save(triggers)
            except Exception as exc:
                self.show_error(str(exc))
                return False
            if saved is False:
                self.show_error(
                    "The project could not save the trigger changes.")
                return False
        self._dirty = False
        self._hide_status()
        return True

    # -- messages ---------------------------------------------------------- #
    def show_toast(self, message):
        self._show_status(str(message), error=False)

    def show_error(self, message):
        self._show_status(str(message), error=True)

    def _show_status(self, message, *, error):
        self._status_error = bool(error)
        self.status_row.set_title(
            "Could Not Save Automatic Runs" if self._status_error
            else "Automatic Runs")
        self.status_row.set_subtitle(str(message))
        self.status_row.set_visible(True)
        self._clear_status_timeout()
        if not self._status_error:
            self._status_timeout_id = GLib.timeout_add_seconds(
                2, self._on_status_timeout)

    def _on_status_timeout(self):
        self._status_timeout_id = None
        self.status_row.set_visible(False)
        return False

    def _hide_status(self):
        self._clear_status_timeout()
        self.status_row.set_visible(False)
        return False

    def _clear_status_timeout(self):
        source = self._status_timeout_id
        if source is None:
            return
        self._status_timeout_id = None
        try:
            GLib.source_remove(source)
        except Exception:
            pass


__all__ = ["InlineTriggerEditor", "TriggerRow"]
