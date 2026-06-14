# -*- coding: utf-8 -*-
"""The application-wide AI provider settings."""

import copy

from webstudio.settings.storage import read_app_settings, write_app_settings


def _migrate_legacy_api_key(provider, key):
    """Move an old plaintext settings key into the keyring, then scrub it."""
    from webstudio.ai.provider_keys import set_provider_api_key

    migrated = True
    try:
        set_provider_api_key(provider, key)
    except Exception as exc:
        print(f"Could not move the old AI API key into the keyring: {exc}")
        migrated = False

    # The plaintext copy is removed even when the keyring is unavailable;
    # a readable key file is worse than a key the user has to enter again.
    data = read_app_settings()
    stored = data.get("ai_config")
    if isinstance(stored, dict) and "api_key" in stored:
        clean = dict(stored)
        clean.pop("api_key", None)
        data["ai_config"] = clean
        write_app_settings(data)
    return migrated


def load_ai_settings(default_config=None):
    """Read the application-wide AI settings, merged over the defaults."""
    from webstudio.ai.config import DEFAULT_AI_CONFIG, normalize_config

    base = copy.deepcopy(
        default_config if default_config is not None else DEFAULT_AI_CONFIG)
    stored = read_app_settings().get("ai_config")
    if not isinstance(stored, dict):
        return base

    stored = dict(stored)
    legacy_key = str(stored.pop("api_key", "") or "").strip()
    merged = copy.deepcopy(base)
    merged.update(stored)
    # Response Format used to be a global setting.  It is gone now, so a
    # value left in an older settings file must not quietly force JSON on
    # every request.
    merged.pop("format", None)

    migrated = True
    if legacy_key:
        provider = str(merged.get("provider") or "").strip()
        migrated = _migrate_legacy_api_key(provider, legacy_key)
    # Keys live in the keyring.  Keep the old value in memory only when the
    # keyring was unavailable, so the current session still works until the
    # user can enter the key again.
    merged["api_key"] = legacy_key if legacy_key and not migrated else ""

    if default_config is None:
        # Lift the old defaults in the settings dialog too, so what the user
        # sees matches the context and timeout the agent actually uses.
        merged = normalize_config(merged)
    return merged


def save_ai_settings(ai_config):
    """Persist the application-wide AI settings atomically.

    API keys are never written to the settings file.  A caller that still
    supplies one gets it moved to the keyring; the normal settings form stores
    keys itself so ordinary saves never touch the keyring.
    """
    clean = dict(ai_config or {})
    clean.pop("format", None)
    legacy_key = str(clean.pop("api_key", "") or "").strip()
    if legacy_key:
        from webstudio.ai.provider_keys import set_provider_api_key
        try:
            set_provider_api_key(
                str(clean.get("provider") or "").strip(), legacy_key)
        except Exception as exc:
            print(f"Could not save the AI API key in the keyring: {exc}")

    data = read_app_settings()
    data["ai_config"] = clean
    return write_app_settings(data)
