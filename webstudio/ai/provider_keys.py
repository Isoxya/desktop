# -*- coding: utf-8 -*-
"""Per-provider API keys kept in the operating-system keyring.

An AI configuration never stores a key.  The settings form writes each
provider's key under its own secret name, and the request builders read the
key back only for the provider they are about to call.
"""

from webstudio.secrets import (
    SecretNotFound, delete_secret, get_secret, set_secret,
)

SECRET_PREFIX = "__webstudio_internal__.ai.api_key"


def secret_name(provider):
    """The keyring name that holds one provider's API key."""
    provider = str(provider or "").strip()
    if not provider:
        raise ValueError("An AI provider is required to store its API key.")
    return f"{SECRET_PREFIX}.{provider}.api_key"


def get_provider_api_key(provider):
    """The saved key for ``provider``, or an empty string when none is set.

    Keyring errors other than "not found" are left to the caller so a request
    can fall back to its environment variable and the settings window can
    explain why a key could not be stored.
    """
    try:
        return str(get_secret(secret_name(provider)) or "").strip()
    except SecretNotFound:
        return ""


def set_provider_api_key(provider, key):
    """Store or clear ``provider``'s key.

    Passing an empty key removes the entry instead of leaving an empty secret
    behind.  The keyring backend reports when it is unavailable; callers must
    not fall back to writing the key in a plain file.
    """
    key = str(key or "").strip()
    if key:
        set_secret(secret_name(provider), key)
    else:
        delete_provider_api_key(provider)


def delete_provider_api_key(provider):
    """Remove one provider's key, ignoring an entry that is already absent."""
    try:
        delete_secret(secret_name(provider))
    except SecretNotFound:
        pass


def clear_provider_api_keys(providers=None):
    """Remove the API key for every known provider.

    Returns ``(provider, error)`` pairs for keys that could not be removed.
    Project secret variables use other keyring names and are never touched.
    """
    if providers is None:
        from webstudio.ai.providers.registry import provider_ids
        providers = provider_ids()

    errors = []
    seen = set()
    for provider in providers:
        provider = str(provider or "").strip()
        if not provider or provider in seen:
            continue
        seen.add(provider)
        try:
            delete_provider_api_key(provider)
        except Exception as exc:
            errors.append((provider, str(exc)))
    return errors


__all__ = [
    "SECRET_PREFIX", "clear_provider_api_keys", "delete_provider_api_key",
    "get_provider_api_key", "secret_name", "set_provider_api_key",
]
