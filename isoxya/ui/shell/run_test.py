# -*- coding: utf-8 -*-
"""Starting, stopping and checking the lightweight test runs."""

import time
import traceback

from isoxya.actions.registry import validate_action
from isoxya.actions.tree import iter_actions
from isoxya.settings.execution import execution_config


class WindowTestRunMixin:
    def _compute_run_deadline(self):
        """One deadline for the whole run, including manual Retry/Skip."""
        config = execution_config(self)
        try:
            timeout = int(config.get("run_timeout", 0) or 0)
        except (TypeError, ValueError):
            timeout = 0
        return time.monotonic() + timeout if timeout > 0 else None

    def start_test_run(self, actions, label="", on_finish=None):
        """Run an explicit action list through the visible run mode.

        This is the compatibility entry point for lightweight hosts; the
        editor, palette and assistant normally use ``start_run_request``.  The
        callback receives a ``RunFinished`` or ``RunFailed`` event on the GTK
        main thread.  Returns ``False`` when a run is already in progress.
        """
        if getattr(self, "is_running", False):
            return False
        if not actions:
            return False
        # Drop any stale completion state from a previous run so a late
        # event from it cannot be mistaken for this test run.
        self._test_run_on_finish = None
        self._begin_new_run(
            test_scope=actions, test_label=label, on_finish=on_finish)
        return True

    def stop_test_run(self):
        """Stop or dismiss the run a test started, from any run state."""
        # Once a result has been delivered the run bar is no longer the AI's:
        # a cancel must never stop a run the user started afterwards.
        if getattr(self, "_test_run_on_finish", None) is None:
            return False
        if not (getattr(self, "is_running", False)
                or getattr(self, "run_complete", False)
                or getattr(self, "run_failed_pending", False)):
            return False
        self.on_play_stop_clicked(None)
        return True

    def stop_run_from_command(self):
        """Stop whatever run the editor currently shows."""
        if not (getattr(self, "is_running", False)
                or getattr(self, "run_complete", False)
                or getattr(self, "run_failed_pending", False)):
            return False
        self.on_play_stop_clicked(None)
        return True

    def _notify_test_run_finished(self, event):
        """Hand a terminal run event to the test run that asked for it."""
        callback = getattr(self, "_test_run_on_finish", None)
        self._test_run_on_finish = None
        if not callable(callback):
            return
        # A test run is a probe, not the user's session: return to editing
        # *before* waking the assistant, so its next command cannot race the
        # still-active run bar. Keep the attached driver so the page, tab and
        # frame path survive.
        if not getattr(event, "stopped", False):
            self._exit_run_mode(
                "Test run finished. Back to editing.", keep_browser=True,
                preserve_journal=True)
        try:
            callback(event)
        except Exception:
            traceback.print_exc()

    def _test_run_action_list(self):
        """The action list this run executes, or the document's own."""
        actions = getattr(self, "_run_scope_actions", None)
        return actions if actions is not None else self.actions

    def _run_problems(self, actions):
        """Required settings missing from the actions a run will execute."""
        problems = []
        variables = getattr(self, "variables", None) or {}
        subflows = getattr(self, "subflows", None)
        for action in iter_actions(actions):
            action_id = str(action.get("id") or "")
            for problem in validate_action(
                    action, variables=variables, subflows=subflows):
                problems.append(
                    f"{action_id}: {problem}" if action_id else problem)
        return problems

    def _editor_run_problems(self):
        """Required settings missing from a full editor run."""
        return self._run_problems(self.actions)

