# -*- coding: utf-8 -*-
"""Resolve variable-path settings that may be ``= expression`` values.

A plain setting is a variable path and keeps its historical meaning.  When the
value starts with ``=`` the rest is a normal workflow expression; its result is
read as the path.  The expression is resolved at run time, so a path may depend
on the current loop index or another variable.
"""

from webstudio.actions.runtime.expressions import (
    evaluate_expression, validate_expression,
)
from webstudio.variables.references import reference_parts


def is_dynamic_path(value):
    """Whether ``value`` is an expression that computes a variable path."""
    return isinstance(value, str) and value.strip().startswith("=")


def _validate_path(path):
    path = str(path or "").strip().lstrip("@")
    if not path:
        raise ValueError(
            "The expression did not produce a variable path.")
    if any(character.isspace() for character in path):
        raise ValueError(
            f"The expression produced an invalid variable path: {path!r}.")
    parts = reference_parts(path)
    if not parts or not str(parts[0]).strip():
        raise ValueError(
            f"The expression produced an invalid variable path: {path!r}.")
    return path


def resolve_variable_path(value, runtime_vars, parent_window=None):
    """Return the variable path named by ``value``.

    Plain values are only stripped of their optional leading ``@``.  A dynamic
    value is evaluated with the current runtime variables.  Invalid expression
    text or a result that is not a path raises ``ValueError`` with a sentence
    the dialog or journal can show.
    """
    text = str(value or "").strip()
    if not is_dynamic_path(text):
        return text.lstrip("@")
    expression = text[1:].strip()
    if not expression:
        raise ValueError(
            "A dynamic variable path needs an expression after '='.")
    try:
        result = evaluate_expression(expression, runtime_vars, parent_window)
    except Exception as exc:
        raise ValueError(
            f"The variable-path expression could not be evaluated: {exc}"
        ) from exc
    return _validate_path(result)


def validate_variable_path_expression(value):
    """Return an error sentence for an invalid dynamic path, or ``""``."""
    text = str(value or "").strip()
    if not is_dynamic_path(text):
        return ""
    expression = text[1:].strip()
    if not expression:
        return "A dynamic variable path needs an expression after '='."
    problem = validate_expression(expression)
    if problem:
        return f"The path expression is invalid: {problem}"
    return ""


def resolve_variable_params(action, spec, runtime_vars, parent_window=None):
    """Return ``action`` with every dynamic variable setting resolved.

    Actions receive ordinary variable paths, so handlers do not each need to
    know about ``= expression`` values.  A new dictionary is returned only
    when something changed; otherwise the original action is reused.
    """
    from webstudio.actions.spec import ParamType

    if spec is None or not isinstance(action, dict):
        return action
    resolved = None
    for param in spec.params_with_retry:
        if param.type is not ParamType.VARIABLE:
            continue
        value = action.get(param.key)
        if not is_dynamic_path(value):
            continue
        if resolved is None:
            resolved = dict(action)
        path = resolve_variable_path(value, runtime_vars, parent_window)
        if param.ref_prefix == "@":
            # Variable settings with an "@" prefix keep that spelling so
            # handlers that distinguish a variable from a literal path see
            # the resolved reference, not just its bare name.
            path = "@" + path.lstrip("@")
        resolved[param.key] = path
    return action if resolved is None else resolved


__all__ = [
    "is_dynamic_path", "resolve_variable_path",
    "resolve_variable_params", "validate_variable_path_expression",
]
