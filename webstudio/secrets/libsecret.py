# -*- coding: utf-8 -*-
"""The libsecret (Secret Service) secret backend.

GObject introspection is loaded only when this backend is used, so the rest
of the application remains importable in headless environments and in the
test suite.
"""

import importlib

from webstudio.secrets.store import (
    SecretNotFound, SecretStoreUnavailable,
)

APP_ID = "com.github.allaeddineomc.webstudio"
_SCHEMA = None


def _secret_module():
    """Load the Secret typelib without a static ``gi`` import.

    The import-boundary test keeps GObject introspection out of the headless
    domain.  This backend is the one deliberate exception, and it loads the
    typelib only when a secret is actually read or written.
    """
    try:
        gi = importlib.import_module("gi")
        gi.require_version("Secret", "1")
        Secret = importlib.import_module("gi.repository.Secret")
    except Exception as exc:
        raise SecretStoreUnavailable(
            "The operating-system keyring is not available. Install "
            "libsecret or use environment secrets.") from exc
    return Secret


def _schema(Secret):
    global _SCHEMA
    if _SCHEMA is None:
        _SCHEMA = Secret.Schema.new(
            APP_ID, Secret.SchemaFlags.NONE,
            {"key": Secret.SchemaAttributeType.STRING})
    return _SCHEMA


class LibSecretStore:
    """Secrets in the desktop Secret Service keyring."""

    def available(self):
        try:
            _secret_module()
        except SecretStoreUnavailable:
            return False
        return True

    def get(self, key):
        Secret = _secret_module()
        key = str(key or "").strip()
        if not key:
            raise SecretNotFound("No secret name was given.")
        try:
            value = Secret.password_lookup_sync(
                _schema(Secret), {"key": key}, None)
        except Exception as exc:
            raise SecretStoreUnavailable(
                f"Could not read the secret \"{key}\": {exc}") from exc
        if value is None:
            raise SecretNotFound(f'The secret "{key}" was not found.')
        return str(value)

    def set(self, key, value):
        Secret = _secret_module()
        key = str(key or "").strip()
        if not key:
            raise SecretNotFound("No secret name was given.")
        try:
            stored = Secret.password_store_sync(
                _schema(Secret), {"key": key},
                Secret.COLLECTION_DEFAULT,
                f"WebStudio secret: {key}", str(value or ""), None)
        except Exception as exc:
            raise SecretStoreUnavailable(
                f"Could not store the secret \"{key}\": {exc}") from exc
        if stored is False:
            raise SecretStoreUnavailable(
                f"The secret \"{key}\" was not stored.")

    def delete(self, key):
        Secret = _secret_module()
        key = str(key or "").strip()
        if not key:
            return
        try:
            Secret.password_clear_sync(
                _schema(Secret), {"key": key}, None)
        except Exception as exc:
            raise SecretStoreUnavailable(
                f"Could not remove the secret \"{key}\": {exc}") from exc

    def clear_all(self):
        """Remove every item WebStudio stored under its schema."""
        Secret = _secret_module()
        try:
            service = Secret.Service.get_sync(
                Secret.ServiceFlags.OPEN_SESSION, None)
            # An empty attribute map matches every item of the schema, so
            # this removes exactly the secrets this application created and
            # leaves other applications' keyring entries alone.
            items = service.search_sync(
                _schema(Secret), {}, Secret.SearchFlags.ALL, None)
            for item in items:
                item.delete_sync(None)
        except Exception as exc:
            raise SecretStoreUnavailable(
                f"Could not remove the saved secrets: {exc}") from exc
        return True
