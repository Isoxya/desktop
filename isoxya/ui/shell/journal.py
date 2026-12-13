# -*- coding: utf-8 -*-
"""Resume prompts and journal-backed recovery for the run window.

The runner owns the run state machine; this mixin owns the small amount of
UI that decides whether an unfinished run can be resumed.  Keeping it apart
keeps the runner focused and under the project's source-size budget.
"""

import copy
import uuid

import gi
gi.require_version("Adw", "1")
from gi.repository import Adw

from isoxya.actions.runtime.execution.journal import (
    RunJournal, canonical_project_hash, discard_journal, load_journal,
)
from isoxya.actions.runtime.support import snapshot_vars
from isoxya.app.helpers import start_daemon_thread
from isoxya.settings.execution import (
    EXECUTION_SETTING_KEYS, execution_config,
)



from isoxya.ui.shell.run_button_state import show_run_in_progress

class WindowJournalMixin:
    def _journal_enabled(self):
        config = execution_config(self)
        return bool(config.get("run_journal", False))

    def _project_hash(self):
        project_config = getattr(self, "webdriver_config", None)
        if isinstance(project_config, dict):
            # Execution limits are application-wide, but they change what a
            # run does, so keep them in the resume fingerprint.
            project_config = dict(project_config)
            app_config = execution_config(self)
            for key in EXECUTION_SETTING_KEYS:
                if key in app_config:
                    project_config[key] = app_config[key]
        return canonical_project_hash(
            self.actions, self.variables,
            project_config,
            getattr(self, "project_inputs", None),
            getattr(self, "project_outputs", None),
            getattr(self, "subflows", None))

    def _new_journal(self, action_count=None, durable=None):
        path = getattr(self, "state_file_path", None)
        # The view always gets a journal; only an enabled, saved document run
        # writes it to disk for crash recovery.  A scoped probe passes
        # ``durable=False`` because its indexes do not describe the document
        # a later resume would replay.
        if durable is None:
            durable = bool(path and self._journal_enabled())
        if action_count is None:
            action_count = len(self.actions)
        try:
            return RunJournal(
                path or "", self._project_hash(), self.run_id,
                action_count, durable=bool(durable))
        except Exception as exc:
            print(f"Could not create the run journal: {exc}")
            return None

    def _resumable_journal(self):
        path = getattr(self, "state_file_path", None)
        if not path:
            return None
        if not self._journal_enabled():
            # Resume is opt-in with the journal itself.  A journal left from
            # an earlier opt-in must not surprise a project that turned it off.
            discard_journal(path)
            return None
        journal = load_journal(path)
        if journal is None:
            return None
        if not journal.is_resumable():
            discard_journal(path)
            return None
        return journal

    def _present_resume_dialog(self, journal, on_finish=None):
        if getattr(self, "_resume_dialog_open", False):
            # Another resume prompt already owns the decision.  A second
            # caller (for example the assistant) must not be left waiting on
            # a dialog whose response only knows about the first caller.
            return False
        self._resume_dialog_open = True
        matches = journal.matches(self._project_hash())
        body = journal.summary()
        if matches:
            body += (
                "\n\nResuming skips the actions that already finished. Any "
                "external side effects they caused (sent messages, changed "
                "files, purchases) cannot be undone. Start over to run every "
                "action again.")
        else:
            body += (
                "\n\nThe project has changed since this journal was written, "
                "so it cannot be resumed safely. Start over to run the "
                "current project from the beginning.")
        run_parent = getattr(self, "run_ui_parent", None)
        parent = run_parent() if callable(run_parent) else self
        dialog = Adw.MessageDialog(
            transient_for=parent,
            modal=True,
            heading="Resume Unfinished Run?",
            body=body,
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("start_over", "Start Over")
        dialog.set_response_appearance(
            "start_over", Adw.ResponseAppearance.DESTRUCTIVE)
        if matches:
            dialog.add_response("resume", "Resume")
            dialog.set_response_appearance(
                "resume", Adw.ResponseAppearance.SUGGESTED)
            dialog.set_default_response("resume")
        else:
            dialog.set_default_response("start_over")
        dialog.set_close_response("cancel")

        def on_response(dialog, response):
            self._resume_dialog_open = False
            try:
                if response == "resume":
                    if callable(on_finish):
                        self._resume_journal(
                            journal, on_finish=on_finish)
                    else:
                        self._resume_journal(journal)
                elif response == "start_over":
                    discard_journal(getattr(self, "state_file_path", None))
                    if callable(on_finish):
                        self._begin_new_run(
                            discard_existing=False, on_finish=on_finish)
                    else:
                        self._begin_new_run(discard_existing=False)
                elif callable(on_finish):
                    # The assistant is waiting for a terminal event even
                    # though this run never started.
                    from isoxya.app.events import RunFinished
                    on_finish(RunFinished(
                        message="Run cancelled before it started.",
                        stopped=True, run_id=journal.run_id,
                        status="stopped"))
            finally:
                dialog.destroy()
                # A cancelled resume starts no run; tell the manager so it
                # can hand the browser and status bar back.
                notify = getattr(self, "_notify_run_ui_observer", None)
                if callable(notify):
                    notify()

        dialog.connect("response", on_response)
        dialog.present()
        return True

    def _resume_journal(self, journal, on_finish=None):
        self.run_journal = journal
        self.run_id = journal.run_id or uuid.uuid4().hex
        self._run_scoped = False
        self._run_scope_actions = None
        # An assistant-started resume is still a probe: keep run-end desktop
        # notices quiet without treating the journal as a scoped run.
        self._test_run_actions = (
            self.actions if callable(on_finish) else None)
        self._test_run_label = ""
        self._test_run_callback = on_finish
        self._test_run_on_finish = on_finish
        self.run_deadline = self._compute_run_deadline()
        self.skipped_count = journal.skipped_count
        self.stop_requested = False
        self.is_paused = False
        self.active_process = None
        self.runtime_variables = copy.deepcopy(journal.variables)
        self.runtime_snapshot = copy.deepcopy(self.runtime_variables)
        self.run_report = self._new_run_report()
        if self.run_report is not None:
            self.run_report.start(snapshot_vars(self.runtime_variables))
            self.run_report.import_completed(
                journal.data.get("completed", []))
        self.clear_journal_view()
        self.refresh_journal_view()
        if journal.status == "failed" and journal.failed_index is not None:
            index = journal.failed_index
            action = (self.actions[index]
                      if 0 <= index < len(self.actions) else None)
            snapshot = journal.pre_snapshot
            if snapshot is None:
                snapshot = journal.variables
            self._enter_failed_state(
                index, action, snapshot, journal.error(),
                f"Resuming the run that failed at action {index + 1}. "
                "Choose Retry or Skip, or Stop to return to editing.",
                timed_out=False)
            add_status = getattr(self, "add_journal_status", None)
            if callable(add_status):
                add_status("failed")
            self.set_app_interactive(False)
            notify = getattr(self, "_notify_run_ui_observer", None)
            if callable(notify):
                notify()
            if callable(on_finish):
                # The assistant must not wait forever on a resumed run that
                # is already sitting at its failure decision.  Report it once;
                # the editor keeps Retry/Skip available for the user.
                from isoxya.app.events import RunFailed
                callback = self._test_run_callback
                self._test_run_callback = None
                self._test_run_on_finish = None
                callback(RunFailed(
                    message=(
                        f"Resuming the run that failed at action {index + 1}."),
                    failed_index=index, failed_action=action,
                    snapshot=snapshot, error=journal.error(),
                    run_id=self.run_id))
            return
        start_index = min(journal.next_index, len(self.actions))
        self.is_running = True
        self.run_complete = False
        self.run_failed_pending = False
        self._set_recovery_buttons(False)
        self.failed_run_index = None
        self.failed_run_snapshot = None
        self.failed_run_error = None
        self.current_running_action = None
        self.status_label.set_text("Resuming automation...")
        self._sync_status_bar_mode()
        self.is_paused = False
        self.stop_requested = False
        self.active_process = None
        show_run_in_progress(self)
        journal.mark_running()
        notify = getattr(self, "_notify_run_ui_observer", None)
        if callable(notify):
            notify()
        start_daemon_thread(
            self.worker_thread_func, copy.deepcopy(journal.variables),
            start_index=start_index, apply_defaults=False,
            reuse_driver=True, journal=journal,
            report=getattr(self, "run_report", None))
