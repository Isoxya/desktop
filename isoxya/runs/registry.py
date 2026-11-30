# -*- coding: utf-8 -*-
"""Every run the application has going, one per project.

The registry belongs to the application, not to a window: closing the project
manager does not end its runs, and a later trigger can start one without a
window at all.  It owns the single timer that applies each run's worker events,
decides what a failed run does next, and tells whoever is watching what
changed.

Different projects run side by side.  A project that is already running is not
started a second time: :class:`AlreadyRunning` says so, and carries the run.
"""

from isoxya.app.run_outcome import FAILED, STOPPED
from isoxya.runs.launch import build_session
from isoxya.runs.session import (
    AFTER_FAILURE_ASK, AFTER_FAILURE_END, AFTER_FAILURE_RETRY,
)

POLL_MS = 60


class AlreadyRunning(Exception):
    """The project is already running; ``session`` is that run."""

    def __init__(self, session):
        super().__init__(f"'{session.project_name}' is already running.")
        self.session = session


class RunRegistry:
    _shared = None

    @classmethod
    def shared(cls, scheduler=None):
        """The application's registry.  The first caller supplies the
        scheduler (``idle``, ``every`` and ``cancel`` on the main loop), which
        keeps this module free of GTK."""
        if cls._shared is None:
            cls._shared = cls(scheduler)
        return cls._shared

    def __init__(self, scheduler=None, builder=None):
        self._scheduler = scheduler
        self._builder = builder or build_session
        self._sessions = {}
        # The card keeps the last result's timestamp and journal after a run
        # ends, instead of holding a dismissed run in the active table.
        self._last_results = {}
        self._listeners = []
        self._timer = None
        # True while runs are being stopped on purpose (quitting), so nobody
        # announces each of them.
        self.quiet = False

    # -- looking ---------------------------------------------------------- #
    def get(self, path):
        """The run of a project that is still going or waiting."""
        return self._sessions.get(path)

    def last_result(self, path):
        """The project's timestamped journal after its latest finished run."""
        return self._last_results.get(path)

    def is_active(self, path):
        session = self._sessions.get(path)
        return session is not None and session.active

    def active(self):
        """Runs that still hold a browser: working, or waiting for a decision."""
        return [s for s in self._sessions.values() if s.active]

    def all(self):
        return list(self._sessions.values())

    def subscribe(self, callback):
        """``callback(path, session)`` is called when a run changes, and with
        ``session=None`` when its result is dismissed.  Returns a function
        that cancels the subscription."""
        self._listeners.append(callback)

        def unsubscribe():
            if callback in self._listeners:
                self._listeners.remove(callback)
        return unsubscribe

    def _notify(self, session, path=None):
        path = path if path is not None else session.project_path
        for callback in list(self._listeners):
            try:
                callback(path, session)
            except Exception as exc:
                print(f"A run listener failed: {exc}")

    def _archive(self, session):
        """Make a finished run the last result and stop calling it current.

        A failed run that waits for the project's asked decision is not
        archived; it stays on the card so Retry and Skip remain available.
        """
        if session.outcome is None:
            return False
        path = session.project_path
        if self._sessions.get(path) is session:
            self._sessions.pop(path, None)
        self._last_results[path] = session
        return True

    # -- starting --------------------------------------------------------- #
    def start(self, path, loaded_state=None, trigger=""):
        """Start a run of the project at ``path``.

        ``trigger`` names what started it when the user did not, such as a
        schedule; it is shown with the run and announced when it begins.

        Raises :class:`AlreadyRunning` if it is already running, and
        :class:`isoxya.runs.launch.RunRefused` if it cannot run.
        """
        existing = self._sessions.get(path)
        if existing is not None and existing.active:
            raise AlreadyRunning(existing)
        if existing is not None:
            self._archive(existing)
        if self._scheduler is None:
            raise RuntimeError("The run registry has no scheduler.")
        session = self._builder(path, loaded_state=loaded_state)
        session.on_event = self._on_event
        session.trigger = str(trigger or "")
        # Replacing a finished result is what starting again means.
        self._sessions[path] = session
        session.prepare()
        if session.trigger:
            session.note(f"Started by {session.trigger}.")
        self._note_shared_profile(session)
        # The run happens off the main thread; start it on idle so whatever
        # shows it paints first.
        self._scheduler.idle(session.launch)
        self._ensure_timer()
        self._notify(session)
        return session

    def _note_shared_profile(self, session):
        """Record which other runs share this run's browser profile.

        They share its cookies and logins, which is sometimes wanted and
        sometimes not, so the run goes ahead and says so.
        """
        session.shared_profile_with = []
        if not session.profile_is_shared:
            return
        session.shared_profile_with = [
            other.project_name for other in self.active()
            if other is not session and other.profile_is_shared
            and other.profile == session.profile]
        if session.shared_profile_with:
            names = ", ".join(f"'{n}'" for n in session.shared_profile_with)
            session.note(
                f"Shares the browser profile '{session.profile}' with "
                f"{names}: they share cookies and logins.")

    def _on_event(self, session, event):
        self._notify(session)

    # -- the timer -------------------------------------------------------- #
    def _ensure_timer(self):
        if self._timer is None:
            self._timer = self._scheduler.every(POLL_MS, self._on_timer)

    def _on_timer(self):
        self.tick()
        if self.active():
            return True
        self._timer = None
        return False

    def tick(self):
        """Apply every run's queued events once.  The timer calls this."""
        for session in list(self.active()):
            if session.in_progress and session.headless is not None:
                if not session.tick():
                    self._settled(session)
            if session.active and session.decision_expired():
                self._give_up_waiting(session)
            self._notify(session)

    def _settled(self, session):
        """A worker has stopped: the run is over, or waiting for a decision."""
        if session.failed_pending:
            # Stop wins over the project's failure behavior.  A stopped run
            # must never turn into an "ask each time" decision.
            if session.stop_asked:
                session.finish(STOPPED, "Stopped.")
                self._archive(session)
                return
            action = session.failure_action()
            if action == AFTER_FAILURE_ASK:
                return
            if action == AFTER_FAILURE_END:
                session.finish(FAILED, session.status_text)
                self._archive(session)
                return
            if action == AFTER_FAILURE_RETRY:
                # Automatic Retry restarts the whole run.  The session keeps
                # its retry budget, so a new run is not created here.
                session.begin_restart()
                return
            session.begin_recovery(retry=False)
            return
        if session.outcome is None:
            session.finish(FAILED, "The run ended unexpectedly.")
            self._archive(session)
            return
        # The worker released the browser; the hidden tabs of a temporary
        # profile are closed here, on the main thread.
        session.teardown()
        self._archive(session)

    def _give_up_waiting(self, session):
        """Nobody decided in time: the run ends as failed and frees its
        browser."""
        reason = str(session.status_text or "").strip().splitlines()
        reason = reason[0] if reason else ""
        message = (f"Ended after waiting {session.decision_wait()}s for a "
                   "decision")
        session.finish(FAILED, f"{message} · {reason}" if reason else message)
        self._archive(session)

    # -- controls --------------------------------------------------------- #
    def stop(self, path):
        """Stop a run now, without waiting for the worker to unwind.

        The worker is told to abandon its browser, but the card sees the
        stopped result at once so it can show its timestamp and journal.
        """
        session = self._sessions.get(path)
        if session is None or not session.active:
            return False
        if session.in_progress:
            session.request_stop()
        session.finish(STOPPED, "Stopped.")
        self._archive(session)
        self._notify(session)
        return True

    def toggle_pause(self, path):
        session = self._sessions.get(path)
        if session is None or not session.active:
            return None
        paused = session.toggle_pause()
        self._notify(session)
        return paused

    def recover(self, path, retry):
        """Retry the failed action of a waiting run, or skip it."""
        session = self._sessions.get(path)
        if session is None or not session.active or not session.failed_pending:
            return False
        if not session.begin_recovery(retry):
            return False
        self._ensure_timer()
        self._notify(session)
        return True

    def answer(self, path, value=""):
        session = self._sessions.get(path)
        if session is None or not session.answer_prompt(value):
            return False
        self._notify(session)
        return True

    def dismiss(self, path):
        """Forget a project's last result and its timestamped journal."""
        if path in self._last_results:
            del self._last_results[path]
            self._notify(None, path=path)
            return True
        session = self._sessions.get(path)
        if session is None or session.active:
            return False
        del self._sessions[path]
        self._notify(None, path=path)
        return True

    def stop_all(self):
        """Stop every run now, releasing their browsers.  For quitting: the
        workers are daemon threads and end with the process."""
        self.quiet = True
        try:
            for session in list(self.active()):
                session.request_stop()
                session.finish(STOPPED, "Stopped.")
                self._notify(session)
        finally:
            self.quiet = False
        if self._timer is not None:
            self._scheduler.cancel(self._timer)
            self._timer = None
