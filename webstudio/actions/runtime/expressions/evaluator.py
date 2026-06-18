# -*- coding: utf-8 -*-
"""Evaluate a parsed expression against runtime variables."""

import re

from webstudio.actions.runtime.expressions.errors import (
    ExpressionEvaluationError, ExpressionSyntaxError,
)
from webstudio.actions.runtime.expressions.functions import get_function
from webstudio.actions.runtime.expressions.nodes import (
    Binary, FunctionCall, Literal, Reference, Unary,
)
from webstudio.actions.runtime.expressions.parser import parse_expression
from webstudio.actions.runtime.values import resolve_val


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _text(value):
    return "" if value is None else str(value)


def _truth(value):
    return bool(value)


def _coerce_pair(left, right):
    """Keep the old condition coercion: numeric strings and true/false."""
    if isinstance(left, str):
        left = left.strip()
    if isinstance(right, str):
        right = right.strip()
    if isinstance(left, str) and is_number(right):
        try:
            cast = float(left) if any(c in left for c in ".eE") else int(left)
        except ValueError:
            cast = left
        left = cast if is_number(cast) else left
    elif isinstance(right, str) and is_number(left):
        try:
            cast = float(right) if any(c in right for c in ".eE") else int(right)
        except ValueError:
            cast = right
        right = cast if is_number(cast) else right
    if isinstance(left, bool) and isinstance(right, str) \
            and right.lower() in ("true", "false"):
        right = right.lower() == "true"
    elif isinstance(right, bool) and isinstance(left, str) \
            and left.lower() in ("true", "false"):
        left = left.lower() == "true"
    return left, right


def _compare(operator, left, right, position, text):
    if operator == "contains":
        try:
            return right in left
        except TypeError as exc:
            raise ExpressionEvaluationError(
                "contains needs a string, list, or dictionary on the left",
                position, text) from exc
    if operator == "in":
        try:
            return left in right
        except TypeError as exc:
            raise ExpressionEvaluationError(
                "in needs a string, list, or dictionary on the right",
                position, text) from exc
    if operator == "startsWith":
        return _text(left).startswith(_text(right))
    if operator == "endsWith":
        return _text(left).endswith(_text(right))
    if operator == "matches":
        try:
            return re.search(_text(right), _text(left)) is not None
        except re.error as exc:
            raise ExpressionEvaluationError(
                f"Invalid regular expression: {exc}", position, text) from exc

    left, right = _coerce_pair(left, right)
    try:
        if operator == "==":
            return left == right
        if operator == "!=":
            return left != right
        if operator == ">":
            return left > right
        if operator == "<":
            return left < right
        if operator == ">=":
            return left >= right
        if operator == "<=":
            return left <= right
    except TypeError as exc:
        raise ExpressionEvaluationError(
            f"Cannot compare {type(left).__name__} {operator} "
            f"{type(right).__name__}", position, text) from exc
    raise ExpressionEvaluationError(
        f"Unknown comparison {operator!r}", position, text)


def _arithmetic(operator, left, right, position, text):
    both_numbers = is_number(left) and is_number(right)
    if operator == "+":
        return left + right if both_numbers else _text(left) + _text(right)
    if operator == "-":
        if not both_numbers:
            raise ExpressionEvaluationError(
                f"Subtraction needs two numbers, got {left!r} and {right!r}",
                position, text)
        return left - right
    if operator == "*":
        if both_numbers:
            return left * right
        if isinstance(left, str) and isinstance(right, int) \
                and not isinstance(right, bool):
            return left * right
        if isinstance(right, str) and isinstance(left, int) \
                and not isinstance(left, bool):
            return right * left
        raise ExpressionEvaluationError(
            f"Cannot multiply {left!r} by {right!r}", position, text)
    if operator in ("/", "%"):
        if not both_numbers:
            raise ExpressionEvaluationError(
                f"{operator} needs two numbers, got {left!r} and {right!r}",
                position, text)
        if right == 0:
            raise ExpressionEvaluationError(
                "Division by zero", position, text)
        return left / right if operator == "/" else left % right
    raise ExpressionEvaluationError(
        f"Unknown operator {operator!r}", position, text)


def _number(value, operator, position, text):
    if is_number(value):
        return value
    if isinstance(value, str):
        try:
            return float(value) if any(c in value for c in ".eE") else int(value)
        except ValueError:
            pass
    raise ExpressionEvaluationError(
        f"Unary {operator} needs a number, got {value!r}", position, text)


def evaluate_node(node, runtime_vars, parent_window=None, strict=False,
                  text=None):
    """Evaluate one AST node."""
    if isinstance(node, Literal):
        return node.value
    if isinstance(node, Reference):
        try:
            return resolve_val(
                node.text, runtime_vars, parent_window, strict=strict)
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ExpressionEvaluationError(
                str(exc), node.position, text) from exc
    if isinstance(node, Unary):
        value = evaluate_node(
            node.operand, runtime_vars, parent_window, strict, text)
        if node.operator == "not":
            return not _truth(value)
        number = _number(value, node.operator, node.position, text)
        return number if node.operator == "+" else -number
    if isinstance(node, FunctionCall):
        function = get_function(node.name)
        if function is None:
            raise ExpressionEvaluationError(
                f"Unknown function {node.name!r}", node.position, text)
        arguments = [
            evaluate_node(item, runtime_vars, parent_window, strict, text)
            for item in node.arguments
        ]
        try:
            return function(*arguments)
        except ExpressionEvaluationError:
            raise
        except (TypeError, ValueError, KeyError, IndexError) as exc:
            raise ExpressionEvaluationError(
                f"{node.name}() failed: {exc}", node.position, text) from exc
    if isinstance(node, Binary):
        if node.operator == "and":
            left = evaluate_node(
                node.left, runtime_vars, parent_window, strict, text)
            if not _truth(left):
                return False
            return _truth(evaluate_node(
                node.right, runtime_vars, parent_window, strict, text))
        if node.operator == "or":
            left = evaluate_node(
                node.left, runtime_vars, parent_window, strict, text)
            if _truth(left):
                return True
            return _truth(evaluate_node(
                node.right, runtime_vars, parent_window, strict, text))
        left = evaluate_node(
            node.left, runtime_vars, parent_window, strict, text)
        right = evaluate_node(
            node.right, runtime_vars, parent_window, strict, text)
        if node.operator in {
                "==", "!=", ">", "<", ">=", "<=", "contains", "in",
                "startsWith", "endsWith", "matches"}:
            return _compare(
                node.operator, left, right, node.position, text)
        return _arithmetic(
            node.operator, left, right, node.position, text)
    raise ExpressionEvaluationError(
        "Unknown expression node", 0, text)


def evaluate_expression(expression, runtime_vars, parent_window=None,
                        strict=False):
    """Parse and evaluate expression text."""
    text = str(expression or "")
    tree = parse_expression(text)
    return evaluate_node(tree, runtime_vars, parent_window, strict, text)


def validate_expression(expression):
    """Return an error sentence for invalid text, or ``None``."""
    try:
        parse_expression(expression)
    except ExpressionSyntaxError as exc:
        return str(exc)
    return None
