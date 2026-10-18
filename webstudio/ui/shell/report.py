# -*- coding: utf-8 -*-
"""The run-report dialog and the window's report lifecycle.

Reports are written by the headless recorder in
``actions/runtime/execution/report.py``.  This mixin creates the recorder for
a run, opens the report dialog, and offers the recovery actions the plan
calls for: retry the failed action, resume an unfinished run, and open the
project folder.
"""

import os

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")

from gi.repository import Adw, Gio, Gtk, Pango

from webstudio.ui.key_handling import close_on_escape
from webstudio.actions.runtime.execution.journal import load_journal
from webstudio.actions.runtime.execution.report import (
    RunReport, format_duration, load_latest_report,
)
from webstudio.actions.runtime.support import snapshot_vars
from webstudio.settings.execution import execution_config
from webstudio.settings.ui_preferences import debug_options_enabled

_STATUS_ICONS = {
    "success": "object-select-symbolic",
    "failed": "dialog-warning-symbolic",
    "skipped": "media-skip-forward-symbolic",
    "stopped": "media-playback-stop-symbolic",
    "running": "media-playback-start-symbolic",
}

_STATUS_LABELS = {
    "success": "Complete",
    "failed": "Failed",
    "stopped": "Stopped",
    "running": "Running",
}

# A large report should not build every GTK row before the window appears.
REPORT_PAGE_SIZE = 200


class ReportActionRow(Gtk.ListBoxRow):
    """One compact action row in the report dialog."""

    def __init__(self, entry):
        super().__init__()
        self.set_activatable(False)
        self.set_selectable(False)
        self.add_css_class("report-action-row")

        status = str(entry.get("status") or "running")
        self.add_css_class(f"report-entry-{status}")
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        box.add_css_class("report-action-content")
        icon = Gtk.Image.new_from_icon_name(
            _STATUS_ICONS.get(status, "dialog-information-symbolic"))
        icon.set_pixel_size(14)
        icon.set_valign(Gtk.Align.START)
        box.append(icon)

        text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        text_box.set_hexpand(True)
        index = entry.get("index")
        name = str(entry.get("name") or "Action")
        title_text = (
            f"{int(index) + 1}. {name}" if isinstance(index, int) else name)
        title = Gtk.Label(label=title_text)
        title.set_xalign(0)
        title.set_ellipsize(Pango.EllipsizeMode.END)
        title.add_css_class("report-action-title")
        title.set_tooltip_text(title_text)
        text_box.append(title)

        subtitle = _action_subtitle(entry, status)
        if subtitle:
            label = Gtk.Label(label=subtitle)
            label.set_xalign(0)
            label.set_ellipsize(Pango.EllipsizeMode.END)
            label.add_css_class("report-action-subtitle")
            label.set_tooltip_text(subtitle)
            text_box.append(label)
        box.append(text_box)
        self.set_child(box)


def _action_subtitle(entry, status):
    parts = []
    if status == "failed":
        error = entry.get("error") or {}
        message = str(error.get("message") or "Failed")
        parts.append(f"Failed: {message}")
    elif status == "skipped":
        parts.append("Skipped")
    elif status == "stopped":
        parts.append("Stopped")
    elif status == "running":
        parts.append("Running")

    parts.append(format_duration(entry.get("duration", 0.0)))
    attempt = entry.get("attempt", 1)
    try:
        attempt = int(attempt or 1)
    except (TypeError, ValueError):
        attempt = 1
    if attempt > 1:
        parts.append(f"attempt {attempt}")
    retries = entry.get("retries") or []
    if retries:
        noun = "retry" if len(retries) == 1 else "retries"
        parts.append(f"{len(retries)} {noun}")
    if entry.get("from_journal"):
        parts.append("from journal")
    return " · ".join(part for part in parts if part)


class WindowReportMixin:
    def _debug_options_enabled(self):
        """Whether the application-wide debug UI is turned on."""
        return debug_options_enabled(
            getattr(self, "ui_preferences", None))

    def apply_debug_options(self, rebuild=True):
        """Show or hide breakpoints, stepping, and run reports everywhere."""
        enabled = self._debug_options_enabled()
        report_btn = getattr(self, "report_btn", None)
        if report_btn is not None:
            report_btn.set_visible(enabled)
        if not enabled:
            self._close_run_report()
            report = getattr(self, "run_report", None)
            if report is not None:
                report.disable()
            self.run_report = None
            breakpoints = getattr(self, "breakpoints", None)
            if breakpoints is not None:
                breakpoints.clear()
            controller = getattr(self, "debug_controller", None)
            if controller is not None:
                controller.disable()
            if getattr(self, "debug_paused_path", None) is not None:
                self._resume_from_debug()
            else:
                self._hide_debug_controls()
        if rebuild and hasattr(self, "rebuild_list_box"):
            self.rebuild_list_box()

    def _new_run_report(self):
        """Create the in-memory (and, for saved projects, durable) report."""
        if not self._debug_options_enabled():
            return None
        path = getattr(self, "state_file_path", None)
        name = getattr(self, "project_name", "")
        if callable(name):
            try:
                name = name()
            except Exception:
                name = ""
        if not name and path:
            name = os.path.basename(path).removesuffix(".webstudio")
        try:
            return RunReport(
                path or "", name, self._project_hash(),
                getattr(self, "run_id", ""),
                len(getattr(self, "actions", []) or []),
                variables=snapshot_vars(
                    getattr(self, "runtime_variables", {})),
                durable=bool(path))
        except Exception as exc:
            print(f"Could not create the run report: {exc}")
            return None

    def _close_run_report(self):
        """Close the report dialog when the project changes."""
        dialog = getattr(self, "_report_dialog", None)
        if dialog is not None:
            try:
                dialog.destroy()
            except Exception:
                pass
        self._report_dialog = None

    def _capture_failure_artifacts(self, driver):
        """Opt-in failure screenshot/DOM capture for the current report."""
        report = getattr(self, "run_report", None)
        config = execution_config(self)
        if report is None or not config.get("failure_snapshots", False):
            return {}
        driver = driver or getattr(self, "active_driver", None)
        if driver is None:
            return {}
        return report.capture_failure(driver)

    def _finish_run_report(self, status, message="", error=None):
        report = getattr(self, "run_report", None)
        if report is None:
            return
        report.finish(
            status, message=message, error=error,
            variables=snapshot_vars(
                getattr(self, "runtime_variables", {})))

    def _run_report_fields(self):
        report = getattr(self, "run_report", None)
        if report is None:
            return "", 0.0, ""
        return (report.status, report.data.get("duration", 0.0),
                report.path or "")

    def on_show_run_report_clicked(self, button):
        if not self._debug_options_enabled():
            return
        report = getattr(self, "run_report", None)
        if report is None or not report.actions:
            report = load_latest_report(getattr(self, "state_file_path", None))
        if report is None:
            self.toast_overlay.add_toast(
                Adw.Toast.new("No run report is available yet."))
            return
        self._present_run_report_dialog(report)

    def _present_run_report_dialog(self, report):
        existing = getattr(self, "_report_dialog", None)
        if existing is not None:
            existing.present()
            return

        data = report.view_snapshot(0, REPORT_PAGE_SIZE)
        run_parent = getattr(self, "run_ui_parent", None)
        parent = run_parent() if callable(run_parent) else self
        dialog = Adw.Window(transient_for=parent, modal=True)
        close_on_escape(dialog)
        dialog.set_default_size(660, 660)
        dialog.set_title("Run Report")
        self._report_dialog = dialog

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        title = Adw.WindowTitle(
            title="Run Report",
            subtitle=str(data.get("project_name") or "This run"))
        header.set_title_widget(title)
        toolbar.add_top_bar(header)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        content.set_margin_top(14)
        content.set_margin_bottom(14)
        content.set_margin_start(18)
        content.set_margin_end(18)

        status = str(data.get("status") or "running")
        status_label = Gtk.Label(
            label=_STATUS_LABELS.get(status, status.title()))
        status_label.set_xalign(0)
        status_label.add_css_class(f"report-status-{status}")
        content.append(status_label)

        message = str(data.get("message") or "").strip()
        if message:
            summary = Gtk.Label(label=message)
            summary.set_xalign(0)
            summary.set_wrap(True)
            summary.add_css_class("report-summary")
            content.append(summary)

        content.append(self._report_stats(data))

        failure = data.get("failure")
        if isinstance(failure, dict):
            error = failure.get("error") or {}
            error_message = str(error.get("message") or "").strip()
            if error_message:
                error_label = Gtk.Label(
                    label=f"{error.get('code') or 'Error'}: {error_message}")
                error_label.set_xalign(0)
                error_label.set_wrap(True)
                error_label.add_css_class("report-error")
                content.append(error_label)

        actions = data.get("actions") or []
        total = int(data.get("action_total") or len(actions))
        actions_label = Gtk.Label(label=f"Actions ({total})")
        actions_label.set_xalign(0)
        actions_label.add_css_class("report-section-title")
        content.append(actions_label)

        list_box = Gtk.ListBox()
        list_box.set_selection_mode(Gtk.SelectionMode.NONE)
        list_box.add_css_class("boxed-list")
        list_box.add_css_class("report-actions")
        for entry in actions:
            if isinstance(entry, dict):
                list_box.append(ReportActionRow(entry))
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_child(list_box)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_vexpand(True)
        scrolled.add_css_class("report-scroll")
        content.append(scrolled)

        show_more = Gtk.Button(label="Show more actions")
        show_more.set_halign(Gtk.Align.CENTER)
        show_more.set_visible(len(actions) < total)
        loaded = [len(actions)]

        def load_more(_button):
            page = report.view_snapshot(loaded[0], REPORT_PAGE_SIZE)
            more = page.get("actions") or []
            for entry in more:
                if isinstance(entry, dict):
                    list_box.append(ReportActionRow(entry))
            loaded[0] += len(more)
            show_more.set_visible(loaded[0] < total)

        show_more.connect("clicked", load_more)
        content.append(show_more)

        content.append(self._report_buttons(dialog, report))
        toolbar.set_content(content)
        dialog.set_content(toolbar)

        def on_close(_dialog):
            self._report_dialog = None
            return False

        dialog.connect("close-request", on_close)
        dialog.present()

    def _report_stats(self, data):
        grid = Gtk.Grid()
        grid.set_column_spacing(18)
        grid.set_row_spacing(4)
        grid.add_css_class("report-stats")
        stats = [
            ("Duration", format_duration(data.get("duration", 0.0))),
            ("Actions", str(data.get("action_count", 0))),
            ("Completed", str(data.get("completed_count", 0))),
            ("Skipped", str(data.get("skipped_count", 0))),
            ("Retries", str(data.get("retry_count", 0))),
            ("Pauses", str(data.get("pause_count", 0))),
        ]
        for row, (label_text, value_text) in enumerate(stats):
            label = Gtk.Label(label=label_text)
            label.set_xalign(0)
            label.add_css_class("report-stat-label")
            value = Gtk.Label(label=value_text)
            value.set_xalign(0)
            value.add_css_class("report-stat-value")
            grid.attach(label, 0, row, 1, 1)
            grid.attach(value, 1, row, 1, 1)
        return grid

    def _report_buttons(self, dialog, report):
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.set_halign(Gtk.Align.END)
        box.set_margin_top(4)

        artifacts = report.data.get("artifacts") or {}
        for key, label in (("screenshot", "Open Screenshot"),
                           ("dom", "Open DOM Snapshot")):
            artifact = str(artifacts.get(key) or "")
            if not artifact or not os.path.exists(artifact):
                continue
            artifact_btn = Gtk.Button(label=label)
            artifact_btn.connect(
                "clicked", lambda _button, path=artifact:
                self._open_artifact(path))
            box.append(artifact_btn)

        folder = getattr(self, "state_file_path", None)
        if folder:
            open_btn = Gtk.Button(label="Open Project Folder")
            open_btn.connect("clicked", self._open_project_folder)
            box.append(open_btn)

        if self._can_resume_from_report():
            resume_btn = Gtk.Button(label="Resume")
            resume_btn.connect(
                "clicked", lambda _button: self._resume_from_report(dialog))
            box.append(resume_btn)

        if (getattr(self, "run_failed_pending", False)
                and getattr(self, "failed_run_index", None) is not None):
            retry_btn = Gtk.Button(label="Retry Failed Action")
            retry_btn.add_css_class("suggested-action")
            retry_btn.connect(
                "clicked", lambda _button: self._retry_from_report(dialog))
            box.append(retry_btn)

        close_btn = Gtk.Button(label="Close")
        close_btn.add_css_class("flat")
        close_btn.connect("clicked", lambda _button: dialog.destroy())
        box.append(close_btn)
        return box

    def _can_resume_from_report(self):
        if getattr(self, "is_running", False):
            return False
        enabled = getattr(self, "_journal_enabled", None)
        if enabled is not None and not enabled():
            return False
        path = getattr(self, "state_file_path", None)
        if not path:
            return False
        journal = load_journal(path)
        if journal is None or not journal.is_resumable():
            return False
        try:
            return journal.matches(self._project_hash())
        except Exception:
            return False

    def _resume_from_report(self, dialog):
        path = getattr(self, "state_file_path", None)
        journal = load_journal(path) if path else None
        if journal is None or not journal.is_resumable():
            self.toast_overlay.add_toast(
                Adw.Toast.new("There is no unfinished run to resume."))
            return
        if not journal.matches(self._project_hash()):
            self.toast_overlay.add_toast(Adw.Toast.new(
                "The project changed since this run, so it cannot be resumed."))
            return
        dialog.destroy()
        self._resume_journal(journal)

    def _retry_from_report(self, dialog):
        dialog.destroy()
        self.on_retry_failed_clicked(None)

    def _open_artifact(self, path):
        try:
            Gio.AppInfo.launch_default_for_uri(
                Gio.File.new_for_path(path).get_uri(), None)
        except Exception as exc:
            self.toast_overlay.add_toast(
                Adw.Toast.new(f"Could not open the report artifact: {exc}"))

    def _open_project_folder(self, button=None):
        path = getattr(self, "state_file_path", None)
        if not path:
            self.toast_overlay.add_toast(
                Adw.Toast.new("Save the project before opening its folder."))
            return
        folder = os.path.dirname(os.path.abspath(path))
        try:
            Gio.AppInfo.launch_default_for_uri(
                Gio.File.new_for_path(folder).get_uri(), None)
        except Exception as exc:
            self.toast_overlay.add_toast(
                Adw.Toast.new(f"Could not open the project folder: {exc}"))
