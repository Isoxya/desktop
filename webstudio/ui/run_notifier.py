# -*- coding: utf-8 -*-
"""Desktop notifications for flows, sent only when nobody is looking.

The project manager's cards already show every run, so a notice would be noise
while an application window is in front.  When every window is hidden or in the
background, a flow that starts on its own, ends, fails, is stopped, or needs the
user is announced once, and the notice is withdrawn when it stops being true.
"""

from gi.repository import Gio, GLib

from webstudio.runs.notices import (
    HIGH, LOW, MilestoneTracker, make_notice, notice_for, notice_key,
)

PRIORITIES = {
    LOW: Gio.NotificationPriority.LOW,
    HIGH: Gio.NotificationPriority.HIGH,
}

BUTTON_LABELS = {"stop": "Stop", "retry": "Retry", "skip": "Skip"}


class RunNotifier:
    def __init__(self, app, registry, notification=None):
        self.app = app
        self.registry = registry
        self._new_notification = notification or Gio.Notification.new
        self.tracker = MilestoneTracker()
        self._sent = set()
        # The run each project showed last, so a new one can forget the old
        # run's milestone instead of remembering every run for ever.
        self._run_by_path = {}
        registry.subscribe(self._on_change)
        self._add_actions()

    # -- is anyone looking? ----------------------------------------------- #
    def in_front(self):
        """Whether an application window is visible and has the focus."""
        return any(window.get_visible() and window.is_active()
                   for window in self.app.get_windows())

    # -- runs started from the project manager ---------------------------- #
    def _on_change(self, path, session):
        key = notice_key(path)
        if session is None:
            # The result was dismissed: its notice goes with it.
            self._withdraw(key)
            return
        if self.registry.quiet:
            return
        previous = self._run_by_path.get(path)
        if previous is not None and previous != session.run_id:
            self.tracker.forget_id(previous)
        self._run_by_path[path] = session.run_id
        kind = self.tracker.advance(session)
        if kind is None:
            # A run that went back to work no longer needs what was said.
            if self.tracker.current(session) is None:
                self._withdraw(key)
            return
        if self.in_front():
            self._withdraw(key)
            return
        self._send(notice_for(session, kind))

    # -- the editor's own run --------------------------------------------- #
    def announce_editor_run(self, run_id, name, kind, detail=""):
        """Announce a moment of the run the editor is hosting."""
        key = f"editor-run-{run_id or 'current'}"
        if self.in_front():
            self._withdraw(key)
            return False
        return self._send(make_notice(key, name, kind, detail))

    def withdraw_editor_run(self, run_id):
        self._withdraw(f"editor-run-{run_id or 'current'}")

    # -- sending ---------------------------------------------------------- #
    def _send(self, notice):
        from webstudio.platform.notifications import notifications_available

        if not notifications_available():
            return False
        note = self._new_notification(notice.title)
        note.set_body(notice.body)
        note.set_priority(
            PRIORITIES.get(notice.urgency, Gio.NotificationPriority.NORMAL))
        note.set_default_action("app.show")
        for name in notice.buttons:
            note.add_button_with_target_value(
                BUTTON_LABELS[name], f"app.run-{name}",
                GLib.Variant("s", notice.path))
        try:
            self.app.send_notification(notice.key, note)
            self._sent.add(notice.key)
            return True
        except Exception as exc:
            print(f"Could not show the flow notice: {exc}")
            return False

    def _withdraw(self, key):
        if key not in self._sent:
            return
        self._sent.discard(key)
        try:
            self.app.withdraw_notification(key)
        except Exception as exc:
            print(f"Could not withdraw the flow notice: {exc}")

    # -- the notice's buttons --------------------------------------------- #
    def _add_actions(self):
        for name, handler in (
                ("run-retry", lambda path: self.registry.recover(path, True)),
                ("run-skip", lambda path: self.registry.recover(path, False)),
                ("run-stop", lambda path: self.registry.stop(path))):
            action = Gio.SimpleAction.new(name, GLib.VariantType.new("s"))
            action.connect(
                "activate",
                lambda _a, param, run=handler: run(param.get_string()))
            self.app.add_action(action)
