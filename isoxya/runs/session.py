# -*- coding: utf-8 -*-
"""One run of one project, with no widgets.

A :class:`RunSession` owns everything a headless run needs: the hidden
browser, the variables, the journal lines, the status text, and the recovery
state of a failed run.  The project manager shows it; nothing in here knows
about a window, so it can be tested without a display and started by something
other than a button.

The run itself happens on a worker thread.  The main thread calls
:meth:`tick` regularly to apply the events the worker queued.
"""

import copy
import time
import uuid

from isoxya.actions.runtime.browser import start_driver
from isoxya.actions.runtime.errors import ControlFlow
from isoxya.actions.runtime.interpreter import (
    execute_actions, execute_skipped_action,
)
from isoxya.actions.runtime.vfs import cleanup_run
from isoxya.app.events import (
    ActionFailed, ActionFinished, ActionStarted, RunFailed, RunFinished,
    RunStarted, StatusUpdate, UserPrompt,
)
from isoxya.app.run_outcome import (
    RUNNING, outcome_for_failed_event, outcome_for_finished,
)
from isoxya.app.helpers import start_daemon_thread
from isoxya.browser.profiles.names import (
    DEFAULT_PROFILE, is_incognito, sanitize_profile_name,
)
from isoxya.runs.retry import retry_budget
from isoxya.settings.failure import (
    FAILURE_ASK, FAILURE_END, FAILURE_RETRY, FAILURE_SKIP, failure_behavior,
    failure_wait,
)

# What the run is doing, for lists and notifications.
PHASE_STARTING = "starting"
PHASE_RUNNING = "running"
PHASE_PAUSED = "paused"
PHASE_STOPPING = "stopping"
PHASE_NEEDS_ATTENTION = "needs_attention"

# What to do about a failed run, once the worker has stopped.
AFTER_FAILURE_ASK = "ask"
AFTER_FAILURE_END = "end"
AFTER_FAILURE_SKIP = "skip"
AFTER_FAILURE_RETRY = "retry"


def default_headless_factory():
    """A hidden WebKit browser.  Imported late so this module needs no GTK."""
    from isoxya.browser.headless import HeadlessWindow
    return HeadlessWindow()


class RunSession:
    """The state and the worker of one headless project run."""

    def __init__(self, project_path, project_name, actions, variables,
                 config, subflows=None, deadline=None,
                 headless_factory=None, run_id=None,
                 execution_settings=None):
        self.project_path = project_path
        self.project_name = str(project_name or "Project")
        # What started the run when the user did not ("a schedule"); empty for
        # a run started by hand.
        self.trigger = ""
        self.actions = actions
        self.variables = dict(variables or {})
        self.config = config
        self.subflows = subflows if subflows is not None else []
        self.deadline = deadline
        # Application-wide execution settings, as Preferences holds them.
        self.execution_settings = execution_settings
        self.run_id = run_id or uuid.uuid4().hex
        self._headless_factory = headless_factory or default_headless_factory
        self.headless = None

        self.started_at = None
        self.finished_at = None
        # Wall-clock finish time for the timestamp the project card keeps.
        self.finished_at_wall = None
        # True while a worker thread is executing; False while the run waits
        # for a decision, and once it is over.
        self.in_progress = False
        self.torn_down = False
        # ``None`` until the run is over, then success, failed or stopped.
        self.outcome = None
        # The latest outcome to paint on the status bar.
        self.display_outcome = RUNNING

        self.failed_pending = False
        self.failed_index = None
        self.failed_snapshot = None
        self.failed_error = None
        self.failed_timed_out = False
        self.retry_budget = retry_budget(config)
        # True between a failure and the automatic whole-run restart.  It
        # keeps the failed attempt from looking like a failed run to notices.
        self.auto_retry_pending = False
        # When the run began waiting for a decision (``time.monotonic``).
        self.waiting_since = None
        # Other runs that were using this run's browser profile when it began.
        self.shared_profile_with = []

        self.status_text = "Starting automation…"
        self.journal_status = ("running", "Running")
        self.entries = []
        self.on_event = None
        # Whether the user asked this run to stop.
        self.stop_asked = False
        # The action being executed now, for a one-line status.
        self.current_action = ""
        # A question the run is waiting to have answered, if any.
        self.pending_prompt = None

    # -- state ------------------------------------------------------------ #
    @property
    def active(self):
        """Whether the run still holds a browser: running or waiting."""
        return not self.torn_down and self.outcome is None

    @property
    def phase(self):
        """A short word for what the run is doing now, or its outcome."""
        if self.outcome is not None:
            return self.outcome
        if self.failed_pending and not self.in_progress:
            if self.auto_retry_pending:
                return PHASE_RUNNING
            return PHASE_NEEDS_ATTENTION
        headless = self.headless
        # Only the user's Stop counts: the worker's own cleanup sets the
        # browser's flag too, at the end of every run.
        if self.stop_asked:
            return PHASE_STOPPING
        if headless is not None and getattr(headless, "is_paused", False):
            return PHASE_PAUSED
        if self.started_at is None:
            return PHASE_STARTING
        return PHASE_RUNNING

    @property
    def profile(self):
        """The browser profile the project asks for."""
        config = self.config if isinstance(self.config, dict) else {}
        return sanitize_profile_name(
            config.get("builtin_profile") or DEFAULT_PROFILE)

    @property
    def profile_is_shared(self):
        """Whether another run using the same profile shares its cookies and
        logins.  Incognito never is: every run gets its own session."""
        return not is_incognito(self.profile)

    def decision_wait(self):
        """Seconds this run may wait for Retry or Skip; 0 is for ever."""
        return failure_wait(self.config)

    def decision_time_left(self, now=None):
        """Seconds left to decide, or ``None`` when there is no limit or the
        run is not waiting."""
        limit = self.decision_wait()
        if (not limit or not self.failed_pending or self.in_progress
                or self.waiting_since is None):
            return None
        now = time.monotonic() if now is None else now
        return max(0.0, limit - (now - self.waiting_since))

    def decision_expired(self, now=None):
        left = self.decision_time_left(now)
        return left is not None and left <= 0

    def elapsed(self, now=None):
        """Seconds since the run started, frozen once it is over."""
        if self.started_at is None:
            return 0.0
        end = self.finished_at if self.finished_at is not None else (
            time.monotonic() if now is None else now)
        return max(0.0, end - self.started_at)

    # -- starting --------------------------------------------------------- #
    def prepare(self):
        """Create the hidden browser.  Call on the GTK main thread, before
        :meth:`launch`, so the first tab exists when the worker attaches."""
        headless = self._headless_factory()
        headless.webdriver_config = self.config
        apply_resolution = getattr(
            headless, "apply_project_resolution", None)
        if callable(apply_resolution):
            apply_resolution(self.config)
        if self.execution_settings is not None:
            headless.default_webdriver_config = self.execution_settings
        headless.run_id = self.run_id
        # An Incognito profile is this run's own: ending another run must not
        # wipe it, and it must not see another's pages.
        headless.incognito_scope = self.run_id
        headless.is_running = True
        headless.subflows = self.subflows
        self.headless = headless
        self.in_progress = True
        headless.start()
        return headless

    def launch(self):
        """Start the worker thread.  Safe to call from an idle callback."""
        if self.headless is None or self.torn_down:
            return False
        start_daemon_thread(
            self._worker, self.actions, self.variables, name="project-run")
        return False

    def _worker(self, actions, runtime_vars, start_index=0,
                reuse_driver=False, skip_index=None, skip_error=None):
        """Execute (or resume) the project off the GTK main thread."""
        headless = self.headless
        run_id = self.run_id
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
            self.started_at = time.monotonic()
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
                track_recovery=True, run_deadline=self.deadline)
            # An action that notices Stop unwinds quietly, so the run comes
            # back as if it had finished; it did not.
            if ((flow is not None and flow.kind is ControlFlow.STOP)
                    or self.stop_asked):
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
            # ``is_running`` is cleared last, after the closing event is
            # queued: whoever sees it cleared can then be sure every event of
            # this worker is already waiting to be read.
            try:
                # Recovery needs the browser and the run folder to stay alive.
                recoverable = (failed and failed_index is not None
                               and failed_snapshot is not None)
                if recoverable:
                    headless.enqueue_event(RunFailed(
                        message=message, failed_index=failed_index,
                        failed_action=failed_action, snapshot=failed_snapshot,
                        error=error, run_id=run_id))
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
            finally:
                headless.is_running = False

    # -- events ----------------------------------------------------------- #
    def tick(self):
        """Apply queued worker events.  Returns ``True`` while the worker is
        still running, ``False`` once it has stopped (finished, failed and
        waiting for a decision, or stopped)."""
        headless = self.headless
        if headless is None:
            return False
        # Read the flag first: once it is seen cleared, everything the worker
        # queued is already there to drain.
        running = bool(getattr(headless, "is_running", False))
        for event in headless.drain_events():
            self.apply(event)
        if running:
            return True
        self.in_progress = False
        return False

    def note(self, text, status="running"):
        self.entries.append((str(text), status))

    def apply(self, event):
        """Fold one run event into the status and the journal."""
        if isinstance(event, RunStarted):
            self.status_text = "Running automation…"
            self.display_outcome = RUNNING
            self.journal_status = ("running", "Running")
            count = event.action_count
            self.note(
                f"Run started · {count} action{'' if count == 1 else 's'}")
        elif isinstance(event, ActionStarted):
            name = (event.action or {}).get("name", "action")
            self.current_action = name
            self.status_text = f"Running: {name}"
            self.journal_status = ("running", f"Running · {name}")
        elif isinstance(event, ActionFinished):
            name = (event.action or {}).get("name", "action")
            self.status_text = f"{name} — {event.status}"
            self.note(f"{name} — {event.status}", "success")
        elif isinstance(event, ActionFailed):
            name = (event.action or {}).get("name", "action")
            message = str(event.error or "failed")
            self.status_text = f"{name} failed: {message}"
            self.note(f"{name} failed: {message}", "failed")
            self.journal_status = ("failed", "Failed")
        elif isinstance(event, RunFailed):
            message = str(event.message or "Execution failed")
            self.current_action = ""
            self.display_outcome = outcome_for_failed_event(error=event.error)
            self.failed_pending = bool(
                event.failed_index is not None
                and event.snapshot is not None)
            self.failed_index = event.failed_index
            self.failed_snapshot = event.snapshot
            self.failed_error = event.error
            self.failed_timed_out = (
                getattr(event.error, "code", "") == "run_timeout")
            self.waiting_since = (
                time.monotonic() if self.failed_pending else None)
            self.auto_retry_pending = self._automatic_retry_planned()
            self.status_text = message
            self.note(message, "failed")
            self.journal_status = ("failed", "Failed")
        elif isinstance(event, RunFinished):
            message = str(event.message or "Run finished")
            outcome = outcome_for_finished(
                stopped=event.stopped, error=event.error,
                status=event.status)
            self.display_outcome = outcome
            self.current_action = ""
            self.status_text = message
            self.failed_pending = False
            self.failed_index = None
            self.failed_snapshot = None
            self.failed_error = None
            self.outcome = outcome
            self.finished_at = time.monotonic()
            self.finished_at_wall = time.time()
            self.note(message, outcome)
            self.journal_status = (outcome, outcome.capitalize())
        elif isinstance(event, StatusUpdate):
            first_line = event.text.splitlines()[0] if event.text else ""
            if first_line:
                self.status_text = first_line
        elif isinstance(event, UserPrompt):
            # Only a window can ask the user, so the question waits here until
            # whoever is watching answers it.
            self.pending_prompt = event
        # Variables are not shown for a headless run.
        callback = self.on_event
        if callable(callback):
            callback(self, event)
        return event

    # -- failure ---------------------------------------------------------- #
    def _automatic_retry_planned(self):
        """Whether this failure will restart the run automatically."""
        return (self.failed_pending
                and not self.failed_timed_out
                and self.failed_index is not None
                and self.failed_snapshot is not None
                and failure_behavior(self.config) == FAILURE_RETRY
                and self.retry_budget.allow())

    def failure_action(self):
        """What to do about a failed run that is waiting for a decision.

        The project chose it (``on_run_end_fail``).  A run that used up its
        time budget cannot usefully recover.  Automatic retries restart the
        whole run and stop when the project's retry count or retry window is
        exhausted; after that the run ends instead of asking, unless the
        project itself chose to ask.
        """
        behavior = failure_behavior(self.config)
        if behavior == FAILURE_ASK:
            self.auto_retry_pending = False
            return AFTER_FAILURE_ASK
        if behavior == FAILURE_END or self.failed_timed_out:
            self.auto_retry_pending = False
            return AFTER_FAILURE_END
        if self.failed_index is None or self.failed_snapshot is None:
            self.auto_retry_pending = False
            return AFTER_FAILURE_END
        if behavior == FAILURE_SKIP:
            self.auto_retry_pending = False
            return AFTER_FAILURE_SKIP
        if behavior == FAILURE_RETRY:
            if not self.retry_budget.allow():
                self.auto_retry_pending = False
                return AFTER_FAILURE_END
            self.auto_retry_pending = True
            self.retry_budget.consume()
            return AFTER_FAILURE_RETRY
        self.auto_retry_pending = False
        return AFTER_FAILURE_ASK

    def begin_recovery(self, retry):
        """Retry the failed action, or skip it, keeping the browser."""
        headless = self.headless
        index = self.failed_index
        snapshot = self.failed_snapshot
        if headless is None or index is None or snapshot is None:
            return False
        error = self.failed_error
        self.failed_pending = False
        self.auto_retry_pending = False
        self.waiting_since = None
        self.failed_index = None
        self.failed_snapshot = None
        self.failed_error = None
        self.in_progress = True
        self.display_outcome = RUNNING
        headless.is_running = True
        headless.stop_requested = False
        self.stop_asked = False
        with headless.pause_cond:
            headless.is_paused = False
            headless.pause_cond.notify_all()
        self.status_text = "Resuming automation…"
        self.journal_status = ("running", "Running")
        self.note("Retrying the failed action" if retry
                   else "Skipping the failed action")
        start_daemon_thread(
            self._worker, self.actions, copy.deepcopy(snapshot),
            index if retry else index + 1, True,
            None if retry else index, None if retry else error,
            name="project-run-recovery")
        return True

    def begin_restart(self):
        """Restart a failed run from its first action.

        The retry budget lives on the session and is deliberately not reset;
        only a new run created by the registry gets a fresh one.
        """
        if not self.failed_pending:
            return False
        self.teardown()
        self.torn_down = False
        self.outcome = None
        self.display_outcome = RUNNING
        self.in_progress = False
        self.failed_pending = False
        self.failed_index = None
        self.failed_snapshot = None
        self.failed_error = None
        self.failed_timed_out = False
        self.auto_retry_pending = False
        self.waiting_since = None
        self.stop_asked = False
        self.started_at = None
        self.finished_at = None
        self.finished_at_wall = None
        self.current_action = ""
        self.status_text = "Restarting automation…"
        self.journal_status = ("running", "Running")
        execution = self.execution_settings or {}
        try:
            timeout = int(execution.get("run_timeout", 0) or 0)
        except (TypeError, ValueError):
            timeout = 0
        self.deadline = time.monotonic() + timeout if timeout > 0 else None
        self.note("Restarting the run from the beginning.")
        self.prepare()
        self.launch()
        return True

    def answer_prompt(self, value=""):
        """Answer the question the run is waiting on.  Returns whether there
        was one."""
        event = self.pending_prompt
        if event is None:
            return False
        self.pending_prompt = None
        callback = getattr(event, "callback", None)
        if callable(callback):
            callback(value)
        return True

    # -- controls --------------------------------------------------------- #
    def request_stop(self):
        """Ask the worker to stop; it unwinds and reports a finished run."""
        headless = self.headless
        if headless is None:
            return False
        # A run waiting on an answer would never notice the stop.
        self.answer_prompt("")
        self.stop_asked = True
        headless.stop_requested = True
        with headless.pause_cond:
            headless.is_paused = False
            headless.pause_cond.notify_all()
        self.status_text = "Stopping automation…"
        return True

    def toggle_pause(self):
        """Pause or resume between actions.  Returns the new paused state,
        or ``None`` when the run cannot be paused."""
        headless = self.headless
        if headless is None or not self.in_progress:
            return None
        with headless.pause_cond:
            headless.is_paused = not headless.is_paused
            if not headless.is_paused:
                headless.pause_cond.notify_all()
            paused = headless.is_paused
        if paused:
            self.status_text = "Paused"
            self.journal_status = ("running", "Paused")
        else:
            self.status_text = "Resumed"
            self.journal_status = ("running", "Running")
        return paused

    # -- ending ----------------------------------------------------------- #
    def finish(self, outcome, message):
        """End a run that is waiting for a decision, with ``outcome``.

        A run whose worker is still going ends through the worker instead; this
        is for the one that failed and is only holding its browser.
        """
        if self.outcome is not None:
            return False
        self.outcome = outcome
        self.display_outcome = outcome
        self.waiting_since = None
        self.current_action = ""
        self.status_text = str(message or "")
        self.note(self.status_text, outcome)
        self.journal_status = (outcome, outcome.capitalize())
        self.finished_at = time.monotonic()
        self.finished_at_wall = time.time()
        self.teardown()
        callback = self.on_event
        if callable(callback):
            callback(self, None)
        return True

    def teardown(self):
        """Release the browser and the run's files.  Call on the GTK main
        thread: ``stop`` can run on the worker, but the hidden tabs of a
        temporary profile must be closed here so a live view cannot recreate
        its files afterwards."""
        # A worker blocked on a question is let go before its browser is.
        self.answer_prompt("")
        headless = self.headless
        if headless is not None:
            try:
                headless.stop()
            except Exception:
                pass
            reset_incognito = getattr(
                headless, "reset_incognito_session", None)
            if callable(reset_incognito):
                try:
                    reset_incognito()
                except Exception as exc:
                    print(f"Could not reset the Incognito session: {exc}")
            self.headless = None
        try:
            cleanup_run(self.run_id)
        except Exception:
            pass
        self.torn_down = True
        self.in_progress = False
        self.failed_pending = False
        self.failed_index = None
        self.failed_snapshot = None
        self.failed_error = None
        if self.finished_at is None:
            self.finished_at = time.monotonic()
        if self.finished_at_wall is None:
            self.finished_at_wall = time.time()

