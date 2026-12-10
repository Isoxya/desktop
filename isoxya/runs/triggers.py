# -*- coding: utf-8 -*-
"""Automatic project runs driven by schedules, files, app start or webhooks.

The service is deliberately headless.  GTK supplies a scheduler, a file
watcher and the HTTP listener; tests supply the same interfaces with fakes.
The application owns one service, so closing the project manager does not end
the schedules.
"""

import copy
import datetime
import json
import os
import threading
import time

from isoxya.runs.registry import AlreadyRunning
from isoxya.runs.trigger_state import TriggerStateStore
from isoxya.settings.triggers import (
    DEFAULT_WEBHOOK_PORT, TRIGGER_APP_START, TRIGGER_DAILY,
    TRIGGER_FILE_CHANGE, TRIGGER_INTERVAL, TRIGGER_WEBHOOK,
    normalize_triggers, trigger_label,
)


def _project_name(path):
    return os.path.splitext(os.path.basename(str(path or "")))[0] or "project"


def _watched_path(trigger):
    """The expanded path a file-change trigger watches, or ``""``."""
    raw = str(trigger.get("path") or "").strip()
    if not raw:
        return ""
    return os.path.abspath(os.path.expanduser(raw))


def _next_daily_occurrence(trigger, now_timestamp, last_fired=None):
    """The next local wall-clock occurrence after ``now_timestamp``."""
    now = datetime.datetime.fromtimestamp(now_timestamp)
    last = (datetime.datetime.fromtimestamp(last_fired)
            if last_fired is not None else None)
    hour, minute = (int(part) for part in str(
        trigger.get("time") or "00:00").split(":", 1))
    wanted = set(trigger.get("weekdays") or [])
    for offset in range(0, 9):
        day = now.date() + datetime.timedelta(days=offset)
        if wanted and day.weekday() not in wanted:
            continue
        candidate = datetime.datetime.combine(
            day, datetime.time(hour, minute))
        if candidate <= now:
            continue
        if last is not None and candidate <= last:
            continue
        return candidate
    return now + datetime.timedelta(days=1)


class TriggerService:
    """Arm project triggers and start runs through the application registry."""

    def __init__(self, starter, scheduler, project_paths, config_loader,
                 *, is_enabled=None, watcher_factory=None,
                 state_loader=None, webhook_factory=None,
                 webhook_port=None, background_allowed=None,
                 dispatch=None, report_error=None, clock=None,
                 state_store=None):
        self.starter = starter
        self.scheduler = scheduler
        self.project_paths = project_paths
        self.config_loader = config_loader
        self.is_enabled = is_enabled or (lambda _path: True)
        self.watcher_factory = watcher_factory
        self.state_loader = state_loader
        self.webhook_factory = webhook_factory
        self.webhook_port = (
            webhook_port if callable(webhook_port)
            else (lambda: webhook_port or DEFAULT_WEBHOOK_PORT))
        self.background_allowed = background_allowed or (lambda: True)
        self.dispatch = dispatch
        self.report_error = report_error or (
            lambda message: print(f"Automatic run: {message}"))
        self.clock = clock or time.time
        self.state = state_store or TriggerStateStore(clock=self.clock)

        self._started = False
        self._timers = {}
        self._watchers = []
        self._webhook_listener = None
        self._tokens = {}
        self._token_lock = threading.Lock()
        self._webhook_timers = {}
        self._webhook_pending = {}
        # ``app_start`` means once per application session, not once per
        # refresh.  A project save must not start it again.
        self._app_start_fired = set()
        self._warned_missing = set()

    # -- lifecycle -------------------------------------------------------- #
    def start(self):
        self._started = True
        self.refresh()
        return self

    def stop(self):
        """Cancel every timer and monitor, including the HTTP listener."""
        self._started = False
        self._cancel_schedules()
        self._stop_webhook()
        self._tokens = {}
        self._warned_missing.clear()

    def refresh(self):
        """Reload trigger definitions and re-arm this installation's runs."""
        self._cancel_schedules()
        self._stop_webhook()
        self._tokens = {}
        if not self._started or not self.background_allowed():
            self._warned_missing.clear()
            return
        try:
            paths = [str(path) for path in (self.project_paths() or [])
                     if str(path or "").strip()]
        except Exception as exc:
            self.report_error(f"Could not read the project list: {exc}")
            return
        self.state.prune(paths)
        tokens = {}
        for path in paths:
            if not self.is_enabled(path):
                continue
            try:
                config = self.config_loader(path) or {}
            except Exception as exc:
                self.report_error(
                    f"Could not read the triggers of '{_project_name(path)}': "
                    f"{exc}")
                continue
            triggers = normalize_triggers(
                config.get("triggers") if isinstance(config, dict) else [],
                strict=False)
            for trigger in triggers:
                if not trigger.get("enabled"):
                    continue
                if trigger.get("kind") == TRIGGER_WEBHOOK:
                    tokens[trigger["secret"]] = (path, trigger)
                else:
                    self._arm(path, trigger, config)
        self._start_webhook(tokens)

    # -- scheduling ------------------------------------------------------- #
    def _arm(self, path, trigger, config):
        kind = trigger.get("kind")
        if kind == TRIGGER_INTERVAL:
            self._arm_interval(path, trigger)
        elif kind == TRIGGER_DAILY:
            self._arm_daily(path, trigger)
        elif kind == TRIGGER_FILE_CHANGE:
            self._arm_file_change(path, trigger)
        elif kind == TRIGGER_APP_START:
            self._arm_app_start(path, trigger)

    def _schedule(self, seconds, callback):
        """Run ``callback`` once after ``seconds`` on the injected scheduler."""
        delay = max(1, int(float(seconds) * 1000))
        holder = {}

        def fire():
            handle = holder.get("handle")
            if handle is not None:
                self._timers.pop(handle, None)
            if not self._started or not self.background_allowed():
                return False
            callback()
            return False

        handle = self.scheduler.every(delay, fire)
        holder["handle"] = handle
        self._timers[handle] = fire
        return handle

    def _arm_interval(self, path, trigger):
        interval = int(trigger.get("every_minutes") or 60) * 60
        now = self.clock()
        last = self.state.last_fired(path, trigger["id"])
        delay = interval
        if last is not None:
            remaining = interval - (now - last)
            if remaining > 0:
                delay = remaining
        self._schedule(
            delay, lambda: self._interval_fired(path, trigger))

    def _interval_fired(self, path, trigger):
        self._fire(path, trigger)
        if self._started:
            self._arm_interval(path, trigger)

    def _arm_daily(self, path, trigger):
        now = self.clock()
        last = self.state.last_fired(path, trigger["id"])
        next_time = _next_daily_occurrence(trigger, now, last)
        self._schedule(
            max(1.0, next_time.timestamp() - now),
            lambda: self._daily_fired(path, trigger))

    def _daily_fired(self, path, trigger):
        self._fire(path, trigger)
        if self._started:
            self._arm_daily(path, trigger)

    def _arm_app_start(self, path, trigger):
        key = (os.path.abspath(path), trigger["id"])
        if key in self._app_start_fired:
            return
        self._app_start_fired.add(key)

        def fire():
            self._fire(path, trigger)
            return False

        self.scheduler.idle(fire)

    def _arm_file_change(self, path, trigger):
        if self.watcher_factory is None:
            return
        watched = _watched_path(trigger)
        if not watched:
            return
        if not os.path.exists(watched):
            self._warn_missing_watch(path, trigger, watched)
            return
        self._warned_missing = {
            key for key in self._warned_missing if key[2] != watched}
        try:
            watcher = self.watcher_factory(
                watched, str(trigger.get("pattern") or ""),
                int(trigger.get("debounce_seconds") or 0),
                lambda: self._file_changed(path, trigger))
        except Exception as exc:
            self.report_error(
                f"Could not watch '{watched}' for "
                f"'{_project_name(path)}': {exc}")
            return
        if watcher is not None:
            self._watchers.append(watcher)

    def _warn_missing_watch(self, path, trigger, watched):
        key = (os.path.abspath(path), trigger["id"], watched)
        if key in self._warned_missing:
            return
        self._warned_missing.add(key)
        self.report_error(
            f"'{watched}' does not exist; the '{trigger['id']}' "
            "file-change trigger is inactive.")

    def _file_changed(self, path, trigger):
        if not self._started or not self.background_allowed():
            return
        watched = _watched_path(trigger)
        if not watched:
            return
        if not os.path.exists(watched):
            self._warn_missing_watch(path, trigger, watched)
            return
        self._warned_missing = {
            key for key in self._warned_missing if key[2] != watched}
        self._fire(path, trigger)

    # -- firing ----------------------------------------------------------- #
    def _fire(self, path, trigger, payload=None):
        if not self._started or not self.background_allowed():
            return False
        if not self.is_enabled(path):
            return False
        loaded_state = None
        if payload is not None and self.state_loader is not None:
            try:
                loaded_state = self._state_with_webhook_payload(path, payload)
            except Exception as exc:
                self.report_error(
                    f"Could not prepare the webhook run for "
                    f"'{_project_name(path)}': {exc}")
                return False
        kwargs = {"trigger": trigger_label(trigger)}
        if loaded_state is not None:
            kwargs["loaded_state"] = loaded_state
        try:
            self.starter.start(path, **kwargs)
        except AlreadyRunning:
            # The registry already prevents a second concurrent run.  A
            # webhook caller still gets an accepted response.
            pass
        except Exception as exc:
            self.report_error(
                f"'{_project_name(path)}' could not start from "
                f"{trigger_label(trigger)}: {exc}")
            return False
        self.state.record(path, trigger["id"], now=self.clock())
        return True

    def _state_with_webhook_payload(self, path, payload):
        loaded = self.state_loader(path)
        actions, variables, config, chat = loaded
        variables = copy.deepcopy(variables or {})
        body = payload.get("body", b"")
        if isinstance(body, bytes):
            text = body.decode("utf-8", "replace")
        else:
            text = str(body or "")
        try:
            parsed = json.loads(text) if text.strip() else None
        except (TypeError, ValueError):
            parsed = None
        variables["webhook_body"] = text
        variables["webhook_json"] = parsed
        variables["webhook_headers"] = dict(payload.get("headers") or {})
        variables["webhook_received_at"] = str(
            payload.get("received_at") or "")
        return actions, variables, config, chat

    # -- webhook listener -------------------------------------------------- #
    def _start_webhook(self, tokens):
        if not tokens or self.webhook_factory is None:
            return
        port = int(self.webhook_port())
        # Publish the tokens before the server accepts its first request.
        with self._token_lock:
            self._tokens = dict(tokens)
        try:
            listener = self.webhook_factory(port, self.accept_webhook)
            listener.start()
        except Exception as exc:
            with self._token_lock:
                self._tokens = {}
            self.report_error(
                f"Could not start the webhook listener on port {port}: {exc}")
            return
        self._webhook_listener = listener

    def _stop_webhook(self):
        listener = self._webhook_listener
        self._webhook_listener = None
        with self._token_lock:
            self._tokens = {}
        if listener is not None:
            try:
                listener.stop()
            except Exception as exc:
                print(f"Could not stop the webhook listener: {exc}")

    def accept_webhook(self, token, body, headers):
        """Check a request and queue it for the main loop.

        Called from the HTTP listener's worker thread.  Returning before the
        run starts keeps the caller's request short and never touches GTK from
        that thread.
        """
        if not self._started or not self.background_allowed():
            return 404, {"error": "automatic runs are disabled"}
        with self._token_lock:
            known = token in self._tokens
        if not known:
            return 404, {"error": "unknown webhook"}
        payload = (token, body, headers)

        def request():
            self.handle_webhook(*payload)
            # GLib idle callbacks repeat when they return True.  A webhook is
            # one request, not a recurring idle source.
            return False

        if self.dispatch is not None:
            self.dispatch(request)
        else:
            request()
        return 202, {"status": "accepted"}

    def handle_webhook(self, token, body, headers):
        """Start the project for a webhook request on the main loop."""
        with self._token_lock:
            entry = self._tokens.get(token)
        if entry is None:
            return False
        path, trigger = entry
        key = (os.path.abspath(path), trigger["id"])
        delay = int(trigger.get("debounce_seconds") or 0)
        payload = {
            "body": body,
            "headers": headers,
            "received_at": (
                datetime.datetime.fromtimestamp(self.clock())
                .astimezone().isoformat()),
        }
        if delay <= 0:
            return self._fire(path, trigger, payload=payload)
        # Coalesce a burst of calls into one run.  The newest body wins.
        self._webhook_pending[key] = (path, trigger, payload)
        previous = self._webhook_timers.pop(key, None)
        if previous is not None:
            try:
                self.scheduler.cancel(previous)
            except Exception:
                pass
            self._timers.pop(previous, None)
        handle = self._schedule(
            delay, lambda: self._flush_webhook(key))
        self._webhook_timers[key] = handle
        return True

    def _flush_webhook(self, key):
        self._webhook_timers.pop(key, None)
        pending = self._webhook_pending.pop(key, None)
        if pending is None:
            return False
        path, trigger, payload = pending
        return self._fire(path, trigger, payload=payload)

    @property
    def webhook_running(self):
        return (self._webhook_listener is not None
                and getattr(self._webhook_listener, "running", False))

    # -- cancellation ------------------------------------------------------ #
    def _cancel_schedules(self):
        for handle in list(self._timers):
            try:
                self.scheduler.cancel(handle)
            except Exception:
                pass
        self._timers.clear()
        self._webhook_timers.clear()
        self._webhook_pending.clear()
        watchers, self._watchers = self._watchers, []
        for watcher in watchers:
            try:
                watcher.stop()
            except Exception:
                pass


__all__ = ["TriggerService", "_next_daily_occurrence"]
