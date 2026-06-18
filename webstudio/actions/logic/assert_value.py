# -*- coding: utf-8 -*-
"""Stop the workflow when an expression is false."""

from webstudio.actions.registry import action
from webstudio.actions.runtime.expressions import (
    evaluate_expression, validate_expression,
)
from webstudio.actions.spec import ActionSpec, Param, ParamType

SPEC = ActionSpec(
    "Assert_Value", "Logic & Control Flow",
    "Fail the workflow when an expression is false",
    (
        Param(
            "expression", "Expression", ParamType.CONDITION,
            placeholder="@count > 0 and @status == active",
            help="The workflow continues only when this expression is true.",
            widget="expression",
        ),
        Param(
            "message", "Failure Message", ParamType.TEXT,
            required=False, default="",
            placeholder="The value was not what this workflow expects",
            help="Shown when the assertion fails. Empty uses the expression.",
        ),
    ),
)


def run(ctx):
    expression = str(ctx.action.get("expression") or "")
    if not evaluate_expression(
            expression, ctx.runtime_vars, ctx.pw, strict=True):
        message = str(ctx.action.get("message") or "").strip() or expression
        raise AssertionError(message)
    ctx.log(f"[VERBOSE] Assertion passed: {expression}")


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


ACTION = action(SPEC, run=run, validate=validate)
