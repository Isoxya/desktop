# -*- coding: utf-8 -*-
"""Shared validation for expression-based action settings."""

from isoxya.actions.runtime.expressions import validate_expression


def validate(action, wanted, variables, subflows=None):
    if wanted is not None and "expression" not in wanted:
        return []
    text = str(action.get("expression") or "").strip()
    if not text:
        return []
    problem = validate_expression(text)
    if problem:
        return [f'"Expression" is not valid: {problem}']
    return []

