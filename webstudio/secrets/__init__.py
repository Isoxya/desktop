# -*- coding: utf-8 -*-
"""Secrets, secret references, and output redaction.

A project stores a reference, never a value.  The value comes from the
desktop keyring, an environment variable, or an in-memory backend in tests.
Every output boundary can use :func:`redact_value` / :func:`redact_text`.
"""

from webstudio.secrets.env import EnvSecretStore
from webstudio.secrets.libsecret import LibSecretStore
from webstudio.secrets.memory import MemorySecretStore
from webstudio.secrets.redaction import (
    REDACTED, clear_known_secrets, forget_secret, is_secret_name,
    redact_text, redact_value, remember_secret,
)
from webstudio.secrets.store import (
    SecretError, SecretNotFound, SecretStore, SecretStoreUnavailable,
    default_store, delete_secret, get_secret, get_secret_store, set_secret,
    set_secret_store,
)
from webstudio.secrets.values import (
    SECRET_MARKER, SecretRef, SecretStr, contains_secret,
    decode_secret_values, encode_secret_values, is_secret, is_secret_ref,
    is_secret_value,
    resolve_secret_refs, secret_display, secret_key,
)

__all__ = [
    "EnvSecretStore", "LibSecretStore", "MemorySecretStore", "SecretError",
    "SecretNotFound", "SecretRef", "SecretStore", "SecretStoreUnavailable",
    "SecretStr", "SECRET_MARKER", "REDACTED", "clear_known_secrets",
    "contains_secret",
    "decode_secret_values", "default_store", "delete_secret",
    "encode_secret_values", "forget_secret", "get_secret",
    "get_secret_store", "is_secret", "is_secret_name", "is_secret_ref",
    "is_secret_value", "redact_text", "redact_value", "remember_secret",
    "resolve_secret_refs", "secret_display", "secret_key", "set_secret",
    "set_secret_store",
]
