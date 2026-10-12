# -*- coding: utf-8 -*-
"""Runs on the project manager's cards.

Every project card shows its own run: a spinner or result icon, a one-line
status, and the controls that make sense right now (pause, stop, retry, skip,
answer, details).  Several projects can run at once; the card of a project that
is not running looks as it always did.

The runs themselves belong to :class:`webstudio.runs.registry.RunRegistry`.
This module only draws what the registry reports.
"""

from types import SimpleNamespace

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk, GLib

from webstudio.app.run_outcome import (
    FAILED, RUN_CLASSES, STOPPED, SUCCESS, class_for_outcome,
)
from webstudio.runs.launch import RunRefused
from webstudio.runs.registry import AlreadyRunning
from webstudio.runs.status import describe, last_run_time
from webstudio.ui.run_scheduler import shared_registry
from webstudio.ui.shell.errors import show_error_toast

from webstudio.ui.icons import Icon

_PROJECT_PLAY_ICON = Icon.RUN
_PROJECT_PLAY_TOOLTIP = "Run this project"

_OUTCOME_LABELS = {
    SUCCESS: "succeeded",
    FAILED: "failed",
    STOPPED: "stopped",
}

_JOURNAL_ICONS = {
    "running": Icon.RUN,
    "success": Icon.SUCCESS,
    "failed": Icon.FAILURE,
    "stopped": Icon.STOP,
}

_STYLES = ("success", "warning", "error")


def _hide_menu_arrow(button):
    """Remove the arrow Gtk.MenuButton draws even when asked not to.

    The journal button doubles as a timestamp once a run ends.  It should
    read as a timestamp, not as a drop-down menu.
    """
    pending = [button]
    while pending:
        widget = pending.pop()
        child = widget.get_first_child()
        while child is not None:
            if child.get_css_name() == "arrow":
                child.set_visible(False)
                return
            pending.append(child)
            child = child.get_next_sibling()


class ProjectRunCardsMixin:
    """The project manager's view of the application's runs."""

    _close_confirmed = False

    # -- layout ----------------------------------------------------------- #
    def _build_manager_header(self, header_bar):
        self.header_bar = header_bar
        self.title_widget = Adw.WindowTitle(
            title=getattr(self, "_base_title", "Manage Projects"))
        header_bar.set_title_widget(self.title_widget)

    def _build_project_content(self):
        # The manager is a single column: the project list and, under it, the
        # Create/Open bar.  Runs show on the cards, so there is no run bar.
        self.project_toolbar = Adw.ToolbarView()
        self.project_toolbar.set_content(self._build_body())
        self.project_toolbar.set_vexpand(True)

        self.manager_body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.manager_body.set_hexpand(True)
        self.manager_body.set_vexpand(True)
        self.manager_body.append(self.project_toolbar)
        return self.manager_body

    # -- following the registry ------------------------------------------- #
    def _follow_runs(self):
        self._registry = shared_registry()
        self._prompt_dialogs = {}
        unsubscribe = self._registry.subscribe(self._on_run_changed)
        self.connect("destroy", lambda *_args: unsubscribe())

    def _project_row(self, path):
        """The project-list row for ``path``, if it is currently built."""
        if not path:
            return None
        list_box = getattr(self, "list_box", None)
        if list_box is None:
            return None
        for row in list_box:
            if getattr(row, "_ws_project_path", None) == path:
                return row
        return None

    def _on_run_changed(self, path, session):
        row = self._project_row(path)
        if row is not None:
            self._render_card(row, session)

    # -- building a card -------------------------------------------------- #
    def _decorate_run_card(self, row, path):
        """Add the run widgets to a project card and show its current run."""
        widgets = SimpleNamespace(shown=0, subtitle=None)

        spinner = Gtk.Spinner()
        spinner.set_valign(Gtk.Align.CENTER)
        icon = Gtk.Image()
        icon.set_valign(Gtk.Align.CENTER)
        prefix = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        prefix.append(spinner)
        prefix.append(icon)
        prefix.set_visible(False)
        row.add_prefix(prefix)
        widgets.prefix, widgets.spinner, widgets.icon = prefix, spinner, icon

        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        controls.set_valign(Gtk.Align.CENTER)
        controls.set_visible(False)

        registry = self._registry
        widgets.retry = self._icon_button(
            Icon.REFRESH, "Retry the action that failed",
            lambda _b, p=path: registry.recover(p, retry=True))
        widgets.skip = self._icon_button(
            Icon.SKIP, "Skip the action that failed and carry on",
            lambda _b, p=path: registry.recover(p, retry=False))
        widgets.answer = self._icon_button(
            Icon.QUESTION, "The run is waiting for your answer",
            lambda _b, p=path: self._ask_prompt(p))
        widgets.pause = self._icon_button(
            Icon.PAUSE, "Pause between actions",
            lambda _b, p=path: registry.toggle_pause(p))
        widgets.stop = self._icon_button(
            Icon.STOP, "Stop this run",
            lambda _b, p=path: registry.stop(p))

        details = Gtk.MenuButton()
        details.set_icon_name(Icon.JOURNAL)
        details.set_valign(Gtk.Align.CENTER)
        details.set_always_show_arrow(False)
        details.set_tooltip_text("Show what this run did")
        timeline = Gtk.ListBox()
        timeline.set_selection_mode(Gtk.SelectionMode.NONE)
        timeline.add_css_class("boxed-list")
        timeline.add_css_class("journal-timeline")
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_child(timeline)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_min_content_height(80)
        scrolled.set_max_content_height(320)
        scrolled.set_propagate_natural_height(True)
        scrolled.set_size_request(380, -1)
        popover = Gtk.Popover()
        popover.set_child(scrolled)
        details.set_popover(popover)
        _hide_menu_arrow(details)
        widgets.details, widgets.timeline = details, timeline

        for button in (widgets.retry, widgets.skip, widgets.answer,
                       widgets.pause, widgets.stop):
            controls.append(button)
        # The journal/log comes first, followed by play and the changing run
        # controls.  Keeping the log outside that group stops the card's
        # actions from moving between run states.
        row.add_suffix(details)
        play = getattr(row, "_ws_play_button", None)
        if play is not None:
            row.add_suffix(play)
        row.add_suffix(controls)
        widgets.controls = controls

        row._ws_run = widgets
        row.set_tooltip_text(None)
        self._render_card(row, self._registry.get(path))

    # -- drawing a card --------------------------------------------------- #
    def _render_card(self, row, session):
        widgets = getattr(row, "_ws_run", None)
        path = getattr(row, "_ws_project_path", None)
        if widgets is None:
            return
        play = getattr(row, "_ws_play_button", None)
        if session is None and path:
            # A finished run is archived so it no longer counts as current,
            # but its card still shows the last result's timestamp and journal.
            session = self._registry.last_result(path)

        if session is None:
            if row.get_subtitle() != path:
                row.set_subtitle(path or "")
            row.set_tooltip_text(None)
            widgets.prefix.set_visible(False)
            widgets.spinner.stop()
            widgets.controls.set_visible(False)
            widgets.details.set_visible(False)
            self._reset_card_journal_button(widgets)
            self._clear_card_journal(widgets)
            if play is not None:
                play.set_visible(True)
                play.set_icon_name(_PROJECT_PLAY_ICON)
                play.set_tooltip_text(_PROJECT_PLAY_TOOLTIP)
            return

        status = describe(session)
        if widgets.subtitle != status.text:
            widgets.subtitle = status.text
            row.set_subtitle(status.text)
        row.set_tooltip_text(path)

        widgets.prefix.set_visible(bool(status.spinning or status.icon))
        widgets.spinner.set_visible(status.spinning)
        if status.spinning:
            widgets.spinner.start()
        else:
            widgets.spinner.stop()
        widgets.icon.set_visible(bool(status.icon) and not status.spinning)
        if status.icon:
            widgets.icon.set_from_icon_name(status.icon)
        for style in _STYLES:
            widgets.icon.remove_css_class(style)
        if status.style:
            widgets.icon.add_css_class(status.style)

        widgets.controls.set_visible(not status.finished)
        widgets.details.set_visible(True)
        widgets.retry.set_visible(status.can_recover)
        widgets.skip.set_visible(status.can_recover)
        widgets.answer.set_visible(status.can_answer)
        widgets.pause.set_visible(status.can_pause)
        widgets.pause.set_icon_name(
            Icon.RUN if status.paused
            else Icon.PAUSE)
        widgets.pause.set_tooltip_text(
            "Resume the run" if status.paused else "Pause between actions")
        widgets.stop.set_visible(status.can_stop)
        self._render_card_journal_button(widgets, session, status)

        self._sync_card_journal(widgets, session)
        if play is not None:
            play.set_visible(not session.active)
            play.set_icon_name(_PROJECT_PLAY_ICON)
            play.set_tooltip_text(_PROJECT_PLAY_TOOLTIP)
        if session.pending_prompt is not None and self.get_mapped():
            self._show_prompt(path, session)

    def _reset_card_journal_button(self, widgets):
        """Put the compact journal icon back on a card with no result."""
        details = widgets.details
        details.set_label("")
        details.set_icon_name(Icon.JOURNAL)
        _hide_menu_arrow(details)
        details.set_tooltip_text("Show what this run did")
        details.remove_css_class("last-run-badge")
        for css_class in RUN_CLASSES.values():
            details.remove_css_class(css_class)
        try:
            details.update_property(
                [Gtk.AccessibleProperty.LABEL], ["Show what this run did"])
        except Exception:
            pass

    def _render_card_journal_button(self, widgets, session, status):
        """Show a timestamp after a run ends, or the journal icon while it
        is still going."""
        details = widgets.details
        for css_class in RUN_CLASSES.values():
            details.remove_css_class(css_class)
        details.remove_css_class("last-run-badge")
        if status.finished:
            stamp = last_run_time(session) or "Last run"
            outcome = session.outcome
            label = _OUTCOME_LABELS.get(outcome, "finished")
            tooltip = f"Last run {label} at {stamp}. Show the journal."
            details.set_icon_name("")
            details.set_label(stamp)
            details.add_css_class("last-run-badge")
            details.add_css_class(class_for_outcome(outcome))
        else:
            tooltip = "Show what this run did"
            details.set_label("")
            details.set_icon_name(Icon.JOURNAL)
        _hide_menu_arrow(details)
        details.set_tooltip_text(tooltip)
        try:
            details.update_property(
                [Gtk.AccessibleProperty.LABEL], [tooltip])
        except Exception:
            pass

    def _clear_card_journal(self, widgets):
        while (child := widgets.timeline.get_first_child()) is not None:
            widgets.timeline.remove(child)
        widgets.shown = 0

    def _sync_card_journal(self, widgets, session):
        entries = session.entries
        if widgets.shown > len(entries):
            self._clear_card_journal(widgets)
        for text, status in entries[widgets.shown:]:
            self._append_card_journal(widgets, text, status)
        widgets.shown = len(entries)

    @staticmethod
    def _append_card_journal(widgets, text, status):
        row = Gtk.ListBoxRow()
        row.set_activatable(False)
        row.set_selectable(False)
        row.add_css_class("journal-status-row")
        row.add_css_class(f"journal-status-{status}")
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.add_css_class("journal-status-content")
        icon = Gtk.Image.new_from_icon_name(
            _JOURNAL_ICONS.get(status, Icon.INFO))
        icon.set_pixel_size(12)
        box.append(icon)
        label = Gtk.Label(label=str(text))
        label.set_halign(Gtk.Align.START)
        label.set_xalign(0)
        label.set_hexpand(True)
        label.set_wrap(True)
        label.add_css_class("journal-status-text")
        box.append(label)
        row.set_child(box)
        widgets.timeline.append(row)

    # -- questions the run asks ------------------------------------------- #
    def _ask_prompt(self, path):
        session = self._registry.get(path)
        if session is not None:
            self._show_prompt(path, session)

    def _show_prompt(self, path, session):
        event = session.pending_prompt
        if event is None or path in self._prompt_dialogs:
            return
        from webstudio.actions.ui.user_prompt import UserPromptDialog

        def submitted(value, project=path):
            self._prompt_dialogs.pop(project, None)
            self._registry.answer(project, value)

        dialog = UserPromptDialog(
            parent=self, prompt_title=event.title,
            prompt_message=event.message, on_submitted=submitted)
        self._prompt_dialogs[path] = dialog
        dialog.present()

    # -- starting a run --------------------------------------------------- #
    def on_play_project(self, filepath):
        try:
            session = self._registry.start(filepath)
        except AlreadyRunning as exc:
            show_error_toast(self, str(exc))
            self._flash_card(filepath)
        except RunRefused as exc:
            show_error_toast(self, str(exc))
        else:
            self._warn_shared_profile(session)

    def _warn_shared_profile(self, session):
        """Say, once, that this run shares a browser profile with others."""
        others = session.shared_profile_with
        if not others:
            return
        names = ", ".join(f"'{name}'" for name in others)
        toast = Adw.Toast.new(
            f"'{session.project_name}' shares the browser profile "
            f"'{session.profile}' with {names}: they share cookies and "
            "logins.")
        toast.set_timeout(8)
        self.toast_overlay.add_toast(toast)

    def _flash_card(self, path):
        row = self._project_row(path)
        if row is None:
            return
        row.grab_focus()
        row.add_css_class("ws-soft-flash")
        GLib.timeout_add(
            700, lambda: row.remove_css_class("ws-soft-flash") or False)

    def _refuse_while_running(self, filepath, what):
        """A project that is running cannot be renamed or deleted."""
        if self._registry.is_active(filepath):
            show_error_toast(
                self, f"Stop the run before you {what} the project.")
            return True
        return False

    # -- closing ---------------------------------------------------------- #
    def _on_run_close_request(self, window):
        """Ask before a close that would end runs that are still going."""
        if self._close_confirmed:
            return False
        confirm = getattr(self.get_application(), "confirm_closing", None)
        if not callable(confirm):
            return False
        return bool(confirm(self, self._close_after_runs_stopped))

    def _close_after_runs_stopped(self):
        self._close_confirmed = True
        self.close()
