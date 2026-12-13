# -*- coding: utf-8 -*-
"""Stable content hashes for prompts, tool schemas, config and arguments."""

import hashlib
import json


def _payload(value):
    try:
        return json.dumps(
            value, ensure_ascii=False, sort_keys=True, default=str)
    except (TypeError, ValueError):
        return repr(value)


def stable_hash(value):
    """A SHA-256 digest that is stable across dict ordering."""
    text = value if isinstance(value, str) else _payload(value)
    return "sha256:" + hashlib.sha256(
        text.encode("utf-8")).hexdigest()


def hash_text(text):
    return stable_hash(str(text or ""))


def hash_prompt(messages):
    """Hash the instruction core, not the whole conversation."""
    if isinstance(messages, str):
        return hash_text(messages)
    for message in messages or []:
        if isinstance(message, dict) and message.get("role") == "system":
            return hash_text(message.get("content") or "")
    return hash_text("")


def hash_tool_schema(tools):
    return stable_hash(list(tools or []))


def hash_arguments(arguments):
    return stable_hash(arguments if isinstance(arguments, dict) else {})


def hash_config(config):
    """Hash a settings dict, ignoring the secret provider key."""
    data = config if isinstance(config, dict) else {}
    safe = {
        key: value for key, value in data.items()
        if str(key).lower() != "api_key"
    }
    return stable_hash(safe)
