# -*- coding: utf-8 -*-
"""Headless run surface for the project manager.

The project manager runs browser projects headlessly using
:class:`webstudio.browser.headless.HeadlessWindow`, so it no longer borrows
the editor's browser panel.  While a project runs, the manager shows a live
run journal and a status bar.

The run itself happens on a worker thread (the built-in driver bridges back to
the GTK main loop through idle callbacks).  The main thread polls the run's
event queue with a ``GLib.timeout_add`` so the journal and status bar update
while the browser is working instead of only when the run ends.
"""

import copy
import time
import uuid

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw, GLib

from webstudio.actions.runtime.browser import start_driver
from webstudio.actions.runtime.errors import ControlFlow
from webstudio.actions.runtime.interpreter import (
    execute_actions, execute_skipped_action,
)
from webstudio.actions.runtime.vfs import cleanup_run
from webstudio.app.events import (
    ActionFailed, ActionFinished, ActionStarted, RunFailed, RunFinished,
    RunStarted, StatusUpdate, UserPrompt, VariablesUpdated,
)
from webstudio.app.run_outcome import (
    RUNNING, SUCCESS, outcome_for_failed_event,
    outcome_for_finished, should_auto_exit,
)
from webstudio.app.workers import start_daemon_thread
from webstudio.browser.config import normalize_project_config
from webstudio.browser.headless import HeadlessWindow
from webstudio.project import load_app_state
from webstudio.projects import library as project_library
from webstudio.settings.defaults import (
    DEFAULT_PROJECT_CONFIG, DEFAULT_VARIABLES,
)
from webstudio.settings.execution import strip_execution_settings
from webstudio.settings.storage import load_app_settings
from webstudio.ui.shell.errors import show_error_toast
from webstudio.ui.shell.status_bar import (
    build_run_status_bar, clear_status_bar_outcome, set_status_bar_outcome,
)


RUN_POLL_MS = 60

_PROJECT_PLAY_ICON = "media-playback-start-symbolic"
_PROJECT_PLAY_TOOLTIP = "Run this project in the browser panel"
_PROJECT_SUCCESS_ICON = "object-select-symbolic"
_PROJECT_SUCCESS_TOOLTIP = "Last run succeeded — run again"

_JOURNAL_ICONS = {
    "running": "media-playback-start-symbolic",
    "success": "object-select-symbolic",
    "failed": "dialog-error-symbolic",
    "stopped": "media-playback-stop-symbolic",
}


class ProjectRunHostMixin:
    """The project manager's headless run surface.

    When a project is played from the manager, it runs headlessly using a
    hidden WebKit browser.  The manager shows a live run journal and status
    bar while it executes.
    """

    # -- layout ----------------------------------------------------------- #

    def _build_run_header(self, header_bar):
        self.header_bar = header_bar
        self.run_back_btn = Gtk.Button(label="Projects")
        self.run_back_btn.set_icon_name("go-previous-symbolic")
        self.run_back_btn.set_tooltip_text("Return to the project list")
        self.run_back_btn.add_css_class("flat")
        self.run_back_btn.set_visible(False)
        self.run_back_btn.connect(
            "clicked", lambda _button: self._leave_run_mode())
        header_bar.pack_start(self.run_back_btn)

        self.title_widget = Adw.WindowTitle(
            title=getattr(self, "_base_title", "Manage Projects"))
        header_bar.set_title_widget(self.title_widget)

    def _build_project_content(self):
        # The project manager is a single column: the project list.  No
        # browser panel is shown here; projects run headlessly.  The bottom
        # stack is appended by ``__init__`` once the Create/Open buttons and
        # the run bar exist.
        self.project_toolbar = Adw.ToolbarView()
        self.project_toolbar.set_content(self._build_body())
        # The project list owns the window's spare height; the bottom bar
        # stays compact instead of stretching its buttons.
        self.project_toolbar.set_vexpand(True)

        self.manager_body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.manager_body.set_hexpand(True)
        self.manager_body.set_vexpand(True)
        self.manager_body.append(self.project_toolbar)
        return self.manager_body

    def _build_bottom_stack(self):
        """Build the Create/Open ↔ live-run switcher.

        The run child starts as an empty box; ``_build_run_bottom`` fills it
        in place the first time a project is played.  Creating a replacement
        box here would leave the stack pointing at an empty widget.
        """
        self.bottom_stack = Gtk.Stack()
        self.bottom_stack.set_transition_type(
            Gtk.StackTransitionType.CROSSFADE)
        self.bottom_stack.set_transition_duration(150)
        self.bottom_stack.set_vhomogeneous(False)
        self.bottom_stack.set_vexpand(False)
        self.bottom_stack.add_named(self.build_bottom_bar(), "projects")

        self.run_bottom = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.run_bottom.set_hexpand(True)
        self.run_bottom.set_vexpand(True)
        self.bottom_stack.add_named(self.run_bottom, "run")
        self.bottom_stack.set_visible_child_name("projects")
        return self.bottom_stack

    def _build_run_bottom(self):
        """Populate the existing run child with the journal and status bar.

        This must append to ``self.run_bottom`` (already owned by the stack),
        never replace it.
        """
        run_bottom = getattr(self, "run_bottom", None)
        if run_bottom is None:
            run_bottom = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            run_bottom.set_hexpand(True)
            run_bottom.set_vexpand(True)
            self.run_bottom = run_bottom

        # Rebuilding is safe: drop any previous children first.
        while (child := run_bottom.get_first_child()) is not None:
            run_bottom.remove(child)

        # Run journal (the only content while a project runs).
        self.journal_panel = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.journal_panel.add_css_class("journal-panel")
        self.journal_panel.set_hexpand(True)
        self.journal_panel.set_vexpand(True)

        journal_header = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        journal_header.set_margin_top(8)
        journal_header.set_margin_start(12)
        journal_header.set_margin_end(12)
        self.journal_title_label = Gtk.Label(label="Run Journal")
        self.journal_title_label.add_css_class("journal-title")
        self.journal_title_label.set_halign(Gtk.Align.START)
        journal_header.append(self.journal_title_label)
        self.journal_status_label = Gtk.Label(label="Idle")
        self.journal_status_label.add_css_class("journal-status")
        self.journal_status_label.add_css_class("dim-label")
        self.journal_status_label.set_halign(Gtk.Align.END)
        self.journal_status_label.set_hexpand(True)
        journal_header.append(self.journal_status_label)
        self.journal_panel.append(journal_header)

        self.journal_timeline = Gtk.ListBox()
        self.journal_timeline.set_selection_mode(Gtk.SelectionMode.NONE)
        self.journal_timeline.add_css_class("boxed-list")
        self.journal_timeline.add_css_class("journal-timeline")
        self.journal_timeline.set_margin_top(2)
        self.journal_timeline.set_margin_bottom(8)
        self.journal_timeline.set_margin_start(12)
        self.journal_timeline.set_margin_end(12)

        self.journal_scrolled = Gtk.ScrolledWindow()
        self.journal_scrolled.set_child(self.journal_timeline)
        self.journal_scrolled.set_policy(
            Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.journal_scrolled.set_size_request(-1, 220)
        self.journal_scrolled.add_css_class("journal-scroll")
        self.journal_panel.append(self.journal_scrolled)

        # Collapsed by default: the whole journal (header included) is hidden
        # so only the status bar remains until the user expands it.
        self.journal_panel.set_visible(False)
        run_bottom.append(self.journal_panel)

        # Status bar: the exact shared builder the editor uses, minus the
        # command/history/report/debug controls that only the editor owns.
        # The manager therefore cannot drift from the editor's run controls.
        status_bar = build_run_status_bar(
            self, include_commands=False, include_report=False,
            include_history=False, include_debug=False)
        status_bar.set_valign(Gtk.Align.CENTER)
        self.expand_journal_btn.set_icon_name("go-up-symbolic")
        self.expand_journal_btn.set_tooltip_text("Expand Journal")
        run_bottom.append(status_bar)

    # -- run lifecycle ---------------------------------------------------- #

    def _enter_run_mode(self, project_name, loaded_state=None):
        """Run the project headlessly and show the live run journal.

        The project manager may already have loaded the project to check that
        it has actions; pass that state so opening the run does not read the
        archive a second time.
        """
        if getattr(self, "_run_active", False):
            return False
        main = self.parent_window
        if main is None:
            show_error_toast(
                self, "The editor is still starting. Try again in a moment.")
            return False

        if loaded_state is None:
            try:
                actions, project_vars, config, _locked, _chat = load_app_state(
                    self._current_project_path,
                    DEFAULT_VARIABLES, DEFAULT_PROJECT_CONFIG)
            except Exception as exc:
                show_error_toast(self, f"Could not read the project: {exc}")
                return False
        else:
            actions, project_vars, config, _chat = loaded_state
        if not actions:
            show_error_toast(self, f"'{project_name}' has no actions to run.")
            return False

        if not getattr(self, "_run_bottom_built", False):
            self._build_run_bottom()
            self._run_bottom_built = True

        self._run_active = True
        self._run_in_progress = True
        self._run_exit_after = False
        self._close_after_run = False
        self._run_failed_pending = False
        self._failed_index = None
        self._failed_snapshot = None
        self._failed_error = None
        self._run_deadline = None

        self.title_widget.set_title(str(project_name or "Project"))
        self.run_back_btn.set_visible(True)
        self.run_back_btn.set_sensitive(True)
        self.status_label.set_text("Starting automation…")
        set_status_bar_outcome(
            getattr(self, "status_bar_box", None), RUNNING)
        outcomes = getattr(self, "_last_run_outcomes", None)
        if outcomes is None:
            outcomes = self._last_run_outcomes = {}
        if self._current_project_path:
            outcomes.pop(self._current_project_path, None)
            self._clear_project_run_badge(self._current_project_path)
        self._clear_journal()
        self._set_journal_status("running", "Running")
        self._set_running_controls(True)
        # Each new run starts with the journal collapsed.
        self.journal_panel.set_visible(False)
        self.expand_journal_btn.set_icon_name("go-up-symbolic")
        self.expand_journal_btn.set_tooltip_text("Expand Journal")
        self._mark_running_project(self._current_project_path)
        self.bottom_stack.set_visible_child_name("run")

        # Normalize the project config for the headless browser.  Execution
        # settings are application-wide, so read them from Preferences.
        config = normalize_project_config(strip_execution_settings(config))
        execution = load_app_settings()
        try:
            timeout = int(execution.get("run_timeout", 0) or 0)
        except (TypeError, ValueError):
            timeout = 0
        self._run_deadline = (
            time.monotonic() + timeout if timeout > 0 else None)

        headless = HeadlessWindow()
        headless.webdriver_config = config
        headless.default_webdriver_config = execution
        headless.run_id = uuid.uuid4().hex
        headless.is_running = True

        self._headless_window = headless
        self._headless_actions = actions
        self._headless_vars = dict(project_vars)

        # Create the hidden tab before the worker asks the driver to attach to
        # the browser (both happen on the GTK main thread).
        headless.start()

        self._run_poll_id = GLib.timeout_add(
            RUN_POLL_MS, self._process_run_events)
        # The actual run happens off the main thread; start it on idle so the
        # run surface paints first.
        GLib.idle_add(self._start_run_worker)
        return True

    def _start_run_worker(self):
        headless = getattr(self, "_headless_window", None)
        if headless is None:
            return False
        start_daemon_thread(
            self._run_worker, headless,
            self._headless_actions, self._headless_vars,
            headless.run_id, name="project-run")
        return False

    def _run_worker(self, headless, actions, runtime_vars, run_id,
                    start_index=0, reuse_driver=False, skip_index=None,
                    skip_error=None):
        """Execute (or resume) the project off the GTK main thread."""
        driver = (getattr(headless, "active_driver", None)
                  if reuse_driver else None)
        error = None
        failed = False
        stopped = False
        failed_index = None
        failed_snapshot = None
        failed_action = None
        message = "Automation workflow executed successfully!"

        if start_index == 0 and skip_index is None:
            headless.enqueue_event(RunStarted(
                run_id=run_id, action_count=len(actions),
                started_at=time.time()))
        try:
            driver = start_driver(headless, driver)
            if skip_index is not None:
                driver, start_index = execute_skipped_action(
                    headless, actions, skip_index, runtime_vars, driver,
                    skip_error, run_id=run_id)
            driver, flow = execute_actions(
                headless, actions, runtime_vars, driver=driver,
                start_index=start_index, run_id=run_id, cleanup=True,
                track_recovery=True,
                run_deadline=getattr(self, "_run_deadline", None))
            if flow is not None and flow.kind is ControlFlow.STOP:
                stopped = True
                message = "Automation stopped."
        except Exception as exc:  # noqa: BLE001 - surfaced in the status bar
            if getattr(headless, "stop_requested", False):
                # A browser operation interrupted by Stop raises here; it is
                # a requested stop, not a workflow failure.
                stopped = True
                message = "Automation stopped."
            else:
                error = exc
                failed = True
                failed_index = getattr(exc, "top_index", None)
                failed_snapshot = getattr(exc, "pre_snapshot", None)
                if (failed_index is not None
                        and 0 <= failed_index < len(actions)):
                    failed_action = actions[failed_index]
                message = f"Execution failed: {exc}"
        finally:
            headless.is_running = False
            # Recovery needs the browser and the run folder to stay alive.
            recoverable = (failed and failed_index is not None
                           and failed_snapshot is not None)
            if recoverable:
                headless.enqueue_event(RunFailed(
                    message=message, failed_index=failed_index,
                    failed_action=failed_action, snapshot=failed_snapshot,
                    error=error))
            else:
                try:
                    headless.stop()
                except Exception:
                    pass
                try:
                    cleanup_run(run_id)
                except Exception:
                    pass
                if stopped:
                    status = "stopped"
                elif failed:
                    status = "failed"
                else:
                    status = "success"
                headless.enqueue_event(RunFinished(
                    message=message, stopped=stopped, run_id=run_id,
                    status=status, error=error))

    def _process_run_events(self):
        """Drain worker events on the GTK main thread."""
        headless = getattr(self, "_headless_window", None)
        if headless is None:
            self._run_poll_id = None
            return False

        for event in headless.drain_events():
            self._handle_run_event(event)

        if getattr(headless, "is_running", False):
            return True

        # The worker has finished (or was stopped).  Stop polling and either
        # show Retry/Skip, leave run mode, or show the finished state.
        self._run_poll_id = None
        self._run_in_progress = False
        if getattr(self, "_run_failed_pending", False):
            self._show_recovery_controls()
            return False
        self._set_running_controls(False)
        if getattr(self, "_run_exit_after", False):
            close_after = bool(getattr(self, "_close_after_run", False))
            self._restore_run_mode()
            if close_after:
                GLib.idle_add(self.close)
        return False

    # -- event handling --------------------------------------------------- #

    def _handle_run_event(self, event):
        """Apply one run event to the journal and status bar."""
        if isinstance(event, RunStarted):
            self.status_label.set_text("Running automation…")
            set_status_bar_outcome(
                getattr(self, "status_bar_box", None), RUNNING)
            self._set_journal_status("running", "Running")
            count = event.action_count
            self._append_journal(
                f"Run started · {count} action{'' if count == 1 else 's'}",
                "running")
        elif isinstance(event, ActionStarted):
            name = (event.action or {}).get("name", "action")
            self.status_label.set_text(f"Running: {name}")
            self._set_journal_status("running", f"Running · {name}")
        elif isinstance(event, ActionFinished):
            name = (event.action or {}).get("name", "action")
            self.status_label.set_text(f"{name} — {event.status}")
            self._append_journal(f"{name} — {event.status}", "success")
        elif isinstance(event, ActionFailed):
            name = (event.action or {}).get("name", "action")
            message = str(event.error or "failed")
            self.status_label.set_text(f"{name} failed: {message}")
            self._append_journal(f"{name} failed: {message}", "failed")
            self._set_journal_status("failed", "Failed")
        elif isinstance(event, RunFailed):
            message = str(event.message or "Execution failed")
            set_status_bar_outcome(
                getattr(self, "status_bar_box", None),
                outcome_for_failed_event(error=event.error))
            self._run_failed_pending = bool(
                event.failed_index is not None
                and event.snapshot is not None)
            self._failed_index = event.failed_index
            self._failed_snapshot = event.snapshot
            self._failed_error = event.error
            self.status_label.set_text(message)
            self._append_journal(message, "failed")
            self._set_journal_status("failed", "Failed")
            self._clear_running_project()
        elif isinstance(event, RunFinished):
            message = str(event.message or "Run finished")
            outcome = outcome_for_finished(
                stopped=event.stopped, error=event.error,
                status=event.status)
            set_status_bar_outcome(
                getattr(self, "status_bar_box", None), outcome)
            self.status_label.set_text(message)
            self._run_failed_pending = False
            self._failed_index = None
            self._failed_snapshot = None
            self._failed_error = None
            self._clear_running_project()
            self._append_journal(message, outcome)
            self._set_journal_status(outcome, outcome.capitalize())
            if outcome == SUCCESS:
                path = getattr(self, "_current_project_path", None)
                if path:
                    outcomes = getattr(self, "_last_run_outcomes", None)
                    if outcomes is None:
                        outcomes = self._last_run_outcomes = {}
                    outcomes[path] = SUCCESS
                    self._apply_project_run_badge(path, SUCCESS)
                if should_auto_exit(
                        outcome,
                        close_after=getattr(self, "_close_after_run", False)) \
                        and not getattr(self, "_run_exit_after", False):
                    GLib.idle_add(self._restore_run_mode)
        elif isinstance(event, StatusUpdate):
            first_line = event.text.splitlines()[0] if event.text else ""
            if first_line:
                self.status_label.set_text(first_line)
        elif isinstance(event, UserPrompt):
            from webstudio.actions.ui.user_prompt import UserPromptDialog

            UserPromptDialog(
                parent=self,
                prompt_title=event.title,
                prompt_message=event.message,
                on_submitted=event.callback,
            ).present()
        elif isinstance(event, VariablesUpdated):
            # Headless runs do not show a variable list, but consuming the
            # event keeps the queue small.
            pass

    # -- journal ---------------------------------------------------------- #

    def _append_journal(self, text, status="running"):
        timeline = getattr(self, "journal_timeline", None)
        if timeline is None:
            return
        row = Gtk.ListBoxRow()
        row.set_activatable(False)
        row.set_selectable(False)
        row.add_css_class("journal-status-row")
        row.add_css_class(f"journal-status-{status}")

        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.add_css_class("journal-status-content")
        icon = Gtk.Image.new_from_icon_name(
            _JOURNAL_ICONS.get(status, "media-record-symbolic"))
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
        timeline.append(row)

        scrolled = getattr(self, "journal_scrolled", None)
        if scrolled is not None:
            def _scroll_bottom():
                adj = scrolled.get_vadjustment()
                if adj is not None:
                    adj.set_value(adj.get_upper())
                return False
            GLib.idle_add(_scroll_bottom)

    def _clear_journal(self):
        timeline = getattr(self, "journal_timeline", None)
        if timeline is None:
            return
        while (child := timeline.get_first_child()) is not None:
            timeline.remove(child)

    def _set_journal_status(self, status, text):
        label = getattr(self, "journal_status_label", None)
        if label is None:
            return
        for name in ("running", "success", "failed", "stopped"):
            label.remove_css_class(f"journal-status-{name}")
        label.add_css_class(f"journal-status-{status}")
        label.set_text(text)

    # -- controls --------------------------------------------------------- #

    def _set_running_controls(self, running):
        self._hide_recovery_controls()
        if running:
            self.play_btn.set_visible(True)
            self.play_btn.set_label("Stop Automation")
            self.play_btn.set_icon_name("media-playback-stop-symbolic")
            self.play_btn.set_tooltip_text("Stop the running automation")
            self.play_btn.remove_css_class("suggested-action")
            self.play_btn.add_css_class("destructive-action")
            self.play_btn.set_sensitive(True)
            self.pause_btn.set_visible(True)
            self.pause_btn.set_sensitive(True)
            self.pause_btn.set_icon_name(
                "media-playback-pause-symbolic")
            self.play_again_btn.set_visible(False)
        else:
            self.play_btn.set_visible(True)
            self.play_btn.set_label("Back to Projects")
            self.play_btn.set_icon_name("go-previous-symbolic")
            self.play_btn.set_tooltip_text("Return to the project list")
            self.play_btn.remove_css_class("destructive-action")
            self.play_btn.add_css_class("suggested-action")
            self.play_btn.set_sensitive(True)
            self.pause_btn.set_visible(False)
            self.pause_btn.set_sensitive(False)
            self.play_again_btn.set_visible(True)
            self.play_again_btn.set_sensitive(True)

    def _show_recovery_controls(self):
        """A failed run waits for Retry or Skip, but Stop stays available."""
        # Keep the red Stop Automation button: the user can still abandon the
        # failed run instead of choosing Retry or Skip.
        self.play_btn.set_visible(True)
        self.play_btn.set_sensitive(True)
        self.play_btn.set_label("Stop Automation")
        self.play_btn.set_icon_name("media-playback-stop-symbolic")
        self.play_btn.set_tooltip_text(
            "Stop the failed run and return to projects")
        self.play_btn.remove_css_class("suggested-action")
        self.play_btn.add_css_class("destructive-action")
        self.pause_btn.set_visible(False)
        self.pause_btn.set_sensitive(False)
        self.play_again_btn.set_visible(False)
        recovery = getattr(self, "recovery_box", None)
        if recovery is not None:
            recovery.set_visible(True)
            for button in (getattr(self, "retry_failed_btn", None),
                           getattr(self, "skip_failed_btn", None)):
                if button is not None:
                    button.set_sensitive(True)

    def _hide_recovery_controls(self):
        recovery = getattr(self, "recovery_box", None)
        if recovery is not None:
            recovery.set_visible(False)

    def on_retry_failed_clicked(self, _button=None):
        """Retry the action that failed, keeping the browser session."""
        self._begin_recovery(retry=True)

    def on_skip_failed_clicked(self, _button=None):
        """Skip the failed action and continue the run."""
        self._begin_recovery(retry=False)

    def _begin_recovery(self, retry):
        headless = getattr(self, "_headless_window", None)
        index = getattr(self, "_failed_index", None)
        snapshot = getattr(self, "_failed_snapshot", None)
        if headless is None or index is None or snapshot is None:
            return

        error = getattr(self, "_failed_error", None)
        self._run_failed_pending = False
        self._failed_index = None
        self._failed_snapshot = None
        self._failed_error = None
        self._hide_recovery_controls()

        self._run_in_progress = True
        headless.is_running = True
        headless.stop_requested = False
        with headless.pause_cond:
            headless.is_paused = False
            headless.pause_cond.notify_all()

        self._set_running_controls(True)
        self.status_label.set_text("Resuming automation…")
        set_status_bar_outcome(
            getattr(self, "status_bar_box", None), RUNNING)
        self._set_journal_status("running", "Running")
        self._append_journal(
            "Retrying the failed action" if retry
            else "Skipping the failed action", "running")
        self._mark_running_project(self._current_project_path)

        start_index = index if retry else index + 1
        runtime_vars = copy.deepcopy(snapshot)
        self._run_poll_id = GLib.timeout_add(
            RUN_POLL_MS, self._process_run_events)
        start_daemon_thread(
            self._run_worker, headless, self._headless_actions, runtime_vars,
            headless.run_id, start_index, True,
            None if retry else index, None if retry else error,
            name="project-run-recovery")

    def on_play_stop_clicked(self, _button=None):
        """Start, stop, or leave the headless run."""
        if not getattr(self, "_run_active", False):
            if not getattr(self, "_current_project_path", None):
                return
            self._enter_run_mode(project_library.project_name(
                self._current_project_path))
        elif getattr(self, "_run_in_progress", False):
            self._request_stop()
        else:
            self._leave_run_mode()

    def _request_stop(self):
        headless = getattr(self, "_headless_window", None)
        if headless is None:
            return
        headless.stop_requested = True
        with headless.pause_cond:
            headless.is_paused = False
            headless.pause_cond.notify_all()
        self.status_label.set_text("Stopping automation…")
        self.play_btn.set_sensitive(False)
        self.pause_btn.set_sensitive(False)

    def on_pause_clicked(self, _button=None):
        """Pause or resume the run between actions."""
        headless = getattr(self, "_headless_window", None)
        if headless is None or not getattr(self, "_run_in_progress", False):
            return
        with headless.pause_cond:
            headless.is_paused = not headless.is_paused
            if not headless.is_paused:
                headless.pause_cond.notify_all()
            paused = headless.is_paused
        if paused:
            self.pause_btn.set_icon_name(
                "media-playback-start-symbolic")
            self.status_label.set_text("Paused")
            self._set_journal_status("running", "Paused")
        else:
            self.pause_btn.set_icon_name("media-playback-pause-symbolic")
            self.status_label.set_text("Resumed")
            self._set_journal_status("running", "Running")

    def on_play_again_clicked(self, _button=None):
        """Restart the same project run."""
        path = getattr(self, "_current_project_path", None)
        if not path or getattr(self, "_run_in_progress", False):
            return
        self._teardown_run()
        self._enter_run_mode(project_library.project_name(path))

    def on_expand_journal_clicked(self, _button=None):
        """Toggle the whole run journal, header included."""
        panel = getattr(self, "journal_panel", None)
        button = getattr(self, "expand_journal_btn", None)
        if panel is None or button is None:
            return
        visible = not panel.get_visible()
        panel.set_visible(visible)
        if visible:
            # Match the editor: expanding opens upward, collapsing closes
            # downward.
            button.set_icon_name("go-down-symbolic")
            button.set_tooltip_text("Collapse Journal")
        else:
            button.set_icon_name("go-up-symbolic")
            button.set_tooltip_text("Expand Journal")

    # -- leaving run mode -------------------------------------------------- #

    def _teardown_run(self):
        """Stop the browser, stop polling and reset run flags."""
        headless = getattr(self, "_headless_window", None)
        run_id = ""
        if headless is not None:
            run_id = getattr(headless, "run_id", "") or ""
            try:
                headless.stop()
            except Exception:
                pass
            # ``stop`` can run on the worker thread; close the hidden tabs
            # here, on the GTK main thread, so the temporary profile's files
            # cannot be recreated by a live WebKit view after the run ends.
            reset_incognito = getattr(
                headless, "reset_incognito_session", None)
            if callable(reset_incognito):
                try:
                    reset_incognito()
                except Exception as exc:
                    print(f"Could not reset the Incognito session: {exc}")
            self._headless_window = None
        if run_id:
            try:
                cleanup_run(run_id)
            except Exception:
                pass

        poll_id = getattr(self, "_run_poll_id", None)
        if poll_id is not None:
            try:
                GLib.source_remove(poll_id)
            except Exception:
                pass
            self._run_poll_id = None

        self._run_active = False
        self._run_in_progress = False
        self._run_exit_after = False
        self._close_after_run = False
        self._run_failed_pending = False
        self._failed_index = None
        self._failed_snapshot = None
        self._failed_error = None
        self._clear_running_project()

    def _restore_run_mode(self):
        """Return to the project list, stopping the headless run."""
        self._teardown_run()

        self.bottom_stack.set_visible_child_name("projects")
        self.run_back_btn.set_visible(False)
        self.run_back_btn.set_sensitive(True)
        self.title_widget.set_title(
            getattr(self, "_base_title", "Manage Projects"))
        self._clear_running_project()
        path = getattr(self, "_current_project_path", None)
        outcomes = getattr(self, "_last_run_outcomes", None) or {}
        self._apply_project_run_badge(path, outcomes.get(path))
        clear_status_bar_outcome(getattr(self, "status_bar_box", None))

    def _mark_running_project(self, path):
        """Pulse the row of the project that is currently running."""
        list_box = getattr(self, "list_box", None)
        if list_box is None:
            return
        for row in list_box:
            if path and getattr(row, "_ws_project_path", None) == path:
                row.add_css_class("running-action")
            else:
                row.remove_css_class("running-action")

    def _clear_running_project(self):
        list_box = getattr(self, "list_box", None)
        if list_box is None:
            return
        for row in list_box:
            row.remove_css_class("running-action")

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

    def _apply_project_run_badge(self, path, outcome):
        """Show a success marker on one project's play button.

        The journal and status bar already record the outcome; this marker
        makes the result visible again after the run surface returns to the
        project list.  Only a success changes the button.
        """
        row = self._project_row(path)
        if row is None:
            return
        button = getattr(row, "_ws_play_button", None)
        if button is None:
            return
        if outcome == SUCCESS:
            button.set_icon_name(_PROJECT_SUCCESS_ICON)
            button.add_css_class("run-success")
            tooltip = _PROJECT_SUCCESS_TOOLTIP
        else:
            button.set_icon_name(_PROJECT_PLAY_ICON)
            button.remove_css_class("run-success")
            tooltip = _PROJECT_PLAY_TOOLTIP
        button.set_tooltip_text(tooltip)
        try:
            button.update_property(
                [Gtk.AccessibleProperty.LABEL], [tooltip])
        except Exception:
            pass

    def _clear_project_run_badge(self, path):
        self._apply_project_run_badge(path, None)

    def on_toggle_browser_panel(self, _button=None):
        """No browser panel in the manager; kept for API compatibility."""
        pass

    def _leave_run_mode(self, close_after=False):
        """Return to the project list, stopping the headless run."""
        if not getattr(self, "_run_active", False):
            if close_after:
                GLib.idle_add(self.close)
            return
        if getattr(self, "_run_in_progress", False):
            # Let the worker unwind; the poller restores the list afterwards.
            self._run_exit_after = True
            if close_after:
                self._close_after_run = True
            self._request_stop()
            return
        self._restore_run_mode()
        if close_after:
            GLib.idle_add(self.close)

    def run_close_is_pending(self):
        """True while the manager still owns a headless run."""
        return bool(getattr(self, "_run_active", False))

    def _on_run_close_request(self, window):
        """Stop a running project before the manager closes."""
        if not getattr(self, "_run_active", False):
            return False
        self._leave_run_mode(close_after=True)
        return True
