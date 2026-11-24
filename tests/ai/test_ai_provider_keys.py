# -*- coding: utf-8 -*-
"""AI provider API keys are per-provider and live in the keyring."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from isoxya.ai.provider_keys import (
    get_provider_api_key, secret_name, set_provider_api_key,
)
from isoxya.ai.providers.base import _request_headers
from isoxya.secrets import MemorySecretStore, set_secret_store
from isoxya.settings import ai_settings, storage


class ProviderKeyTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = os.path.join(self.directory.name, "app_settings.json")
        self.patch = patch.object(storage, "APP_SETTINGS_PATH", self.path)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.store = MemorySecretStore()
        previous = set_secret_store(self.store)
        self.addCleanup(set_secret_store, previous)

    def test_keys_are_stored_per_provider(self):
        set_provider_api_key("groq", "groq-secret")
        set_provider_api_key("google", "google-secret")

        self.assertEqual(get_provider_api_key("groq"), "groq-secret")
        self.assertEqual(get_provider_api_key("google"), "google-secret")
        self.assertNotEqual(secret_name("groq"), secret_name("google"))

        set_provider_api_key("groq", "")
        self.assertEqual(get_provider_api_key("groq"), "")
        self.assertEqual(get_provider_api_key("google"), "google-secret")

    def test_requests_read_the_key_for_their_own_provider(self):
        set_provider_api_key("groq", "groq-secret")
        set_provider_api_key("google", "google-secret")

        with patch.dict(os.environ, {}, clear=True):
            groq = _request_headers({"provider": "groq"}, stream=False)
            google = _request_headers({"provider": "google"}, stream=False)

        self.assertEqual(groq["Authorization"], "Bearer groq-secret")
        self.assertEqual(google["Authorization"], "Bearer google-secret")

    def test_saving_never_writes_an_api_key_to_the_settings_file(self):
        self.assertTrue(ai_settings.save_ai_settings({
            "provider": "groq",
            "model": "llama",
            "api_key": "groq-secret",
        }))

        data = json.loads(Path(self.path).read_text(encoding="utf-8"))
        self.assertNotIn("api_key", data["ai_config"])
        self.assertEqual(get_provider_api_key("groq"), "groq-secret")
        self.assertEqual(ai_settings.load_ai_settings()["api_key"], "")

    def test_application_state_keeps_the_key_out_of_its_live_config(self):
        from isoxya.app.application_state import ApplicationState

        state = ApplicationState(
            webdriver_config={},
            ai_config={"provider": "groq", "api_key": "state-secret"},
            ui_preferences={},
        )
        self.assertTrue(state.save_ai_config())

        self.assertNotIn("api_key", state.ai_config)
        self.assertEqual(get_provider_api_key("groq"), "state-secret")

    def test_a_plaintext_settings_key_is_not_read(self):
        Path(self.path).write_text(json.dumps({
            "ai_config": {
                "provider": "google",
                "model": "gemini",
                "api_key": "settings-secret",
            },
        }), encoding="utf-8")

        loaded = ai_settings.load_ai_settings()

        self.assertEqual(get_provider_api_key("google"), "")
        self.assertEqual(loaded["api_key"], "")


if __name__ == "__main__":
    unittest.main()
