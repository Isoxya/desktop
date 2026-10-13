# -*- coding: utf-8 -*-
"""A minimal cross-platform secret backend surface.

Windows can start with session-only environment secrets and a warning; a
DPAPI file store can be added later without touching callers.
"""

import os
import re
import sys

from webstudio.secrets.store import SecretNotFound

IS_WINDOWS = sys.platform == "win32"
DEFAULT_PREFIX = "WEBSTUDIO_SECRET_"
_UNSAFE = re.compile(r"[^A-Za-z0-9_]")


class SecretStore:
    """A writable secret backend that lasts for this process only.

    Values live in the process environment, so they are inherited by child
    processes and disappear when WebStudio exits.  Callers show ``warning``
    wherever they would normally say that a key was saved to the keyring.
    """

    warning = ("Secrets are session-only on this platform. They are kept in "
               "the process environment and must be set again after a restart.")

    def __init__(self, environ=None, prefix=DEFAULT_PREFIX):
        self._environ = os.environ if environ is None else environ
        self.prefix = str(prefix or DEFAULT_PREFIX)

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
        value = self._environ.get(name)
        if value is None:
            raise SecretNotFound(
                f"The secret \"{key}\" was not found in {name}.")
        return str(value)

    def set(self, key, value):
        self._environ[self._name(key)] = str(value or "")

    def delete(self, key):
        self._environ.pop(self._name(key), None)

    def clear_all(self):
        for name in list(self._environ):
            if name.startswith(self.prefix):
                self._environ.pop(name, None)
        return True


def backend():
    return SecretStore()
