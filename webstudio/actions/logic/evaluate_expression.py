# -*- coding: utf-8 -*-
"""Evaluate a safe expression and save the result."""

from webstudio.actions.registry import action
from webstudio.actions.runtime.expressions import (
    evaluate_expression, validate_expression,
)
from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, save_to,
)

SPEC = ActionSpec(
    "Evaluate_Expression", "Logic & Control Flow",
    "Evaluate a safe expression and save its result",
    (
        Param(
            "expression", "Expression", ParamType.EXPRESSION,
            placeholder='@count + 1  |  lower(@name)  |  @items[0]',
            help="Use @variables, numbers, strings, true/false/null, "
                 "arithmetic, comparisons, and functions such as len, "
                 "lower, upper, trim, int, float, str, bool, contains, "
                 "startsWith, endsWith, matches, json, and now.",
            widget="expression",
        ),
        save_to("Save result into variable name", default="result"),
    ),
)


def run(ctx):
    value = evaluate_expression(
        ctx.action.get("expression", ""), ctx.runtime_vars, ctx.pw,
        strict=True)
    target = ctx.dest("save_to", "result")
    ctx.runtime_vars[target] = ctx.detach(value)
    ctx.notify()
    ctx.log(f"[VERBOSE] @{target} = {value!r}")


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
