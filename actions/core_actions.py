# -*- coding: utf-8 -*-
"""Blocks and the core data primitives that share interpreter state."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, chip_color, save_to,
)
from webstudio.actions.registry import action
from webstudio.actions.runtime.conditions import evaluate_condition, run_math
from webstudio.actions.runtime.errors import ControlFlow
from webstudio.actions.runtime.values import (
    coerce_container_key, detach, resolve_reference_keys, resolve_typed,
    set_variable_target, split_set_assignment,
)
from webstudio.variables import reference_parts
from webstudio.variables.references import split_var_path
from webstudio.variables.tree import walk_path

SPECS = (
    ActionSpec(
        "Set_Variable", "Variables & Data Handling",
        'Assign a variable, list item, or dictionary key. Write '
        '"name = value", "@list[0] = value", or "@dict[\'key\'] = value". '
        'To copy an item into another variable, write "copy = @list[0]", '
        '"copy = @dict[\'key\']", or read a folder entry with '
        '"copy = @folder[0]".',
        (
            Param(
                "assignment", "Assignment", ParamType.EXPRESSION,
                placeholder='status = active  |  @items[0] = new  |  @data["key"] = value',
                help="Write target = value. A plain name sets a variable; "
                     "@list[0] updates a list item; @dict[\"key\"] adds or "
                     "updates a dictionary key. An index or key may be a "
                     "variable too: @list[@i] and @dict[@key]. Read an item "
                     "into another variable with copy = @list[0] or "
                     "copy = @dict[\"key\"]. "
                     "Negative list indexes count from the end. Nested paths "
                     "such as @data[\"users\"][0][\"name\"] work too. Folder "
                     "variables are read-only; read an entry by index with "
                     "copy = @folder[0] (natural name order), and nested "
                     "folders with copy = @folder[1][0]. Values may be text, "
                     "numbers, true/false, quoted strings, or @variables.",
            ),
        ),
        catalog_summary="Assign a variable, list item, or dictionary key",
    ),
    ActionSpec(
        "Delete_Variable", "Variables & Data Handling",
        "Delete an existing workflow variable",
        (
            Param("variable", "Variable Name to Delete", ParamType.VARIABLE,
                  ref_prefix="@"),
        ),
    ),
    ActionSpec(
        "Math_Operation", "Scripting & Automation",
        "Add, subtract, or multiply numbers and strings",
        (
            Param("assignment", "Assignment", ParamType.EXPRESSION,
                  placeholder="total = @price + 5",
                  help="target = first + second. Only +, - and * are "
                       "supported, with spaces around the operator.",
                  widget="math"),
        ),
    ),
    ActionSpec(
        "Action_Group", "Organization",
        "Group block whose children always run",
        (
            Param("note", "Group Heading", ParamType.MULTILINE,
                  required=False, default="",
                  aliases=("label", "title", "heading"),
                  help="Shown as the row heading. Its children run "
                       "unconditionally."),
            chip_color("Color of the group's chip row."),
        ),
        kind="block", block_role="group",
        notes="The group heading is shown as the row heading and the color "
              "setting chooses the chip color.  Its children run "
              "unconditionally, like an If block that is always true.",
    ),
    ActionSpec(
        "Comment", "Organization",
        "Non-executable comment that does nothing",
        (
            Param("note", "Comment Text", ParamType.MULTILINE,
                  required=False, default="",
                  aliases=("label", "title", "heading", "text"),
                  help="Shown as the row heading. This action does nothing."),
            chip_color("Color of the comment chip."),
        ),
        notes="A comment is documentation only. It has no children and does "
              "nothing when the workflow runs.",
    ),
    ActionSpec(
        "If_Condition", "Logic & Control Flow",
        "Conditional branch evaluation block",
        (
            Param("condition", "Condition", ParamType.CONDITION,
                  placeholder="@count > 3",
                  help="left operator right, where operator is "
                       "==, !=, >, <, >= or <=.",
                  widget="condition"),
        ),
        kind="block", block_role="if",
        notes="Holds the actions run when the condition is true.",
    ),
    ActionSpec(
        "Else_Block", "Logic & Control Flow",
        "Fallback branch block",
        (), kind="block", block_role="else",
        notes="Holds the actions run when the preceding If was false.",
    ),
    ActionSpec(
        "Repeat_Loop", "Logic & Control Flow",
        "Repeat nested actions a fixed number of times",
        (
            Param("count", "Number of Repetitions", ParamType.INTEGER,
                  default="1"),
        ),
        kind="block", block_role="loop",
    ),
    ActionSpec(
        "While_Loop", "Logic & Control Flow",
        "Repeat nested actions while condition is true",
        (
            Param("condition", "Condition", ParamType.CONDITION,
                  placeholder="@count < 10",
                  widget="condition"),
        ),
        kind="block", block_role="loop",
    ),
    ActionSpec(
        "Try_Catch", "Logic & Control Flow",
        "Try-catch block for error handling and recovery",
        (
            save_to("Save error message into variable name", accepts=(str,),
                     default="error_message"),
        ),
        kind="block", block_role="try",
        notes="The old unused 'condition' setting was removed from the schema.",
    ),
    ActionSpec(
        "Catch_Block", "Logic & Control Flow",
        "Fallback error handler block",
        (), kind="block", block_role="catch",
    ),
    ActionSpec(
        "Finally_Block", "Logic & Control Flow",
        "Always executed final block",
        (), kind="block", block_role="finally",
    ),
    ActionSpec(
        "Break", "Logic & Control Flow",
        "Break out of current loop or exit block",
        (),
    ),
)

def _action_group(ctx):
    ctx.log(f"[VERBOSE] Action group: {ctx.action.get('note', '')}")
    if ctx.run_children():
        return ControlFlow.BREAK


def _comment(ctx):
    ctx.log(f"[VERBOSE] Comment: {ctx.action.get('note', '')}")


def _set_variable(ctx):
    param = str(ctx.action.get("assignment", ""))
    assignment = split_set_assignment(param)
    if assignment is None:
        raise ValueError(
            f"Set Variable needs 'target = value', got '{param}'")
    target, expression = [part.strip() for part in assignment]
    value = detach(resolve_typed(expression, ctx.runtime_vars, ctx.pw))
    set_variable_target(target, value, ctx.runtime_vars, ctx.pw)
    ctx.notify()
    ctx.log(f"[VERBOSE] @{target.lstrip('@')} = {value!r}")


def _delete_variable(ctx):
    parts = reference_parts(ctx.action.get("variable", ""))
    base = str(parts[0]) if parts else ""
    keys = list(parts[1:]) if parts else []
    if not base:
        raise ValueError("Delete Variable needs a variable path.")
    if base not in ctx.runtime_vars:
        raise KeyError(f"Variable '@{base}' does not exist")
    if not keys:
        del ctx.runtime_vars[base]
    else:
        resolved_keys = resolve_reference_keys(keys, ctx.runtime_vars, ctx.pw)
        container = ctx.runtime_vars[base]
        for path_key in resolved_keys[:-1]:
            container = walk_path(
                container, [coerce_container_key(container, path_key)])
        key = coerce_container_key(container, resolved_keys[-1])
        del container[key]
    ctx.notify()
    shown = "".join(f"[{key!r}]" for key in keys)
    ctx.log(f"[VERBOSE] Deleted '@{base}{shown}'")


def _math_operation(ctx):
    target, result = run_math(
        ctx.action.get("assignment", ""), ctx.runtime_vars, ctx.pw)
    ctx.notify()
    ctx.log(f"[VERBOSE] Math result -> @{target} = {result}")


def _if_condition(ctx):
    ctx.prev_if = evaluate_condition(
        ctx.action.get("condition", ""), ctx.runtime_vars, ctx.pw)
    if ctx.prev_if and ctx.run_children():
        return ControlFlow.BREAK


def _else_block(ctx):
    if ctx.prev_if is None:
        ctx.warn("WARNING: 'Else Block' has no preceding 'If Condition'; skipped.")
    elif ctx.prev_if is False and ctx.run_children():
        return ControlFlow.BREAK
    ctx.prev_if = None


def _repeat_loop(ctx):
    count = ctx.to_int(ctx.res(ctx.action.get("count", "1")))
    for iteration in range(count):
        ctx.log(f"[VERBOSE] Repeat Loop iteration {iteration + 1}/{count}")
        if ctx.check_stop():
            return ControlFlow.STOP
        if ctx.run_children():
            break


def _while_loop(ctx):
    while True:
        if ctx.check_stop():
            return ControlFlow.STOP
        if not evaluate_condition(
                ctx.action.get("condition", ""), ctx.runtime_vars, ctx.pw):
            break
        if ctx.run_children():
            break


def _try_catch(ctx):
    state = {"error": None}
    try:
        if ctx.run_children():
            return ControlFlow.BREAK
    except Exception as exc:
        ctx.driver = getattr(ctx.pw, "active_driver", None) or ctx.driver
        state["error"] = exc
        ctx.runtime_vars[ctx.dest("save_to", "error_message")] = str(exc)
        ctx.notify()
        ctx.log(f"[VERBOSE] Caught exception in Try/Catch: {exc}")
    ctx.prev_try = state


def _catch_block(ctx):
    if ctx.prev_try is None:
        ctx.warn("WARNING: 'Catch Block' has no preceding 'Try / Catch'; skipped.")
    elif ctx.prev_try["error"] is not None and ctx.run_children():
        return ControlFlow.BREAK


def _finally_block(ctx):
    if ctx.prev_try is None:
        ctx.warn("WARNING: 'Finally Block' has no preceding 'Try / Catch'; skipped.")
    elif ctx.run_children():
        return ControlFlow.BREAK


def _break(ctx):
    ctx.log("[VERBOSE] Break executed.")
    return ControlFlow.BREAK


def _validate_math(action, wanted, variables):
    if variables is None or (wanted is not None and "assignment" not in wanted):
        return []
    target = str(action.get("assignment") or "").partition("=")[0]
    target = target.strip().lstrip("@")
    if not target:
        return []
    base, path = split_var_path(target)
    if base not in variables:
        return []
    try:
        value = walk_path(variables[base], path) if path else variables[base]
    except (KeyError, IndexError, TypeError, OSError):
        value = None
    if value is not None and not isinstance(value, (int, float)):
        return [
            f'"Assignment" needs a whole number or decimal variable, but '
            f'"@{target}" is {type(value).__name__}.']
    return []


_RUNNERS = {
    "Action_Group": _action_group,
    "Comment": _comment,
    "Set_Variable": _set_variable,
    "Delete_Variable": _delete_variable,
    "Math_Operation": _math_operation,
    "If_Condition": _if_condition,
    "Else_Block": _else_block,
    "Repeat_Loop": _repeat_loop,
    "While_Loop": _while_loop,
    "Try_Catch": _try_catch,
    "Catch_Block": _catch_block,
    "Finally_Block": _finally_block,
    "Break": _break,
}

_VALIDATORS = {"Math_Operation": _validate_math}

ACTIONS = [
    action(spec, run=_RUNNERS[spec.name], validate=_VALIDATORS.get(spec.name))
    for spec in SPECS
]
