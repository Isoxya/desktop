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
    "Evaluate a safe expression and store its result in a workflow variable.",
    (
        Param(
            "expression", "Expression", ParamType.EXPRESSION,
            placeholder='1 + 2  |  @count + 1  |  lower(@name)',
            help="An expression built from @variables, numbers, quoted text, "
                 "true/false/null, arithmetic, comparisons, and the functions "
                 "len, lower, upper, trim, int, float, str, bool, contains, "
                 "startswith, endswith, matches, json, and now. Use and, or, "
                 "not, parentheses, and operators such as +, -, *, /, %, ==, "
                 "!=, >, <, >=, <=. Bare words are literal text; unknown "
                 "variables or functions stop the workflow.",
            widget="expression",
        ),
        save_to("Save result into variable name", default="result"),
    ),
    catalog_summary="Evaluate an expression and save the result",
    notes="Stores the result in 'result' by default, replacing an existing "
          "variable with that name; set Save result into variable name to "
          "choose another. The result keeps its type, so arithmetic and "
          "comparisons can produce numbers or booleans and functions can "
          "return lists or dictionaries. This is a safe expression evaluator, "
          "not Python; use Run_Python_Code for imports, loops, or arbitrary "
          "code. Syntax errors, missing variables, and function errors fail "
          "the action.",
)


def run(ctx):
    value = evaluate_expression(
        ctx.action.get("expression", ""), ctx.runtime_vars, ctx.pw,
        strict=True)
    target = ctx.dest("save_to", "result")
    ctx.runtime_vars[target] = ctx.detach(value)
    ctx.notify()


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
