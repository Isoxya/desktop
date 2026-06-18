# -*- coding: utf-8 -*-
"""Blocks and the core data primitives that share interpreter state."""

import os
import re

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, chip_color, save_to,
)
from webstudio.actions.registry import action
from webstudio.actions.runtime.conditions import (
    COMPARISON_RE, evaluate_condition, run_math,
)
from webstudio.actions.runtime.errors import ControlFlow, FlowResult
from webstudio.actions.runtime.expressions import (
    evaluate_expression, validate_expression,
)
from webstudio.actions.runtime.values import (
    coerce_container_key, detach, resolve_reference_keys, resolve_typed,
    set_variable_target, split_set_assignment,
)
from webstudio.utils.paths import folder_entries
from webstudio.variables import reference_parts
from webstudio.variables.references import split_var_path
from webstudio.variables.tree import walk_path

FOR_EACH_MODES = (
    "Auto", "List items", "Dictionary values", "Dictionary keys",
    "Folder entries", "Number range",
)
_RANGE_RE = re.compile(r"^\s*(-?\d+)\s*\.\.\s*(-?\d+)\s*$")
_LEGACY_MATH_RE = re.compile(r"\s[+\-*]\s")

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
        "Calculate with numbers, strings, parentheses, and unary signs",
        (
            Param("assignment", "Assignment", ParamType.EXPRESSION,
                  placeholder="total = (@price + 5) * 2",
                  help="target = expression. Supports +, -, *, /, %, "
                       "parentheses, unary signs, and @variables.",
                  widget="assignment"),
        ),
        catalog_summary="Calculate and save a value",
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
                  placeholder="@count > 3 and @status == active",
                  help="A comparison or a full expression using and, or, "
                       "not, parentheses, contains, startsWith, endsWith, "
                       "matches, and in.",
                  widget="expression"),
        ),
        kind="block", block_role="if",
        notes="Holds the actions run when the condition is true.",
    ),
    ActionSpec(
        "Else_If", "Logic & Control Flow",
        "Additional conditional branch block",
        (
            Param("condition", "Condition", ParamType.CONDITION,
                  placeholder="@status == active",
                  help="Runs when the preceding If and Else If branches "
                       "were false and this condition is true.",
                  widget="expression"),
        ),
        kind="block", block_role="else_if",
        notes="May follow an If or another Else If.",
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
                  help="A comparison or a full expression.",
                  widget="expression"),
        ),
        kind="block", block_role="loop",
    ),
    ActionSpec(
        "For_Each", "Logic & Control Flow",
        "Repeat nested actions for each item in a collection",
        (
            Param("source", "Source", ParamType.TEXT,
                  placeholder="@items  |  1..10  |  @documents",
                  help="A list, dictionary, folder, number range, or "
                       "@variable holding one."),
            Param("mode", "Source Type", ParamType.SELECT,
                  options=FOR_EACH_MODES, default="Auto",
                  help="Auto detects lists, dictionaries, folders, and "
                       "ranges. Pick a type when a dictionary or folder "
                       "needs a specific part."),
            Param("item_var", "Item Variable", ParamType.VARIABLE,
                  default="item", ref_prefix="@",
                  help="Receives each value, dictionary value, folder path, "
                       "or range number."),
            Param("index_var", "Index Variable (optional)",
                  ParamType.VARIABLE, required=False, default="",
                  ref_prefix="@", help="Receives the zero-based position."),
            Param("key_var", "Key Variable (optional)",
                  ParamType.VARIABLE, required=False, default="",
                  ref_prefix="@", help="Receives a dictionary key."),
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
    ActionSpec(
        "Continue", "Logic & Control Flow",
        "Skip to the next loop iteration",
        (),
    ),
    ActionSpec(
        "Return", "Subflows",
        "Return variables from the current subflow",
        (
            Param("variables", "Variables to Return", ParamType.MULTILINE,
                  required=False, default="", aliases=("value",),
                  widget="variables", help="Choose project variables; the caller "
                  "stores them in its output variable."),
        ),
        notes="Only valid inside a subflow; the dictionary is stored in the "
              "caller's output variable.",
    ),
)

def _action_group(ctx):
    ctx.log(f"[VERBOSE] Action group: {ctx.action.get('note', '')}")
    result = ctx.run_children()
    if result is not None:
        return result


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
    if ctx.prev_if:
        result = ctx.run_children()
        if result is not None:
            return result


def _else_if(ctx):
    if ctx.prev_if is None:
        ctx.warn("WARNING: 'Else If' has no preceding 'If Condition'; skipped.")
        return None
    if ctx.prev_if is False:
        ctx.prev_if = evaluate_condition(
            ctx.action.get("condition", ""), ctx.runtime_vars, ctx.pw)
        if ctx.prev_if:
            return ctx.run_children()
    else:
        # Keep the chain closed so a later Else Block still skips.
        ctx.prev_if = True
    return None


def _else_block(ctx):
    if ctx.prev_if is None:
        ctx.warn("WARNING: 'Else Block' has no preceding 'If Condition'; skipped.")
        return None
    should_run = ctx.prev_if is False
    ctx.prev_if = None
    if should_run:
        return ctx.run_children()


def _loop_limit(ctx):
    config = getattr(ctx.pw, "webdriver_config", None) or {}
    try:
        return max(0, int(config.get("max_loop_iterations", 10000)))
    except (TypeError, ValueError):
        return 10000


def _check_loop_limit(ctx, iterations, limit):
    if limit and iterations >= limit:
        raise RuntimeError(
            f"Loop iteration limit ({limit}) reached. Increase "
            "max_loop_iterations in Project Settings, or use 0 for no limit.")


def _repeat_loop(ctx):
    count = max(0, ctx.to_int(ctx.res(ctx.action.get("count", "1"))))
    limit = _loop_limit(ctx)
    for iteration in range(count):
        _check_loop_limit(ctx, iteration, limit)
        ctx.log(f"[VERBOSE] Repeat Loop iteration {iteration + 1}/{count}")
        if ctx.check_stop():
            return ControlFlow.STOP
        result = ctx.run_children()
        kind = _flow_kind(result)
        if kind is ControlFlow.BREAK:
            break
        if kind is ControlFlow.CONTINUE:
            continue
        if kind in (ControlFlow.STOP, ControlFlow.RETURN):
            return result


def _while_loop(ctx):
    limit = _loop_limit(ctx)
    iterations = 0
    while True:
        if ctx.check_stop():
            return ControlFlow.STOP
        if not evaluate_condition(
                ctx.action.get("condition", ""), ctx.runtime_vars, ctx.pw):
            break
        _check_loop_limit(ctx, iterations, limit)
        iterations += 1
        result = ctx.run_children()
        kind = _flow_kind(result)
        if kind is ControlFlow.BREAK:
            break
        if kind is ControlFlow.CONTINUE:
            continue
        if kind in (ControlFlow.STOP, ControlFlow.RETURN):
            return result


def _range_values(source):
    match = _RANGE_RE.match(str(source or ""))
    if not match:
        raise ValueError(
            f"'{source}' is not a number range. Use start..end, for "
            "example 1..10.")
    start, end = int(match.group(1)), int(match.group(2))
    step = 1 if end >= start else -1
    return list(range(start, end + step, step))


def _for_each_items(ctx, source, mode):
    mode = str(mode or "Auto").strip().lower()
    raw = str(source or "").strip()
    if mode in ("number range", "range"):
        return [(index, value) for index, value
                in enumerate(_range_values(raw))]
    if mode in ("folder entries", "folder"):
        folder = ctx.resolve_path(raw)
        if not os.path.isdir(folder):
            raise NotADirectoryError(f"'{folder}' is not a folder")
        return [(index, path) for index, path
                in enumerate(folder_entries(folder))]

    value = ctx.resolve_typed(raw)
    if mode in ("", "auto"):
        if isinstance(value, (list, tuple)):
            mode = "list items"
        elif isinstance(value, dict):
            mode = "dictionary values"
        elif isinstance(value, str) and _RANGE_RE.match(value):
            return [(index, item) for index, item
                    in enumerate(_range_values(value))]
        elif isinstance(value, str) and os.path.isdir(value):
            return [(index, path) for index, path
                    in enumerate(folder_entries(value))]
        else:
            raise TypeError(
                f"'{raw}' is not a list, dictionary, folder, or number "
                "range. Choose a Source Type or use @variable.")

    if mode == "list items":
        if not isinstance(value, (list, tuple)):
            raise TypeError(f"'{raw}' is not a list.")
        return [(index, item) for index, item in enumerate(list(value))]
    if mode == "dictionary values":
        if not isinstance(value, dict):
            raise TypeError(f"'{raw}' is not a dictionary.")
        return list(value.items())
    if mode == "dictionary keys":
        if not isinstance(value, dict):
            raise TypeError(f"'{raw}' is not a dictionary.")
        return [(key, key) for key in list(value.keys())]
    raise ValueError(f"Unknown Source Type '{mode}'.")


def _for_each(ctx):
    source = ctx.action.get("source", "")
    items = _for_each_items(ctx, source, ctx.action.get("mode", "Auto"))
    item_var = ctx.dest("item_var", "item")
    index_var = ctx.dest("index_var", "")
    key_var = ctx.dest("key_var", "")
    limit = _loop_limit(ctx)
    for position, (key, value) in enumerate(items):
        _check_loop_limit(ctx, position, limit)
        if ctx.check_stop():
            return ControlFlow.STOP
        ctx.runtime_vars[item_var] = ctx.detach(value)
        if index_var:
            ctx.runtime_vars[index_var] = position
        if key_var:
            ctx.runtime_vars[key_var] = ctx.detach(key)
        ctx.notify()
        result = ctx.run_children()
        kind = _flow_kind(result)
        if kind is ControlFlow.BREAK:
            break
        if kind is ControlFlow.CONTINUE:
            continue
        if kind in (ControlFlow.STOP, ControlFlow.RETURN):
            return result


def _try_catch(ctx):
    state = {"error": None}
    try:
        result = ctx.run_children()
        if result is not None:
            return result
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
        return None
    if ctx.prev_try["error"] is not None:
        return ctx.run_children()
    return None


def _finally_block(ctx):
    if ctx.prev_try is None:
        ctx.warn("WARNING: 'Finally Block' has no preceding 'Try / Catch'; skipped.")
        return None
    return ctx.run_children()


def _break(ctx):
    ctx.log("[VERBOSE] Break executed.")
    return ControlFlow.BREAK


def _continue(ctx):
    ctx.log("[VERBOSE] Continue executed.")
    return ControlFlow.CONTINUE


def _return_value(ctx):
    from webstudio.project.subflows import return_dictionary

    value = return_dictionary(
        ctx.runtime_vars, ctx.action.get("variables") or "")
    value = ctx.detach(value)
    ctx.log(f"[VERBOSE] Return from subflow with {value!r}")
    return FlowResult(ControlFlow.RETURN, value)


def _flow_kind(result):
    """The control-flow kind of a result from a nested action list."""
    return result.kind if isinstance(result, FlowResult) else result


def _validate_math(action, wanted, variables, subflows=None):
    if wanted is not None and "assignment" not in wanted:
        return []
    raw = str(action.get("assignment") or "")
    assignment = split_set_assignment(raw)
    if assignment is None:
        return ['"Assignment" needs target = expression.']
    expression = assignment[1].strip()
    problem = validate_expression(expression)
    if problem and not _LEGACY_MATH_RE.search(expression):
        return [f'"Assignment" is not a valid expression: {problem}']
    if variables is None:
        return []
    target = assignment[0].strip().lstrip("@")
    if not target:
        return []
    base, path = split_var_path(target)
    if base not in variables:
        return []
    try:
        value = walk_path(variables[base], path) if path else variables[base]
    except (KeyError, IndexError, TypeError, OSError):
        value = None
    if value is not None and not isinstance(value, (int, float, str)):
        return [
            f'"Assignment" needs a text, whole number, or decimal '
            f'variable, but "@{target}" is {type(value).__name__}.']
    return []


def _validate_condition(action, wanted, variables, subflows=None):
    if wanted is not None and "condition" not in wanted:
        return []
    text = str(action.get("condition") or "").strip()
    if not text:
        return []
    problem = validate_expression(text)
    if problem and not COMPARISON_RE.match(text):
        return [f'"Condition" is not a valid expression: {problem}']
    return []


def _validate_for_each(action, wanted, variables, subflows=None):
    keys = {"source", "mode"}
    if wanted is not None and not (wanted & keys):
        return []
    mode = str(action.get("mode") or "Auto").strip().lower()
    source = str(action.get("source") or "").strip()
    if mode in ("number range", "range") and source \
            and not source.startswith("@") and not _RANGE_RE.match(source):
        return ['"Source" must be start..end for a number range.']
    return []


_RUNNERS = {
    "Action_Group": _action_group,
    "Comment": _comment,
    "Set_Variable": _set_variable,
    "Delete_Variable": _delete_variable,
    "Math_Operation": _math_operation,
    "If_Condition": _if_condition,
    "Else_If": _else_if,
    "Else_Block": _else_block,
    "Repeat_Loop": _repeat_loop,
    "While_Loop": _while_loop,
    "For_Each": _for_each,
    "Try_Catch": _try_catch,
    "Catch_Block": _catch_block,
    "Finally_Block": _finally_block,
    "Break": _break,
    "Continue": _continue,
    "Return": _return_value,
}

_VALIDATORS = {
    "Math_Operation": _validate_math,
    "If_Condition": _validate_condition,
    "Else_If": _validate_condition,
    "While_Loop": _validate_condition,
    "For_Each": _validate_for_each,
}

ACTIONS = [
    action(spec, run=_RUNNERS[spec.name], validate=_VALIDATORS.get(spec.name))
    for spec in SPECS
]
