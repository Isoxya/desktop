# -*- coding: utf-8 -*-
"""Stop the workflow when an expression is false."""

from webstudio.actions.registry import action
from webstudio.actions.runtime.expressions import (
    evaluate_expression, validate_expression,
)
from webstudio.actions.spec import ActionSpec, Param, ParamType

SPEC = ActionSpec(
    "Assert_Value", "Logic & Control Flow",
    "Stop the workflow with an assertion error unless an expression is true.",
    (
        Param(
            "expression", "Expression", ParamType.CONDITION,
            placeholder="@count > 0 and @status == active",
            help="Condition that must be true. Use @variables, literals, "
                 "comparisons, and, or, not, parentheses, and the same "
                 "functions as Evaluate_Expression. An empty or invalid "
                 "expression fails the action; it does not silently pass.",
            widget="expression",
        ),
        Param(
            "message", "Failure Message", ParamType.TEXT,
            required=False, default="",
            placeholder="The value was not what this workflow expects",
            help="Text included in the AssertionError when the condition is "
                 "false. Leave empty to use the expression text as the "
                 "message.",
        ),
    ),
    catalog_summary="Fail the workflow unless a condition is true",
    notes="The workflow continues only when Expression evaluates to true; "
          "otherwise the action raises an AssertionError and stops the run "
          "unless an enclosing Try_Catch handles it. Expression is strict: "
          "missing variables, unknown functions, and syntax errors also fail "
          "instead of being treated as false. No result variable is stored. "
          "Use If when false should simply choose another branch.",
)


def run(ctx):
    expression = str(ctx.action.get("expression") or "")
    if not evaluate_expression(
            expression, ctx.runtime_vars, ctx.pw, strict=True):
        message = str(ctx.action.get("message") or "").strip() or expression
        raise AssertionError(message)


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
