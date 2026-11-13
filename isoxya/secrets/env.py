# -*- coding: utf-8 -*-
"""Secrets from environment variables, for CLI and headless runs.

A secret key such as ``api_key`` is read from ``ISOXYA_SECRET_API_KEY``.
The backend is read-only: a headless process must not pretend it can write to
the desktop keyring, and it must never fall back to a plaintext file.
"""

import os
from isoxya.secrets.naming import DEFAULT_PREFIX, env_name
from isoxya.secrets.store import SecretNotFound, SecretStoreUnavailable

class EnvSecretStore:
    """Read secrets named by environment variables."""

    def __init__(self, prefix=DEFAULT_PREFIX, environ=None):
        self.prefix = str(prefix or DEFAULT_PREFIX)
        self.environ = os.environ if environ is None else environ

    def available(self):
        return True

    def get(self, key):
        name = env_name(key, self.prefix)
        value = self.environ.get(name)
        if value is None:
            raise SecretNotFound(
                f"The secret \"{key}\" was not found in {name}.")
        return str(value)

    def set(self, key, value):
        raise SecretStoreUnavailable(
            "Environment secrets are read-only. Set the environment "
            "variable before starting Isoxya.")

    def delete(self, key):
        raise SecretStoreUnavailable(
            "Environment secrets are read-only.")

    def clear_all(self):
        """Environment variables belong to the user's shell, not to us."""
        return False
