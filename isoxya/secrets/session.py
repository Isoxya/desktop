# -*- coding: utf-8 -*-
"""A minimal cross-platform secret backend surface.

A session-only environment store is used where no desktop keyring exists.
"""

import os
import sys

from isoxya.secrets.naming import DEFAULT_PREFIX, env_name
from isoxya.secrets.store import SecretNotFound

IS_WINDOWS = sys.platform == "win32"


class SecretStore:
    """A writable secret backend that lasts for this process only.

    Values live in the process environment, so they are inherited by child
    """

    def __init__(self, environ=None, prefix=DEFAULT_PREFIX):
        self._environ = os.environ if environ is None else environ
        self.prefix = str(prefix or DEFAULT_PREFIX)

    def available(self):
        return True

    def get(self, key):
        name = env_name(key, self.prefix)
        value = self._environ.get(name)
        if value is None:
            raise SecretNotFound(
                f"The secret \"{key}\" was not found in {name}.")
        return str(value)

    def set(self, key, value):
        self._environ[env_name(key, self.prefix)] = str(value or "")

    def delete(self, key):
        self._environ.pop(env_name(key, self.prefix), None)

    def clear_all(self):
        for name in list(self._environ):
            if name.startswith(self.prefix):
                self._environ.pop(name, None)
        return True


def backend():
    return SecretStore()
