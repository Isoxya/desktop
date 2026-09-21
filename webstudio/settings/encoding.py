# -*- coding: utf-8 -*-
"""Turn settings between their stored shape and the text a form writes.

The command line, the action dialogs and the project-settings page all read
and write the same settings through these functions.
"""

import json

from webstudio.actions.spec import ParamType
from webstudio.secrets.values import is_secret, secret_key
from webstudio.settings.defaults import DEFAULT_SELECTORS


def canonical_selector(value):
    """The project's spelling of a default selector, or ``None``."""
    text = str(value or "").strip()
    for option in DEFAULT_SELECTORS:
        if text.lower() == option.lower():
            return option
    return None


def coerce_setting(param, value):
    """A written setting in the shape the action stores.

    The command line is text, but a few settings hold a list, a dictionary
    or a truth value.  The schema says which, so a dialog and the palette
    can write the same setting and the action gets the same shape.
    """
    if param is None:
        return value

    if param.type is ParamType.VARIABLE:
        if value is None:
            return ""
        if not isinstance(value, str):
            return value
        text = value.strip()
        if text.startswith("="):
            # A dynamic path expression is stored verbatim, without an @.
            return text
        clean = text.lstrip("@")
        return "@" + clean if clean and param.ref_prefix == "@" else clean

    if param.type is ParamType.BOOLEAN:
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes", "on")
        return bool(value)

    if param.type is ParamType.FILE_LIST:
        if isinstance(value, list):
            return [str(item).strip().lstrip("@")
                    for item in value if str(item).strip()]
        text = str(value or "").strip()
        if not text:
            return []
        if text.startswith("["):
            try:
                parsed = json.loads(text)
            except (TypeError, ValueError):
                parsed = None
            if isinstance(parsed, list):
                return [str(item).strip().lstrip("@")
                        for item in parsed if str(item).strip()]
        return [line.strip().lstrip("@")
                for line in text.splitlines() if line.strip()]

    if param.type is ParamType.FIELD_LIST:
        if isinstance(value, list):
            return value
        text = str(value or "").strip()
        if not text:
            return []
        if text.startswith("["):
            try:
                parsed = json.loads(text)
            except (TypeError, ValueError):
                parsed = None
            if isinstance(parsed, list):
                return parsed
        from webstudio.ai.prompts import parse_field_lines
        return parse_field_lines(text)

    return value


def encode_setting(param, value):
    """One setting as the text written after ``key=`` on a command line."""
    if is_secret(value):
        return secret_key(value)
    if param is None:
        return "" if value is None else str(value)
    if param.type is ParamType.FIELD_LIST:
        if isinstance(value, str):
            return value
        return json.dumps(value or [], ensure_ascii=False)
    if param.type is ParamType.FILE_LIST:
        if isinstance(value, str):
            return value
        return json.dumps([str(item) for item in (value or [])],
                          ensure_ascii=False)
    if param.type is ParamType.BOOLEAN:
        if isinstance(value, str):
            return "true" if value.strip().lower() in (
                "1", "true", "yes", "on") else "false"
        return "true" if value else "false"
    if value is None:
        return ""
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def encode_value(value):
    """A Python variable value as the text written after ``value=``."""
    if is_secret(value):
        # The command line carries the reference, never the resolved value.
        return secret_key(value)
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return "" if value is None else str(value)
