# -*- coding: utf-8 -*-
"""The intentionally small set of expression functions."""

import json
import re
import time

from webstudio.actions.runtime.expressions.errors import ExpressionEvaluationError
from webstudio.actions.runtime.values import auto_cast


def _number(value, name):
    try:
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, (int, float)):
            return value
        return float(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ExpressionEvaluationError(
            f"{name}() needs a number, got {value!r}") from exc


def _text(value):
    return "" if value is None else str(value)


def _bool(value):
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("", "false", "0", "no", "off", "none", "null"):
            return False
        cast = auto_cast(value)
        return bool(cast)
    return bool(value)


def _json(value):
    try:
        return json.loads(str(value))
    except (TypeError, ValueError) as exc:
        raise ExpressionEvaluationError(f"json() could not parse the text: {exc}") from exc


def _matches(value, pattern):
    try:
        return re.search(str(pattern), _text(value)) is not None
    except re.error as exc:
        raise ExpressionEvaluationError(f"matches() has an invalid pattern: {exc}") from exc


_FUNCTIONS = {
    "len": lambda value: len(value),
    "lower": lambda value: _text(value).lower(),
    "upper": lambda value: _text(value).upper(),
    "trim": lambda value: _text(value).strip(),
    "int": lambda value: int(_number(value, "int")),
    "float": lambda value: float(_number(value, "float")),
    "str": _text,
    "bool": _bool,
    "contains": lambda value, item: item in value,
    "startswith": lambda value, prefix: _text(value).startswith(_text(prefix)),
    "endswith": lambda value, suffix: _text(value).endswith(_text(suffix)),
    "matches": _matches,
    "json": _json,
    "now": lambda: time.strftime("%Y-%m-%dT%H:%M:%S"),
}


def get_function(name):
    """The callable for a function name, or ``None``."""
    return _FUNCTIONS.get(str(name or "").strip().lower())


def function_names():
    """The function names, for help and tests."""
    return tuple(sorted(_FUNCTIONS))
