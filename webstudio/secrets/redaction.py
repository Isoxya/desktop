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

import functools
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


@functools.lru_cache(maxsize=4096)
def _name_is_secret(name):
    lowered = name.lower()
    return any(marker in lowered for marker in _SECRET_MARKERS)


def is_secret_name(name):
    """Whether a variable or detail name should never be written to disk."""
    return _name_is_secret(str(name or ""))


# The replacement list is read for every string of every redacted value, so
# it is sorted once per change instead of once per call.
_replacements_cache = None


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
    global _replacements_cache
    with _lock:
        _known_values.add(text)
        _replacements_cache = None


def forget_secret(value):
    global _replacements_cache
    with _lock:
        _known_values.discard(str(value))
        _replacements_cache = None


def clear_known_secrets():
    """Forget registered values; intended for tests and project switches."""
    global _replacements_cache
    with _lock:
        _known_values.clear()
        _replacements_cache = None


def _replacements():
    global _replacements_cache
    cached = _replacements_cache
    if cached is not None:
        return cached
    with _lock:
        cached = tuple(sorted(_known_values, key=len, reverse=True))
        _replacements_cache = cached
        return cached


def redact_text(text):
    """Replace every known secret value inside a string."""
    if not isinstance(text, str) or not text:
        return text
    for value in _replacements():
        if value in text:
            text = text.replace(value, REDACTED)
    return text


# Types that can never be a FileValue or a secret.  Values of exactly these
# types skip the slower checks, which matters for a transcript with tens of
# thousands of strings.
_PLAIN = (int, float, bool, type(None))


def redact_value(value, key=None):
    """A recursively redacted copy of a JSON-like value."""
    from webstudio.variables.file_value import FileValue

    return _redact(value, key, FileValue, _replacements())


def _redact(value, key, file_value, known):
    kind = type(value)
    if kind is str:
        if key is not None and is_secret_name(key):
            return REDACTED
        if not known:
            return value
        for secret in known:
            if secret in value:
                value = value.replace(secret, REDACTED)
        return value
    if kind is dict:
        if key is not None and is_secret_name(key):
            return REDACTED
        return {str(name): _redact(item, name, file_value, known)
                for name, item in value.items()}
    if kind is list:
        if key is not None and is_secret_name(key):
            return REDACTED
        return [_redact(item, None, file_value, known) for item in value]
    if kind in _PLAIN:
        return REDACTED if key is not None and is_secret_name(key) else value
    # Anything else (a FileValue, a secret, a tuple, a subclass) takes the
    # general path.
    if isinstance(value, file_value):
        return value.to_descriptor()
    if isinstance(value, (SecretRef, SecretStr)) or is_secret(value):
        return REDACTED
    if key is not None and is_secret_name(key):
        return REDACTED
    if isinstance(value, dict):
        return {str(name): _redact(item, name, file_value, known)
                for name, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_redact(item, None, file_value, known) for item in value]
    if isinstance(value, str):
        return redact_text(value)
    return value
