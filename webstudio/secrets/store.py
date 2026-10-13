# -*- coding: utf-8 -*-
"""The small interface every secret backend implements.

Secrets are deliberately kept out of project files.  A project stores a
:class:`~webstudio.secrets.values.SecretRef` (a key and some metadata); the
value is looked up from an operating-system keyring, an environment variable,
or an in-memory fake in tests.

This module is headless: it must never import GTK.  The libsecret backend
loads its GObject typelib only when it is actually used.
"""

import os
from typing import Protocol, runtime_checkable


class SecretError(Exception):
    """A secret could not be read, written, or removed."""


class SecretNotFound(SecretError):
    """The named secret does not exist in the selected backend."""


class SecretStoreUnavailable(SecretError):
    """The selected backend cannot be used on this machine."""


@runtime_checkable
class SecretStore(Protocol):
    """The operations a secret backend provides."""

    def get(self, key: str) -> str: ...

    def set(self, key: str, value: str) -> None: ...

    def delete(self, key: str) -> None: ...

    def clear_all(self) -> bool: ...

    def available(self) -> bool: ...


_STORE = None


def set_secret_store(store):
    """Use ``store`` for secret lookups, or reset to the default with None.

    Tests use this to install a :class:`MemorySecretStore`; the application
    normally leaves it unset so the platform backend is selected lazily.
    """
    global _STORE
    previous = _STORE
    _STORE = store
    return previous


def default_store():
    """The backend the application should use."""
    backend = str(os.environ.get("WEBSTUDIO_SECRET_BACKEND") or "").strip()
    if backend.lower() in ("env", "environment"):
        from webstudio.secrets.env import EnvSecretStore
        return EnvSecretStore()
    from webstudio.platform import secrets as platform_secrets
    if platform_secrets.IS_WINDOWS:
        return platform_secrets.backend()
    from webstudio.secrets.libsecret import LibSecretStore
    return LibSecretStore()


def get_secret_store():
    """The active secret backend, selecting the platform default if needed."""
    global _STORE
    if _STORE is None:
        _STORE = default_store()
    return _STORE


def get_secret(key):
    """Read one secret and remember its value for output redaction."""
    value = get_secret_store().get(str(key or ""))
    if isinstance(value, str):
        # Import locally so the core store module stays independent of the
        # redaction registry while still protecting every lookup.
        from webstudio.secrets.redaction import remember_secret
        remember_secret(value)
    return value


def set_secret(key, value):
    """Store one secret, remembering the value for output redaction."""
    get_secret_store().set(str(key or ""), str(value or ""))
    from webstudio.secrets.redaction import remember_secret
    remember_secret(value)


def delete_secret(key):
    """Remove one secret from the active backend."""
    get_secret_store().delete(str(key or ""))
