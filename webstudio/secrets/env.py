# -*- coding: utf-8 -*-
"""Secrets from environment variables, for CLI and headless runs.

A secret key such as ``api_key`` is read from ``WEBSTUDIO_SECRET_API_KEY``.
The backend is read-only: a headless process must not pretend it can write to
the desktop keyring, and it must never fall back to a plaintext file.
"""

import os
import re

from webstudio.secrets.store import (
    SecretNotFound, SecretStoreUnavailable,
)

DEFAULT_PREFIX = "WEBSTUDIO_SECRET_"
_UNSAFE = re.compile(r"[^A-Za-z0-9_]")


class EnvSecretStore:
    """Read secrets named by environment variables."""

    def __init__(self, prefix=DEFAULT_PREFIX, environ=None):
        self.prefix = str(prefix or DEFAULT_PREFIX)
        self.environ = os.environ if environ is None else environ

    def _name(self, key):
        text = str(key or "").strip()
        if not text:
            raise SecretNotFound("No secret name was given.")
        normalized = _UNSAFE.sub("_", text).upper()
        return f"{self.prefix}{normalized}"

    def available(self):
        return True

    def get(self, key):
        name = self._name(key)
        value = self.environ.get(name)
        if value is None:
            raise SecretNotFound(
                f"The secret \"{key}\" was not found in {name}.")
        return str(value)

    def set(self, key, value):
        raise SecretStoreUnavailable(
            "Environment secrets are read-only. Set the environment "
            "variable before starting WebStudio.")

    def delete(self, key):
        raise SecretStoreUnavailable(
            "Environment secrets are read-only.")

    def clear_all(self):
        """Environment variables belong to the user's shell, not to us."""
        return False
