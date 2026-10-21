# -*- coding: utf-8 -*-
"""Secret references and the redaction boundary."""

import json
import os
import tempfile
import unittest
import zipfile
from unittest import mock

from webstudio.actions.runtime.execution import journal as journal_module
from webstudio.actions.runtime.execution import report as report_module
from webstudio.actions.runtime.execution.errors import ActionError
from webstudio.actions.runtime.execution.report import RunReport
from webstudio.platform import secrets as platform_secrets
from webstudio.project import load_app_state, save_app_state
from webstudio.project.archive import read_project_json
from webstudio.secrets import (
    EnvSecretStore, MemorySecretStore, SecretNotFound, SecretRef,
    SecretStoreUnavailable, SecretStr, clear_known_secrets, default_store,
    encode_secret_values, get_secret, redact_text, redact_value,
    resolve_secret_refs, set_secret, set_secret_store,
)


class SecretStoreTest(unittest.TestCase):
    def setUp(self):
        clear_known_secrets()
        self.previous = set_secret_store(MemorySecretStore())
        self.addCleanup(set_secret_store, self.previous)
        self.addCleanup(clear_known_secrets)

    def test_memory_store_round_trip(self):
        set_secret("api_key", "sk-live-value")
        self.assertEqual(get_secret("api_key"), "sk-live-value")
        with self.assertRaises(SecretNotFound):
            get_secret("missing")

    def test_environment_backend_is_read_only(self):
        store = EnvSecretStore(environ={
            "WEBSTUDIO_SECRET_API_KEY": "from-env",
        })
        self.assertEqual(store.get("api_key"), "from-env")
        with self.assertRaises(SecretNotFound):
            store.get("other")
        with self.assertRaises(SecretStoreUnavailable):
            store.set("api_key", "nope")

    def test_windows_session_store_round_trip(self):
        environ = {}
        store = platform_secrets.SecretStore(environ=environ)
        self.assertTrue(store.available())
        self.assertIn("session-only", store.warning)
        with self.assertRaises(SecretNotFound):
            store.get("api.key")
        store.set("api.key", "sk-session-value")
        self.assertEqual(store.get("api.key"), "sk-session-value")
        self.assertEqual(
            environ["WEBSTUDIO_SECRET_API_KEY"], "sk-session-value")
        store.delete("api.key")
        with self.assertRaises(SecretNotFound):
            store.get("api.key")
        store.set("first", "1")
        store.set("second", "2")
        self.assertTrue(store.clear_all())
        self.assertEqual(
            [name for name in environ
             if name.startswith(platform_secrets.DEFAULT_PREFIX)], [])

    def test_default_store_uses_the_windows_session_backend(self):
        with mock.patch.object(platform_secrets, "IS_WINDOWS", True):
            store = default_store()
        self.assertIsInstance(store, platform_secrets.SecretStore)

    def test_redaction_covers_text_names_and_resolved_values(self):
        set_secret("api_key", "sk-live-value")
        secret = get_secret("api_key")
        self.assertEqual(
            redact_text(f"request used {secret}"), "request used ***")
        self.assertEqual(
            redact_value({"password": secret, "note": secret}),
            {"password": "***", "note": "***"})
        self.assertEqual(
            redact_value({"api_key": secret}), {"api_key": "***"})

    def test_resolution_returns_a_masked_string_subclass(self):
        set_secret("api_key", "sk-live-value")
        resolved = resolve_secret_refs({"service": SecretRef("api_key")})
        value = resolved["service"]
        self.assertIsInstance(value, SecretStr)
        self.assertEqual(value, "sk-live-value")
        self.assertEqual(repr(value), "SecretStr('***')")
        self.assertEqual(str(SecretRef("api_key")), "***")


class SecretProjectTest(unittest.TestCase):
    def setUp(self):
        clear_known_secrets()
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(clear_known_secrets)
        self.store = MemorySecretStore({"api_key": "sk-live-project-value"})
        self.previous = set_secret_store(self.store)
        self.addCleanup(set_secret_store, self.previous)
        self.path = os.path.join(self.temp.name, "project.webstudio")

    def test_project_archive_contains_only_the_reference(self):
        # Resolving a secret is what registers the value for transcript
        # redaction in a real run.
        get_secret("api_key")

        variables = {
            "api_key": SecretRef("api_key"),
            "resolved": SecretStr("sk-live-project-value", "api_key"),
            "nested": {"password": SecretRef("api_key")},
        }
        chat = [
            {"role": "assistant", "content": "seen sk-live-project-value"},
            {
                "role": "tool",
                "arguments": {"token": "sk-live-project-value"},
                "content": "sk-live-project-value",
            },
        ]
        self.assertTrue(save_app_state(
            self.path, [], variables, {}, chat=chat,
            ai_run={"last_error": "sk-live-project-value"}))

        # Project JSON only stores a marker with the reference key.
        project = read_project_json(self.path)
        encoded = json.dumps(project, ensure_ascii=False)
        self.assertNotIn("sk-live-project-value", encoded)
        self.assertIn("__webstudio_secret__", encoded)
        api_key = next(
            record["value"] for record in project["variables"]
            if record.get("name") == "api_key")
        self.assertEqual(
            api_key["__webstudio_secret__"]["key"], "api_key")

        # Every archive member, including the separate chat member, is safe.
        with zipfile.ZipFile(self.path) as archive:
            for name in archive.namelist():
                self.assertNotIn(
                    b"sk-live-project-value", archive.read(name),
                    f"secret leaked into {name}")

        actions, loaded, _config, _locked, loaded_chat = load_app_state(
            self.path, {}, {})
        self.assertEqual(actions, [])
        self.assertIsInstance(loaded["api_key"], SecretRef)
        self.assertIsInstance(loaded["nested"]["password"], SecretRef)
        self.assertEqual(loaded["api_key"].key, "api_key")
        self.assertNotIn("sk-live-project-value", json.dumps(loaded_chat))
        project_actions, loaded_again, _c, _l, _chat = load_app_state(
            self.path, {}, {})
        self.assertEqual(project_actions, actions)
        self.assertIsInstance(loaded_again["resolved"], SecretRef)

    def test_action_setting_with_a_secret_value_is_refused(self):
        action = {
            "id": "set-key",
            "name": "Set_Variable",
            "assignment": SecretStr("sk-live-project-value", "api_key"),
        }
        self.assertFalse(save_app_state(
            self.path, [action], {}, {}))
        self.assertFalse(os.path.exists(self.path))

    def test_report_never_writes_a_resolved_secret(self):
        secret = resolve_secret_refs(
            {"api_key": SecretRef("api_key")})["api_key"]
        report_path = os.path.join(self.temp.name, "run.json")
        report = RunReport(
            "", "Project", "", "run-1", 1, path=report_path, durable=True)
        report.start({"api_key": secret})
        with mock.patch.object(report_module, "prune_reports"):
            report.finish(
                "failed",
                message=f"the key {secret} failed",
                error=ActionError(
                    f"bad {secret}", details={"password": secret}),
                variables={"api_key": secret},
            )
        with open(report_path, encoding="utf-8") as handle:
            text = handle.read()
        self.assertNotIn("sk-live-project-value", text)
        self.assertIn("***", text)

    def test_journal_stores_references_and_can_resume(self):
        project_path = os.path.join(self.temp.name, "project.webstudio")
        with mock.patch.object(journal_module, "JOURNAL_DIR", self.temp.name):
            path = journal_module.journal_path_for(project_path)
            journal = journal_module.RunJournal(
                project_path, "hash", "run-1", 2, path=path, durable=True)
            secret = resolve_secret_refs(
                {"api_key": SecretRef("api_key")})["api_key"]
            self.assertTrue(journal.start({"api_key": secret}))
            journal.record_failure(
                0, {"id": "a", "name": "Open_URL"},
                ActionError(f"failed with {secret}"),
                {"api_key": secret}, {"api_key": secret})

            with open(path, encoding="utf-8") as handle:
                text = handle.read()
            self.assertNotIn("sk-live-project-value", text)
            self.assertIn("__webstudio_secret__", text)

            loaded = journal_module.load_journal(project_path)
            self.assertIsNotNone(loaded)
            self.assertIsInstance(loaded.variables["api_key"], SecretRef)
            self.assertIsInstance(
                loaded.pre_snapshot["api_key"], SecretRef)
            self.assertNotIn(
                "sk-live-project-value",
                json.dumps(encode_secret_values(loaded.data),
                           ensure_ascii=False))


class EncodingTest(unittest.TestCase):
    def test_resolution_preserves_list_item_names(self):
        from webstudio.variables import VariableList
        values = VariableList([SecretRef("key")], item_names=["renamed"])
        resolved = resolve_secret_refs(values, store=lambda key: "value")
        self.assertIsInstance(resolved, VariableList)
        self.assertEqual(resolved.item_names, ["renamed"])

    def test_command_builder_writes_the_reference_not_the_value(self):
        from webstudio.command_engine.builders import variable_add_command
        line = variable_add_command(
            "api_key", "secret", SecretStr("sk-live-value", "key"))
        self.assertIn("value=key", line)
        self.assertNotIn("sk-live-value", line)

    def test_markers_round_trip_through_nested_containers(self):
        data = {
            "api_key": SecretRef("key"),
            "nested": [{"token": SecretStr("value", "key")}],
        }
        encoded = encode_secret_values(data)
        self.assertIsInstance(encoded["api_key"], dict)
        self.assertEqual(
            encoded["nested"][0]["token"]["__webstudio_secret__"]["key"],
            "key")
        from webstudio.secrets import decode_secret_values
        decoded = decode_secret_values(encoded)
        self.assertIsInstance(decoded["api_key"], SecretRef)
        self.assertIsInstance(decoded["nested"][0]["token"], SecretRef)
