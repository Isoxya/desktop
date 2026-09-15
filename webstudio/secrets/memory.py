# -*- coding: utf-8 -*-
"""An in-memory secret backend for tests and previews."""

from webstudio.secrets.store import SecretNotFound


class MemorySecretStore:
    """A dict-backed backend that never touches disk or the keyring."""

    def __init__(self, values=None):
        self.values = dict(values or {})

    def available(self):
        return True

    def get(self, key):
        key = str(key or "")
        if key not in self.values:
            raise SecretNotFound(f'The secret "{key}" was not found.')
        return str(self.values[key])

    def set(self, key, value):
        self.values[str(key or "")] = str(value or "")

    def delete(self, key):
        self.values.pop(str(key or ""), None)

    def clear_all(self):
        self.values.clear()
        return True
