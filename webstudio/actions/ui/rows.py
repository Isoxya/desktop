# -*- coding: utf-8 -*-
"""Small row/value helpers shared by the variable dialogs."""

import json

from gi.repository import Adw

from webstudio import variables as variable_module
from webstudio.secrets import (
    decode_secret_values, encode_secret_values, is_secret, secret_key,
)


_NEW_ROW = object()


def _plain_row(title="", subtitle=""):
    """ActionRow whose title/subtitle are shown literally (values may contain < > &)."""
    row = Adw.ActionRow(title=title, subtitle=subtitle)
    row.set_use_markup(False)
    return row

def _short(value, limit=80):
    text = variable_module.secret_display(value)
    return text if len(text) <= limit else text[:limit - 3] + "..."

def _row_text(value):
    """How a list/dictionary row shows an existing value.

    Containers are shown as JSON so nested lists and dictionaries keep
    their shape instead of becoming Python's repr of a string.  A secret is
    shown by its reference key, never by its value, so editing a row does
    not turn the secret into a literal.
    """
    if is_secret(value):
        return secret_key(value)
    if isinstance(value, variable_module.FileValue):
        return variable_module.describe(value)
    if isinstance(value, (dict, list)):
        safe = variable_module.encode_file_values(encode_secret_values(value))
        return json.dumps(safe, ensure_ascii=False)
    return "" if value is None else str(value)

def _new_row_value(text):
    """The value of a row that did not exist before.

    New rows follow the familiar text/number/boolean reading.  A JSON list
    or dictionary is accepted too, so a nested container can be entered
    without a second dialog.
    """
    text = str(text or "").strip()
    if text.lower() == "true":
        return True
    if text.lower() == "false":
        return False
    if text.startswith(("{", "[")):
        try:
            parsed = json.loads(text)
        except (TypeError, ValueError):
            parsed = None
        if isinstance(parsed, (dict, list)):
            return parsed
    try:
        if "." in text or "e" in text.lower():
            return float(text)
        return int(text)
    except ValueError:
        return str(text)

def _row_value(text, original):
    """The value a row now holds, keeping an existing value's kind."""
    if original is _NEW_ROW:
        value = _new_row_value(text)
    elif isinstance(original, variable_module.FileValue):
        # A file leaf is replaced with the file picker, never typed text.
        return original
    elif isinstance(original, (dict, list)):
        if str(text) == _row_text(original):
            return original
        value = variable_module.parse_like(text, original)
    else:
        value = variable_module.parse_like(text, original)
    return decode_secret_values(value)
