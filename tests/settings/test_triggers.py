# -*- coding: utf-8 -*-
"""Automatic-run trigger data is shared by the form, command and run service."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from isoxya.browser.config import normalize_project_config
from isoxya.settings.defaults import DEFAULT_PROJECT_CONFIG
from isoxya.settings.triggers import (
    TRIGGER_APP_START, TRIGGER_DAILY, TRIGGER_FILE_CHANGE, TRIGGER_INTERVAL,
    TRIGGER_WEBHOOK, TriggerError, encode_triggers, new_trigger,
    new_webhook_secret, normalize_trigger, normalize_triggers,
    parse_triggers_json, trigger_label, trigger_summary, webhook_endpoint,
)


class NormalizeTest(unittest.TestCase):
    def test_the_default_project_has_no_triggers(self):
        self.assertEqual(DEFAULT_PROJECT_CONFIG["triggers"], [])

    def test_an_interval_is_normalized(self):
        trigger = normalize_trigger({
            "id": "every-five", "kind": TRIGGER_INTERVAL,
            "enabled": "true", "every_minutes": "5", "unknown": "ignored",
        })
        self.assertEqual(trigger, {
            "id": "every-five", "kind": TRIGGER_INTERVAL,
            "enabled": True, "every_minutes": 5,
        })

    def test_a_daily_time_and_weekdays_are_normalized(self):
        trigger = normalize_trigger({
            "id": "morning", "kind": TRIGGER_DAILY, "time": "8:05",
            "weekdays": [4, 1, 4],
        })
        self.assertEqual(trigger["time"], "08:05")
        self.assertEqual(trigger["weekdays"], [1, 4])

    def test_a_file_trigger_without_a_path_is_kept_but_disabled(self):
        trigger = normalize_trigger({
            "id": "watch", "kind": TRIGGER_FILE_CHANGE,
            "enabled": True,
        })
        self.assertEqual(trigger["path"], "")
        self.assertFalse(trigger["enabled"])
        self.assertEqual(trigger["debounce_seconds"], 2)

    def test_a_webhook_stores_its_secret_and_endpoint(self):
        secret = new_webhook_secret()
        trigger = normalize_trigger({
            "id": "hook", "kind": TRIGGER_WEBHOOK, "secret": secret,
        })
        self.assertEqual(trigger["secret"], secret)
        self.assertEqual(
            webhook_endpoint(trigger, 9000),
            f"http://127.0.0.1:9000/hooks/{secret}")

    def test_app_start_has_no_extra_fields(self):
        trigger = normalize_trigger({
            "id": "start", "kind": TRIGGER_APP_START,
        })
        self.assertEqual(trigger, {
            "id": "start", "kind": TRIGGER_APP_START, "enabled": True,
        })

    def test_strict_mode_rejects_bad_values(self):
        with self.assertRaises(TriggerError):
            normalize_trigger({"id": "x", "kind": "not-a-kind"})
        with self.assertRaises(TriggerError):
            normalize_trigger({
                "id": "x", "kind": TRIGGER_INTERVAL, "every_minutes": 0,
            })
        with self.assertRaises(TriggerError):
            normalize_trigger({
                "id": "x", "kind": TRIGGER_INTERVAL, "every_minutes": 1.5,
            })
        with self.assertRaises(TriggerError):
            normalize_trigger({
                "id": "x", "kind": TRIGGER_DAILY, "time": "25:00",
            })
        with self.assertRaises(TriggerError):
            normalize_trigger({
                "id": "x", "kind": TRIGGER_DAILY, "time": "08:00",
                "weekdays": [1.5],
            })
        with self.assertRaises(TriggerError):
            normalize_trigger({
                "id": "x", "kind": TRIGGER_WEBHOOK, "secret": "short",
            })

    def test_load_mode_skips_invalid_entries_and_duplicate_ids(self):
        triggers = normalize_triggers([
            {"id": "a", "kind": TRIGGER_APP_START},
            {"id": "a", "kind": TRIGGER_INTERVAL},
            {"id": "bad", "kind": TRIGGER_WEBHOOK, "secret": "short"},
            "not-an-object",
        ], strict=False)
        self.assertEqual(len(triggers), 1)
        self.assertEqual(triggers[0]["id"], "a")
        self.assertEqual(triggers[0]["kind"], TRIGGER_APP_START)

    def test_strict_mode_rejects_duplicate_ids(self):
        with self.assertRaises(TriggerError):
            normalize_triggers([
                {"id": "a", "kind": TRIGGER_APP_START},
                {"id": "a", "kind": TRIGGER_INTERVAL},
            ])

    def test_json_is_the_command_value(self):
        value = json.dumps([
            {"id": "a", "kind": TRIGGER_INTERVAL, "every_minutes": 15},
        ])
        parsed = parse_triggers_json(value)
        self.assertEqual(parsed[0]["every_minutes"], 15)
        self.assertEqual(
            json.loads(encode_triggers(parsed)), parsed)

    def test_labels_describe_each_trigger(self):
        self.assertIn("hourly", trigger_label({
            "kind": TRIGGER_INTERVAL, "every_minutes": 60,
        }))
        self.assertIn("08:30", trigger_label({
            "kind": TRIGGER_DAILY, "time": "08:30", "weekdays": [],
        }))
        self.assertIn("/tmp/in", trigger_label({
            "kind": TRIGGER_FILE_CHANGE, "path": "/tmp/in",
        }))
        self.assertIn("application start", trigger_label({
            "kind": TRIGGER_APP_START,
        }))
        self.assertIn("webhook", trigger_label({"kind": TRIGGER_WEBHOOK}))

    def test_project_config_normalization_keeps_valid_triggers(self):
        config = normalize_project_config({
            "triggers": [
                {"id": "a", "kind": TRIGGER_INTERVAL, "every_minutes": 5},
                {"id": "broken", "kind": TRIGGER_WEBHOOK},
            ],
        })
        self.assertEqual(len(config["triggers"]), 1)
        self.assertEqual(config["triggers"][0]["id"], "a")


class PackagingTest(unittest.TestCase):
    def test_trigger_helpers_do_not_import_the_application_secrets_package(self):
        """Packaged builds put ``isoxya/`` on sys.path, shadowing ``secrets``."""
        root = Path(__file__).resolve().parents[2]
        package_dir = root / "isoxya"
        env = dict(os.environ)
        env["PYTHONPATH"] = os.pathsep.join([str(package_dir), str(root)])
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        code = (
            "from isoxya.settings.triggers import "
            "new_trigger, new_webhook_secret\n"
            "trigger = new_trigger('interval')\n"
            "assert trigger['id'].startswith('trigger-')\n"
            "assert len(new_webhook_secret()) == 48\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", code], cwd=root, env=env,
            capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)


class EditorDefaultsTest(unittest.TestCase):
    def test_new_triggers_start_with_their_kind_defaults(self):
        interval = new_trigger(TRIGGER_INTERVAL)
        self.assertEqual(interval["every_minutes"], 60)
        self.assertTrue(interval["enabled"])
        self.assertTrue(interval["id"].startswith("trigger-"))

        daily = new_trigger(TRIGGER_DAILY)
        self.assertEqual(daily["time"], "08:00")
        self.assertEqual(daily["weekdays"], [])

        watched = new_trigger(TRIGGER_FILE_CHANGE)
        self.assertFalse(watched["enabled"])
        self.assertEqual(watched["path"], "")
        self.assertEqual(watched["debounce_seconds"], 2)

        webhook = new_trigger(TRIGGER_WEBHOOK)
        self.assertGreaterEqual(len(webhook["secret"]), 16)
        self.assertEqual(webhook["debounce_seconds"], 2)

        startup = new_trigger(TRIGGER_APP_START)
        self.assertEqual(startup["kind"], TRIGGER_APP_START)

    def test_editor_summaries_are_readable_and_safe_while_typing(self):
        self.assertEqual(
            trigger_summary({
                "kind": TRIGGER_INTERVAL, "enabled": True,
                "every_minutes": 60,
            }),
            "Every hour")
        self.assertEqual(
            trigger_summary({
                "kind": TRIGGER_DAILY, "enabled": False,
                "time": "08:30", "weekdays": [0, 1, 2, 3, 4],
            }),
            "Off · Weekdays at 08:30")
        self.assertIn(
            "Choose a file or folder",
            trigger_summary({"kind": TRIGGER_FILE_CHANGE,
                             "enabled": False}))
        self.assertEqual(
            trigger_summary({"kind": TRIGGER_DAILY, "enabled": True,
                             "time": "08:30", "weekdays": [99, "Mon"]}),
            "Every day at 08:30")


if __name__ == "__main__":
    unittest.main()
