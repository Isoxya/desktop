# -*- coding: utf-8 -*-
"""Central redaction for every output boundary.

Two protections work together:

* values that are known to be secrets (``SecretRef`` and resolved
  ``SecretStr``) are replaced outright;
* names that look like credentials are masked even when a value was typed as
  an ordinary string;
* any value read from a secret store is registered here, so later error
  messages, command history, AI tool output and reports can replace it even
  when it was copied into an ordinary string.

The registry is process-wide and thread-safe because a run can read a secret
on a worker thread while the UI writes a report or transcript.
"""

import threading

from webstudio.secrets.values import SecretRef, SecretStr, is_secret

REDACTED = "***"
MIN_REGISTERED_LENGTH = 4

_SECRET_MARKERS = (
    "secret", "password", "passwd", "token", "api_key", "apikey",
    "credential", "authorization", "auth_key", "private_key",
)

_known_values = set()
_lock = threading.RLock()


def is_secret_name(name):
    """Whether a variable or detail name should never be written to disk."""
    lowered = str(name or "").lower()
    return any(marker in lowered for marker in _SECRET_MARKERS)


def remember_secret(value):
    """Remember a secret value so later output can replace it."""
    if value is None:
        return
    if is_secret(value):
        if isinstance(value, SecretRef):
            return
    text = str(value)
    if len(text) < MIN_REGISTERED_LENGTH:
        return
    with _lock:
        _known_values.add(text)


def forget_secret(value):
    with _lock:
        _known_values.discard(str(value))


def clear_known_secrets():
    """Forget registered values; intended for tests and project switches."""
    with _lock:
        _known_values.clear()


def _replacements():
    with _lock:
        return sorted(_known_values, key=len, reverse=True)


def redact_text(text):
    """Replace every known secret value inside a string."""
    if not isinstance(text, str) or not text:
        return text
    for value in _replacements():
        if value in text:
            text = text.replace(value, REDACTED)
    return text


def redact_value(value, key=None):
    """A recursively redacted copy of a JSON-like value."""
    from webstudio.variables.file_value import FileValue
    if isinstance(value, FileValue):
        return value.to_descriptor()
    if isinstance(value, (SecretRef, SecretStr)) or is_secret(value):
        return REDACTED
    if key is not None and is_secret_name(key):
        return REDACTED
    if isinstance(value, dict):
        return {str(name): redact_value(item, name)
                for name, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_value(item) for item in value]
    if isinstance(value, str):
        return redact_text(value)
    return value
