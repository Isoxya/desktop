# -*- coding: utf-8 -*-
"""Per-provider API-key handling for the AI settings form."""

from gi.repository import GLib

from webstudio.ai.provider_keys import set_provider_api_key


class AIProviderKeyMixin:
    """Read and write one keyring entry for each AI provider.

    The parent dialog owns the widgets.  This mixin keeps the key out of the
    saved configuration and coalesces keyring writes while the user types.
    """

    API_KEY_SAVE_DELAY_MS = 500

    def _init_api_key_state(self):
        self._api_key_cache = {}
        self._api_key_save_source = None
        self._pending_api_key = None
        self._api_key_error_shown = set()

    def _api_key_for(self, provider, fallback=""):
        """The keyring key for one provider, cached for this dialog."""
        provider = str(provider or "").strip()
        if not provider:
            return ""
        if provider in self._api_key_cache:
            return self._api_key_cache[provider]
        from webstudio.ai.provider_keys import get_provider_api_key
        try:
            key = get_provider_api_key(provider)
        except Exception as exc:
            print(f"Could not read the {provider} API key: {exc}")
            key = ""
        if not key:
            key = str(fallback or "").strip()
        self._api_key_cache[provider] = key
        return key

    def _discard_api_key_changes(self):
        """Forget a pending key write without touching the keyring."""
        source = self._api_key_save_source
        self._api_key_save_source = None
        if source is not None:
            try:
                GLib.source_remove(source)
            except Exception:
                pass
        self._pending_api_key = None
        self._api_key_cache.clear()

    def _on_api_key_changed(self, *_args):
        """Coalesce keyring writes while the user is typing."""
        if getattr(self, "_loading", False):
            return
        self._schedule_api_key_save()

    def _schedule_api_key_save(self):
        provider = self._current_provider()
        if not provider:
            return
        self._pending_api_key = (
            provider, self.api_key_row.get_text().strip())
        if self._api_key_save_source is not None:
            GLib.source_remove(self._api_key_save_source)
        self._api_key_save_source = GLib.timeout_add(
            self.API_KEY_SAVE_DELAY_MS, self._save_api_key_timeout)

    def _save_api_key_timeout(self):
        self._api_key_save_source = None
        self._flush_api_key()
        return False

    def _flush_api_key(self, *_args):
        """Write the pending key to the keyring now.

        Also used by provider switches, Fetch Models, applying the entry,
        closing Settings, and destroying the page.
        """
        source = self._api_key_save_source
        self._api_key_save_source = None
        if source is not None:
            try:
                GLib.source_remove(source)
            except Exception:
                pass
        pending = self._pending_api_key
        self._pending_api_key = None
        if pending is None:
            return False
        provider, key = pending
        try:
            set_provider_api_key(provider, key)
        except Exception as exc:
            # Say it once per provider per dialog: a missing keyring should be
            # visible, but not turn every pause in typing into another dialog.
            if provider not in self._api_key_error_shown:
                self._api_key_error_shown.add(provider)
                self._show_error(
                    "Could Not Save API Key",
                    f"{exc}\n\nThe key could not be saved securely.")
            return False
        self._api_key_cache[provider] = key
        return False
