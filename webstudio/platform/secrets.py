# -*- coding: utf-8 -*-
"""A minimal cross-platform secret backend surface.

Windows can start with environment-backed secrets and a warning; a DPAPI file
store can be added later without touching callers.
"""

import os
import sys

IS_WINDOWS = sys.platform == "win32"


class SecretStore:
    """A backend that stores secrets in environment variables."""

    def __init__(self, environ=None):
        self._environ = os.environ if environ is None else environ
        self.available = True
        self.warning = ("Secrets are session-only on this platform; set them "
                        "again after a restart.")

    def get(self, key):
        return self._environ.get("WEBSTUDIO_SECRET_" + str(key), "")

    def set(self, key, value):
        self._environ["WEBSTUDIO_SECRET_" + str(key)] = str(value)
        return True

    def delete(self, key):
        self._environ.pop("WEBSTUDIO_SECRET_" + str(key), None)
        return True


def backend():
    return SecretStore()
