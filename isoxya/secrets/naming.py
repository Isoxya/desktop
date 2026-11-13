# -*- coding: utf-8 -*-
"""Environment-variable naming shared by the secret backends."""

import re

from isoxya.secrets.store import SecretNotFound

DEFAULT_PREFIX = "ISOXYA_SECRET_"
_UNSAFE = re.compile(r"[^A-Za-z0-9_]")


def env_name(key, prefix=DEFAULT_PREFIX):
    """The environment variable that holds the named secret."""
    text = str(key or "").strip()
    if not text:
        raise SecretNotFound("No secret name was given.")
    normalized = _UNSAFE.sub("_", text).upper()
    return f"{str(prefix or DEFAULT_PREFIX)}{normalized}"
