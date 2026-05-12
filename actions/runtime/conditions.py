# -*- coding: utf-8 -*-
"""Comparisons for If/While and the arithmetic of Math Operation."""

import re

from webstudio.actions.runtime.logging import log_verbose
from webstudio.actions.runtime.values import (
    auto_cast, classify_expr, resolve_val, set_variable_target,
)

COMPARISON_RE = re.compile(r"^\s*(.+?)\s+(==|!=|>=|<=|>|<)\s+(.+?)\s*$", re.S)
_INT_RE = re.compile(r"^[+-]?\d+$")
_FLOAT_RE = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$")


def is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)

def coerce_operands(left, right, right_kind):
    if isinstance(left, str):
        left = left.strip()
    if isinstance(right, str):
        right = right.strip()
        if right_kind == "bare":
            right = None if right.lower() == "none" else auto_cast(right)

    # number vs numeric string -> compare as numbers
    if isinstance(left, str) and is_number(right):
        cast = auto_cast(left)
        left = cast if is_number(cast) else left
    elif isinstance(right, str) and is_number(left):
        cast = auto_cast(right)
        right = cast if is_number(cast) else right

    # bool vs "true"/"false" text
    if isinstance(left, bool) and isinstance(right, str) and right.lower() in ("true", "false"):
        right = right.lower() == "true"
    elif isinstance(right, bool) and isinstance(left, str) and left.lower() in ("true", "false"):
        left = left.lower() == "true"
    return left, right

def evaluate_condition(condition, runtime_vars, parent_window):
    m = COMPARISON_RE.match(condition or "")
    if not m:
        raise ValueError(f"Invalid condition '{condition}'. Expected: <value> <==|!=|>|<|>=|<=> <value>")
    left_expr, op, right_expr = m.groups()

    left = resolve_val(left_expr, runtime_vars, parent_window)
    right = resolve_val(right_expr, runtime_vars, parent_window)
    left, right = coerce_operands(left, right, classify_expr(right_expr, runtime_vars))

    try:
        if op == "==":
            result = left == right
        elif op == "!=":
            result = left != right
        elif op == ">":
            result = left > right
        elif op == "<":
            result = left < right
        elif op == ">=":
            result = left >= right
        else:
            result = left <= right
    except TypeError:
        raise TypeError(f"Cannot compare {type(left).__name__} {op} {type(right).__name__}: {left!r} {op} {right!r}")

    log_verbose(parent_window, f"[VERBOSE] Condition: {left!r} [{type(left).__name__}] {op} {right!r} [{type(right).__name__}] -> {result}")
    return result

def to_num(x):
    if is_number(x):
        return x
    if isinstance(x, str):
        s = x.strip()
        if _INT_RE.match(s):
            return int(s)
        if _FLOAT_RE.match(s):
            return float(s)
        return x
    return str(x)

def run_math(expression, runtime_vars, parent_window):
    if "=" not in expression:
        raise ValueError(f"Invalid math expression '{expression}'. Expected: target = a + b")
    target, expr = [p.strip() for p in expression.split("=", 1)]

    for op in ("+", "-", "*"):
        if f" {op} " in expr:
            left, right = [x.strip() for x in expr.split(f" {op} ", 1)]
            break
    else:
        raise ValueError(f"Invalid math expression '{expression}'. Use '+', '-' or '*' with spaces around it.")

    v1 = to_num(resolve_val(left, runtime_vars, parent_window))
    v2 = to_num(resolve_val(right, runtime_vars, parent_window))
    both_num = is_number(v1) and is_number(v2)

    if op == "+":
        result = v1 + v2 if both_num else str(v1) + str(v2)
    elif op == "-":
        if not both_num:
            raise TypeError(f"Subtraction needs two numbers, got {v1!r} and {v2!r}")
        result = v1 - v2
    else:
        if not (both_num or (isinstance(v1, str) and isinstance(v2, int)) or (isinstance(v1, int) and isinstance(v2, str))):
            raise TypeError(f"Cannot multiply {v1!r} by {v2!r}")
        result = v1 * v2
    set_variable_target(
        target, result, runtime_vars, parent_window,
        action_name="Math Operation")
    return target.lstrip("@"), result
