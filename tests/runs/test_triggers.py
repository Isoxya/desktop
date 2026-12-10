# -*- coding: utf-8 -*-
"""Automatic trigger scheduling, webhook routing, and last-fire state."""

import datetime
import http.client
import json
import os
import tempfile
import unittest
from types import SimpleNamespace

from isoxya.runs.registry import AlreadyRunning
from isoxya.runs.trigger_state import TriggerStateStore
from isoxya.runs.triggers import TriggerService, _next_daily_occurrence
from isoxya.runs.webhooks import WebhookListener
from isoxya.settings.triggers import (
    TRIGGER_APP_START, TRIGGER_DAILY, TRIGGER_FILE_CHANGE, TRIGGER_INTERVAL,
    TRIGGER_WEBHOOK, new_webhook_secret,
)


class FakeScheduler:
    def __init__(self):
        self.idles = []
        self.timers = {}
        self.delays = {}
        self.cancelled = []
        self._next = 1

    def idle(self, function):
        self.idles.append(function)

    def every(self, milliseconds, function):
        handle = self._next
        self._next += 1
        self.timers[handle] = function
        self.delays[handle] = milliseconds
        return handle

    def cancel(self, handle):
        self.cancelled.append(handle)
        self.timers.pop(handle, None)
        self.delays.pop(handle, None)

    def run_idles(self):
        pending, self.idles = self.idles, []
        for function in pending:
            function()

    def fire(self):
        for handle, function in list(self.timers.items()):
            if not function():
                self.timers.pop(handle, None)
                self.delays.pop(handle, None)

    def only_delay(self):
        if len(self.timers) != 1:
            raise AssertionError(f"expected one timer, got {len(self.timers)}")
        return next(iter(self.delays.values()))


class FakeStarter:
    def __init__(self):
        self.calls = []
        self.running = False

    def start(self, path, loaded_state=None, trigger=""):
        if self.running:
            raise AlreadyRunning(SimpleNamespace(project_name=path))
        self.calls.append({
            "path": path, "loaded_state": loaded_state, "trigger": trigger,
        })
        return SimpleNamespace(path=path)


class FakeState:
    def __init__(self):
        self.fired = {}
        self.pruned = []

    def last_fired(self, project_path, trigger_id):
        return self.fired.get((project_path, trigger_id))

    def record(self, project_path, trigger_id, now=None):
        self.fired[(project_path, trigger_id)] = now
        return True

    def prune(self, project_paths):
        self.pruned = list(project_paths)
        return True


class FakeWatcher:
    def __init__(self, path, pattern, debounce, on_change):
        self.path = path
        self.pattern = pattern
        self.debounce = debounce
        self.on_change = on_change
        self.stopped = False

    def stop(self):
        self.stopped = True


class FakeWatcherFactory:
    def __init__(self):
        self.watchers = []

    def __call__(self, path, pattern, debounce, on_change):
        watcher = FakeWatcher(path, pattern, debounce, on_change)
        self.watchers.append(watcher)
        return watcher


class FakeListener:
    def __init__(self, port, dispatch):
        self.port = port
        self.dispatch = dispatch
        self.running = False
        self.stopped = False

    def start(self):
        self.running = True
        return self

    def stop(self):
        self.running = False
        self.stopped = True


class FakeWebhookFactory:
    def __init__(self):
        self.listeners = []

    def __call__(self, port, dispatch):
        listener = FakeListener(port, dispatch)
        self.listeners.append(listener)
        return listener


class TriggerCase(unittest.TestCase):
    def setUp(self):
        self.now = 1000.0
        self.scheduler = FakeScheduler()
        self.starter = FakeStarter()
        self.state = FakeState()
        self.watchers = FakeWatcherFactory()
        self.webhooks = FakeWebhookFactory()
        self.errors = []
        self.dispatch = []
        self.background = True
        self.enabled = True
        self.configs = {}
        self.state_loader = None
        self.loader = None
        self.service = None

    def make(self, configs, state_loader=None, loader=None, state_store=None):
        self.configs = configs
        self.state_loader = state_loader
        self.loader = loader or (lambda path: self.configs.get(path, {}))
        self.service = TriggerService(
            self.starter,
            self.scheduler,
            lambda: list(self.configs),
            self.loader,
            is_enabled=lambda _path: self.enabled,
            watcher_factory=self.watchers,
            webhook_factory=self.webhooks,
            webhook_port=lambda: 8765,
            state_loader=state_loader,
            background_allowed=lambda: self.background,
            dispatch=lambda callback: self.dispatch.append(callback),
            report_error=self.errors.append,
            clock=lambda: self.now,
            state_store=state_store or self.state,
        )
        self.service.start()
        return self.service

    def run_dispatches(self):
        pending, self.dispatch = self.dispatch, []
        for callback in pending:
            callback()


class ScheduleTest(TriggerCase):
    def test_interval_waits_one_period_then_rearms(self):
        path = "/p/a.isy"
        self.make({
            path: {"triggers": [{
                "id": "a", "kind": TRIGGER_INTERVAL, "every_minutes": 1,
            }]},
        })
        self.assertEqual(self.scheduler.only_delay(), 60000)
        self.scheduler.fire()
        self.assertEqual(len(self.starter.calls), 1)
        self.assertEqual(self.starter.calls[0]["path"], path)
        self.assertIn("minute", self.starter.calls[0]["trigger"])
        self.assertEqual(self.state.fired[(path, "a")], self.now)
        self.assertEqual(self.scheduler.only_delay(), 60000)

    def test_interval_uses_the_saved_last_fire(self):
        path = "/p/a.isy"
        self.state.fired[(path, "a")] = self.now - 20
        self.make({
            path: {"triggers": [{
                "id": "a", "kind": TRIGGER_INTERVAL, "every_minutes": 1,
            }]},
        })
        self.assertEqual(self.scheduler.only_delay(), 40000)

    def test_a_fired_trigger_is_recorded_by_the_real_state_store(self):
        with tempfile.TemporaryDirectory() as directory:
            path = "/p/a.isy"
            store = TriggerStateStore(
                path=os.path.join(directory, "triggers.json"),
                clock=lambda: self.now,
            )
            self.make({
                path: {"triggers": [{
                    "id": "a", "kind": TRIGGER_INTERVAL,
                    "every_minutes": 1,
                }]},
            }, state_store=store)
            self.scheduler.fire()
            self.assertEqual(store.last_fired(path, "a"), self.now)

    def test_a_long_gap_does_not_catch_up_with_missed_runs(self):
        path = "/p/a.isy"
        self.state.fired[(path, "a")] = self.now - 120
        self.make({
            path: {"triggers": [{
                "id": "a", "kind": TRIGGER_INTERVAL, "every_minutes": 1,
            }]},
        })
        self.assertEqual(self.scheduler.only_delay(), 60000)

    def test_daily_occurrences_skip_days_that_are_not_chosen(self):
        now = datetime.datetime(2026, 1, 5, 9, 0)
        next_time = _next_daily_occurrence(
            {"time": "08:00", "weekdays": [1]}, now.timestamp())
        self.assertEqual(next_time, datetime.datetime(2026, 1, 6, 8, 0))

    def test_daily_occurrences_skip_an_occurrence_already_fired(self):
        now = datetime.datetime(2026, 1, 5, 9, 0)
        last = datetime.datetime(2026, 1, 5, 8, 0)
        next_time = _next_daily_occurrence(
            {"time": "08:00", "weekdays": [0]},
            now.timestamp(), last.timestamp())
        self.assertEqual(next_time, datetime.datetime(2026, 1, 12, 8, 0))

    def test_app_start_fires_once_per_session(self):
        path = "/p/a.isy"
        self.make({
            path: {"triggers": [{
                "id": "start", "kind": TRIGGER_APP_START,
            }]},
        })
        self.assertEqual(len(self.scheduler.idles), 1)
        self.scheduler.run_idles()
        self.assertEqual(len(self.starter.calls), 1)
        self.service.refresh()
        self.scheduler.run_idles()
        self.assertEqual(len(self.starter.calls), 1)

    def test_background_mode_off_arms_nothing_until_it_is_on(self):
        path = "/p/a.isy"
        self.background = False
        self.make({
            path: {"triggers": [
                {"id": "a", "kind": TRIGGER_INTERVAL, "every_minutes": 1},
                {"id": "h", "kind": TRIGGER_WEBHOOK,
                 "secret": new_webhook_secret()},
            ]},
        })
        self.assertEqual(self.scheduler.timers, {})
        self.assertEqual(self.webhooks.listeners, [])
        self.assertEqual(self.starter.calls, [])
        self.background = True
        self.service.refresh()
        self.assertEqual(self.scheduler.only_delay(), 60000)
        self.assertEqual(len(self.webhooks.listeners), 1)

    def test_disabled_triggers_and_projects_are_skipped(self):
        path = "/p/a.isy"
        self.enabled = False
        self.make({path: {"triggers": [
            {"id": "a", "kind": TRIGGER_INTERVAL, "every_minutes": 1},
        ]}})
        self.assertEqual(self.scheduler.timers, {})
        self.enabled = True
        self.configs[path]["triggers"][0]["enabled"] = False
        self.service.refresh()
        self.assertEqual(self.scheduler.timers, {})
        self.configs[path]["triggers"][0]["enabled"] = True
        self.service.refresh()
        self.assertEqual(self.scheduler.only_delay(), 60000)

    def test_a_disabled_project_still_runs_when_started_manually(self):
        from isoxya.runs.registry import RunRegistry
        from tests.runs.test_run_registry import ManualScheduler, builder

        path = "/p/a.isy"
        self.enabled = False
        self.make({path: {"triggers": [{
            "id": "a", "kind": TRIGGER_INTERVAL, "every_minutes": 1,
        }]}})
        self.assertEqual(self.scheduler.timers, {})

        registry = RunRegistry(ManualScheduler(), builder())
        session = registry.start(path)

        self.assertTrue(registry.is_active(path))
        self.assertEqual(session.project_path, path)

    def test_a_malformed_project_does_not_hide_other_triggers(self):
        good = "/p/good.isy"
        bad = "/p/bad.isy"

        def loader(path):
            if path == bad:
                raise ValueError("broken project")
            return {"triggers": [{
                "id": "a", "kind": TRIGGER_INTERVAL, "every_minutes": 1,
            }]}

        self.make({good: {}, bad: {}}, loader=loader)
        self.assertEqual(self.scheduler.only_delay(), 60000)
        self.assertTrue(any("broken project" in error
                            for error in self.errors))

    def test_already_running_is_ignored_and_does_not_stop_the_rearm(self):
        path = "/p/a.isy"
        self.starter.running = True
        self.make({path: {"triggers": [{
            "id": "a", "kind": TRIGGER_INTERVAL, "every_minutes": 1,
        }]}})
        self.scheduler.fire()
        self.assertEqual(self.starter.calls, [])
        self.assertEqual(self.scheduler.only_delay(), 60000)


class FileWatchTest(TriggerCase):
    def test_a_file_watch_creates_a_debounced_watcher(self):
        with tempfile.TemporaryDirectory() as directory:
            watched = os.path.join(directory, "input.txt")
            with open(watched, "w", encoding="utf-8") as handle:
                handle.write("x")
            path = os.path.join(directory, "a.isy")
            self.make({
                path: {"triggers": [{
                    "id": "watch", "kind": TRIGGER_FILE_CHANGE,
                    "enabled": True, "path": watched, "pattern": "*.txt",
                    "debounce_seconds": 3,
                }]},
            })
            self.assertEqual(len(self.watchers.watchers), 1)
            watcher = self.watchers.watchers[0]
            self.assertEqual(watcher.path, os.path.abspath(watched))
            self.assertEqual(watcher.pattern, "*.txt")
            self.assertEqual(watcher.debounce, 3)
            watcher.on_change()
            self.assertEqual(len(self.starter.calls), 1)
            self.service.stop()
            self.assertTrue(watcher.stopped)

    def test_a_deleted_watch_path_does_not_start_until_it_returns(self):
        with tempfile.TemporaryDirectory() as directory:
            watched = os.path.join(directory, "input.txt")
            with open(watched, "w", encoding="utf-8") as handle:
                handle.write("x")
            path = os.path.join(directory, "a.isy")
            self.make({
                path: {"triggers": [{
                    "id": "watch", "kind": TRIGGER_FILE_CHANGE,
                    "enabled": True, "path": watched,
                }]},
            })
            watcher = self.watchers.watchers[0]
            os.remove(watched)
            watcher.on_change()
            self.assertEqual(self.starter.calls, [])
            self.assertTrue(any("does not exist" in error
                                for error in self.errors))
            with open(watched, "w", encoding="utf-8") as handle:
                handle.write("again")
            watcher.on_change()
            self.assertEqual(len(self.starter.calls), 1)

    def test_stop_cancels_timers_and_file_monitors(self):
        with tempfile.TemporaryDirectory() as directory:
            watched = os.path.join(directory, "input.txt")
            with open(watched, "w", encoding="utf-8") as handle:
                handle.write("x")
            path = os.path.join(directory, "a.isy")
            self.make({
                path: {"triggers": [
                    {"id": "a", "kind": TRIGGER_INTERVAL,
                     "every_minutes": 1},
                    {"id": "watch", "kind": TRIGGER_FILE_CHANGE,
                     "enabled": True, "path": watched},
                ]},
            })
            watcher = self.watchers.watchers[0]
            self.assertTrue(self.scheduler.timers)
            self.service.stop()
            self.assertEqual(self.scheduler.timers, {})
            self.assertTrue(watcher.stopped)

    def test_a_missing_watch_path_is_reported_and_inactive(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "a.isy")
            missing = os.path.join(directory, "missing.txt")
            self.make({
                path: {"triggers": [{
                    "id": "watch", "kind": TRIGGER_FILE_CHANGE,
                    "enabled": True, "path": missing,
                }]},
            })
            self.assertEqual(self.watchers.watchers, [])
            self.assertTrue(any("does not exist" in error
                                for error in self.errors))


class WebhookTest(TriggerCase):
    def hook_config(self, secret, debounce=0):
        return {
            "/p/a.isy": {"triggers": [{
                "id": "hook", "kind": TRIGGER_WEBHOOK,
                "secret": secret, "debounce_seconds": debounce,
            }]},
        }

    def test_a_busy_port_is_reported_and_leaves_no_live_tokens(self):
        secret = new_webhook_secret()

        class Busy:
            def __call__(self, _port, _dispatch):
                raise OSError("address already in use")

        self.webhooks = Busy()
        self.make(self.hook_config(secret), state_loader=self.loaded_state)
        self.assertTrue(any("address already in use" in error
                            for error in self.errors))
        status, _payload = self.service.accept_webhook(secret, b"", {})
        self.assertEqual(status, 404)

    def loaded_state(self, _path):
        return [{"name": "Go"}], {"existing": 1}, {}, None

    def test_a_known_webhook_is_accepted_and_started_on_the_main_loop(self):
        secret = new_webhook_secret()
        self.make(self.hook_config(secret), state_loader=self.loaded_state)
        listener = self.webhooks.listeners[0]
        self.assertTrue(listener.running)
        status, _payload = self.service.accept_webhook(
            secret, b'{"hello": "world"}',
            {"content-type": "application/json"})
        self.assertEqual(status, 202)
        self.assertEqual(len(self.dispatch), 1)
        callback = self.dispatch[0]
        self.dispatch = []
        self.assertIs(callback(), False)
        self.assertEqual(len(self.starter.calls), 1)
        call = self.starter.calls[0]
        self.assertEqual(call["path"], "/p/a.isy")
        self.assertIn("webhook", call["trigger"])
        variables = call["loaded_state"][1]
        self.assertEqual(variables["existing"], 1)
        self.assertEqual(variables["webhook_body"], '{"hello": "world"}')
        self.assertEqual(variables["webhook_json"], {"hello": "world"})
        self.assertEqual(variables["webhook_headers"],
                         {"content-type": "application/json"})
        self.assertTrue(variables["webhook_received_at"])

    def test_an_unknown_webhook_is_not_accepted(self):
        secret = new_webhook_secret()
        self.make(self.hook_config(secret), state_loader=self.loaded_state)
        status, _payload = self.service.accept_webhook(
            "not-the-secret", b"", {})
        self.assertEqual(status, 404)
        self.assertEqual(self.dispatch, [])

    def test_webhooks_are_rejected_when_background_mode_is_off(self):
        secret = new_webhook_secret()
        self.background = False
        self.make(self.hook_config(secret), state_loader=self.loaded_state)
        status, _payload = self.service.accept_webhook(secret, b"", {})
        self.assertEqual(status, 404)

    def test_a_burst_is_debounced_to_the_latest_body(self):
        secret = new_webhook_secret()
        self.make(self.hook_config(secret, debounce=5),
                  state_loader=self.loaded_state)
        self.service.accept_webhook(secret, b"first", {})
        self.run_dispatches()
        self.service.accept_webhook(secret, b"second", {})
        self.run_dispatches()
        self.assertEqual(self.scheduler.only_delay(), 5000)
        self.scheduler.fire()
        self.assertEqual(len(self.starter.calls), 1)
        self.assertEqual(
            self.starter.calls[0]["loaded_state"][1]["webhook_body"],
            "second")

    def test_stopping_closes_the_listener(self):
        secret = new_webhook_secret()
        self.make(self.hook_config(secret), state_loader=self.loaded_state)
        listener = self.webhooks.listeners[0]
        self.service.stop()
        self.assertFalse(listener.running)
        self.assertTrue(listener.stopped)


class WebhookListenerTest(unittest.TestCase):
    def test_the_http_listener_dispatches_a_post(self):
        requests = []

        def dispatch(token, body, headers):
            requests.append((token, body, headers))
            return 202, {"status": "accepted"}

        listener = WebhookListener(0, dispatch)
        try:
            listener.start()
        except OSError as exc:
            self.skipTest(f"loopback socket unavailable: {exc}")
        self.addCleanup(listener.stop)
        connection = http.client.HTTPConnection(
            "127.0.0.1", listener.bound_port, timeout=2)
        try:
            connection.request(
                "POST", "/hooks/secret", body=b"hello",
                headers={"Content-Type": "text/plain"})
            response = connection.getresponse()
            payload = json.loads(response.read().decode("utf-8"))
        finally:
            connection.close()
        self.assertEqual(response.status, 202)
        self.assertEqual(payload, {"status": "accepted"})
        self.assertEqual(requests[0][0], "secret")
        self.assertEqual(requests[0][1], b"hello")
        self.assertEqual(requests[0][2].get("content-type"), "text/plain")

    def test_the_http_listener_refuses_an_unknown_path(self):
        listener = WebhookListener(0, lambda *_args: (202, {}))
        try:
            listener.start()
        except OSError as exc:
            self.skipTest(f"loopback socket unavailable: {exc}")
        self.addCleanup(listener.stop)
        connection = http.client.HTTPConnection(
            "127.0.0.1", listener.bound_port, timeout=2)
        try:
            connection.request("POST", "/other", body=b"")
            response = connection.getresponse()
            response.read()
        finally:
            connection.close()
        self.assertEqual(response.status, 404)


class TriggerStateTest(unittest.TestCase):
    def test_state_records_prunes_and_survives_a_reload(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "triggers.json")
            store = TriggerStateStore(path=path, clock=lambda: 123.0)
            self.assertIsNone(store.last_fired("/p/a.isy", "a"))
            self.assertTrue(store.record("/p/a.isy", "a"))
            self.assertEqual(store.last_fired("/p/a.isy", "a"), 123.0)
            self.assertTrue(store.record("/p/a.isy", "a", now=456.0))
            self.assertEqual(store.last_fired("/p/a.isy", "a"), 456.0)
            self.assertTrue(store.prune(["/p/b.isy"]))
            self.assertIsNone(store.last_fired("/p/a.isy", "a"))
            reloaded = TriggerStateStore(path=path)
            self.assertEqual(reloaded.load(), {})


if __name__ == "__main__":
    unittest.main()
