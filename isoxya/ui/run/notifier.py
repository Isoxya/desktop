# -*- coding: utf-8 -*-
"""Desktop notifications for flows, sent when nobody is looking.

The project manager's cards already show every run, so a notice would be noise
while an application window is in front.  When every window is hidden or in the
background, a flow that starts on its own, ends, fails, is stopped, or needs the
user is announced once, and the notice is withdrawn when it stops being true.
A project may opt into forcing its success or failure alert even in front.
"""

from gi.repository import Gio, GLib

from isoxya.ui.run.sound import play_notification_sound
from isoxya.runs.notices import (
    ATTENTION, FAILED, HIGH, LOW, MilestoneTracker, SUCCESS, make_notice,
    notice_for, notice_key,
)
from isoxya.settings.success import notify_on_failure, notify_on_success

PRIORITIES = {
    LOW: Gio.NotificationPriority.LOW,
    HIGH: Gio.NotificationPriority.HIGH,
}

BUTTON_LABELS = {"stop": "Stop", "retry": "Retry", "skip": "Skip"}


class RunNotifier:
    def __init__(self, app, registry, notification=None, sound=None):
        self.app = app
        self.registry = registry
        self._new_notification = notification or Gio.Notification.new
        self._play_sound = sound or play_notification_sound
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
        force = self._forced_alert(
            getattr(session, "config", None), kind)
        if self.in_front() and not force:
            self._withdraw(key)
            return
        if force:
            self._sound()
        self._send(notice_for(session, kind))

    @staticmethod
    def _forced_alert(config, kind):
        """Whether the project asked for this alert even in front."""
        if kind == SUCCESS:
            return notify_on_success(config)
        if kind in (FAILED, ATTENTION):
            return notify_on_failure(config)
        return False

    def _sound(self):
        try:
            self._play_sound()
        except Exception as exc:
            print(f"Could not play the run notice sound: {exc}")

    # -- the editor's own run --------------------------------------------- #
    def announce_editor_run(self, run_id, name, kind, detail="", force=False):
        """Announce a moment of the run the editor is hosting."""
        key = f"editor-run-{run_id or 'current'}"
        if self.in_front() and not force:
            self._withdraw(key)
            return False
        if force:
            self._sound()
        return self._send(make_notice(key, name, kind, detail))

    def withdraw_editor_run(self, run_id):
        self._withdraw(f"editor-run-{run_id or 'current'}")

    def announce_automatic_run_error(self, message):
        """Tell the user a trigger could not start a project."""
        return self._send(make_notice(
            "automatic-run-error", "Automatic runs", FAILED, str(message)))

    # -- sending ---------------------------------------------------------- #
    def _send(self, notice):
        from isoxya.platform.notifications import (
            get_native_notifier, native_notifications_available,
            notifications_available,
        )

        if native_notifications_available():
            actions = []
            for name in notice.buttons:
                label = BUTTON_LABELS.get(name)
                if label:
                    actions.append((
                        label,
                        lambda name=name, path=notice.path:
                            self._run_action(name, path),
                    ))
            try:
                notifier = get_native_notifier(self.app)
                kwargs = {"urgent": notice.urgency == HIGH}
                if actions:
                    kwargs["actions"] = actions
                if notifier is not None and notifier.notify(
                        notice.key, notice.title, notice.body, **kwargs):
                    self._sent.add(notice.key)
                    return True
            except Exception as exc:
                print(f"Could not show the flow notice: {exc}")
            return False
        if not notifications_available():
            return False
        note = self._new_notification(notice.title)
        note.set_body(notice.body)
        note.set_priority(
            PRIORITIES.get(notice.urgency, Gio.NotificationPriority.NORMAL))
        note.set_default_action("app.show")
        for name in notice.buttons:
            note.add_button_with_target(
                BUTTON_LABELS[name], f"app.run-{name}",
                GLib.Variant("s", notice.path))
        try:
            self.app.send_notification(notice.key, note)
            self._sent.add(notice.key)
            return True
        except Exception as exc:
            print(f"Could not show the flow notice: {exc}")
            return False

    def has_active_notice(self):
        """Whether a flow notice is currently shown."""
        return bool(self._sent)

    def withdraw_all(self):
        """Dismiss every flow notice, for example when a window returns."""
        for key in list(self._sent):
            try:
                self._withdraw(key)
            except Exception:
                self._sent.discard(key)

    def _withdraw(self, key):
        if key not in self._sent:
            return
        self._sent.discard(key)
        from isoxya.platform.notifications import (
            get_native_notifier, native_notifications_available,
        )
        if native_notifications_available():
            try:
                notifier = get_native_notifier(self.app)
                if notifier is not None:
                    notifier.withdraw(key)
            except Exception as exc:
                print(f"Could not withdraw the flow notice: {exc}")
            return
        try:
            self.app.withdraw_notification(key)
        except Exception as exc:
            print(f"Could not withdraw the flow notice: {exc}")

    # -- the notice's buttons --------------------------------------------- #
    def _run_action(self, name, path):
        if name == "retry":
            self.registry.recover(path, True)
        elif name == "skip":
            self.registry.recover(path, False)
        elif name == "stop":
            self.registry.stop(path)

    def _add_actions(self):
        for name in ("retry", "skip", "stop"):
            action = Gio.SimpleAction.new(
                f"run-{name}", GLib.VariantType.new("s"))
            action.connect(
                "activate",
                lambda _a, param, name=name:
                    self._run_action(name, param.get_string()))
            self.app.add_action(action)
