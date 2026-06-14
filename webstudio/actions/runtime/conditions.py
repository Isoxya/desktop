# -*- coding: utf-8 -*-
"""Conditions and arithmetic expressions."""

from webstudio.actions.runtime.expressions import evaluate_expression
from webstudio.actions.runtime.values import (
    set_variable_target, split_set_assignment,
)


def evaluate_condition(condition, runtime_vars, parent_window):
    """Evaluate a condition expression."""
    return bool(evaluate_expression(
        condition, runtime_vars, parent_window, strict=False))


def run_math(expression, runtime_vars, parent_window):
    """Evaluate ``target = expression`` and write the result."""
    assignment = split_set_assignment(str(expression or ""))
    if assignment is None:
        raise ValueError(
            f"Invalid math expression '{expression}'. Expected: target = a + b")
    target, expr = [part.strip() for part in assignment]
    result = evaluate_expression(
        expr, runtime_vars, parent_window, strict=False)
    set_variable_target(
        target, result, runtime_vars, parent_window,
        action_name="Math Operation")
    return target.lstrip("@"), result
