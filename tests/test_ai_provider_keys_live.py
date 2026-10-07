# -*- coding: utf-8 -*-
"""Live GTK coverage for per-provider API key switching."""

import unittest
from unittest import mock

from tests.support import require_gtk
from webstudio.ai.config import normalize_config
from webstudio.ai.provider_keys import (
    clear_provider_api_keys, get_provider_api_key, set_provider_api_key,
)
from webstudio.secrets import (
    MemorySecretStore, get_secret, set_secret, set_secret_store,
)


@require_gtk
class ProviderKeySwitchingLiveTest(unittest.TestCase):
    def setUp(self):
        self.store = MemorySecretStore()
        previous = set_secret_store(self.store)
        self.addCleanup(set_secret_store, previous)

    def _dialog(self, provider):
        from webstudio.settings.ui.forms.ai_provider import AISettingsDialog

        config = normalize_config({"provider": provider})
        saved = []
        dialog = AISettingsDialog(
            None, config, lambda cfg, *_args: saved.append(dict(cfg)) or True)
        self.addCleanup(dialog.destroy)
        return dialog, config, saved

    def test_switching_providers_shows_each_providers_own_key(self):
        set_provider_api_key("groq", "groq-key")
        set_provider_api_key("google", "google-key")
        dialog, config, _saved = self._dialog("groq")

        self.assertEqual(dialog.api_key_row.get_text(), "groq-key")
        dialog.provider_row.set_selected(
            dialog.provider_ids.index("google"))

        self.assertEqual(dialog.api_key_row.get_text(), "google-key")
        self.assertEqual(config["api_key"], "")

    def test_a_key_typed_before_switching_stays_with_the_old_provider(self):
        self.assertEqual(get_provider_api_key("groq"), "")
        set_provider_api_key("google", "google-key")
        dialog, config, saved = self._dialog("groq")

        dialog.api_key_row.set_text("new-groq-key")
        dialog.provider_row.set_selected(
            dialog.provider_ids.index("google"))

        self.assertEqual(get_provider_api_key("groq"), "new-groq-key")
        self.assertEqual(dialog.api_key_row.get_text(), "google-key")
        self.assertEqual(get_provider_api_key("google"), "google-key")
        self.assertTrue(saved)
        self.assertTrue(all(not item.get("api_key") for item in saved))
        self.assertEqual(config["api_key"], "")


class ClearProviderKeysTest(unittest.TestCase):
    def setUp(self):
        self.store = MemorySecretStore()
        previous = set_secret_store(self.store)
        self.addCleanup(set_secret_store, previous)

    def test_clears_each_provider_without_touching_project_secrets(self):
        set_provider_api_key("groq", "groq-key")
        set_provider_api_key("google", "google-key")
        set_secret("project_secret", "project-value")

        self.assertEqual(
            clear_provider_api_keys(["groq", "google"]), [])
        self.assertEqual(get_provider_api_key("groq"), "")
        self.assertEqual(get_provider_api_key("google"), "")
        self.assertEqual(get_secret("project_secret"), "project-value")

    def test_reports_a_key_that_could_not_be_removed(self):
        with mock.patch(
                "webstudio.ai.provider_keys.delete_provider_api_key",
                side_effect=RuntimeError("keyring locked")):
            errors = clear_provider_api_keys(["groq"])
        self.assertEqual(errors, [("groq", "keyring locked")])


if __name__ == "__main__":
    unittest.main()
