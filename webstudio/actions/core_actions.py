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
from webstudio.settings.execution import execution_config
from webstudio.utils.paths import folder_entries
from webstudio.variables import reference_parts, type_label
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
        "Set_Variable", "Variables & Data",
        "Assign a value to a workflow variable or to an item addressed by a "
        "list index, dictionary key, or nested path. The target is written "
        "in place, and copying an existing item uses the same target = value "
        "syntax.",
        (
            Param(
                "assignment", "Assignment", ParamType.EXPRESSION,
                placeholder='status = active  |  @items[0] = new  |  @data["key"] = value',
                help="Write target = value. A plain name creates or replaces "
                     "a variable; @list[0] updates a list item; "
                     "@dict[\"key\"] adds or updates a dictionary key. "
                     "Indexes and keys may be @variables, as in @list[@i] or "
                     "@dict[@key]. Read an item into another variable with "
                     "copy = @list[0], copy = @dict[\"key\"], or "
                     "copy = @folder[0]. Negative list indexes count from the "
                     "end, and nested paths such as "
                     "@data[\"users\"][0][\"name\"] work. Values may be "
                     "text, numbers, true/false, quoted strings, or "
                     "@variables. Folder variables are read-only; copy an "
                     "entry by index in natural name order instead of "
                     "assigning to it.",
            ),
        ),
        catalog_summary="Assign a variable, list item, or dictionary key",
        notes="The value is the text after the first = that is outside "
              "quotes and brackets. An unquoted true/false or number becomes "
              "a boolean or number, quoted text stays text, and a name that "
              "matches an existing variable or starts with @ is copied. List "
              "indexes are zero-based; a negative index counts from the end. "
              "Folder variables are read-only, so read an entry with "
              "name = @folder[0] instead. Inside a subflow, an item of a "
              "caller-owned container cannot be changed; copy the container "
              "into a local variable first.",
    ),
    ActionSpec(
        "Delete_Variable", "Variables & Data",
        "Remove a workflow variable, or one list item or dictionary key "
        "addressed by a variable path.",
        (
            Param("variable", "Variable or Item to Delete", ParamType.VARIABLE,
                  ref_prefix="@", placeholder="@items",
                  help="Variable path to remove, such as @items, @items[0], "
                       "or @data[\"key\"]. The base variable must already "
                       "exist; a missing variable, index, or key raises an "
                       "error. An index or key may be an @variable. This "
                       "action removes workflow data only, not files or "
                       "folders."),
        ),
        catalog_summary="Delete a variable or one list/dictionary item",
        notes="The setting is a variable path, not an expression: @items "
              "removes the whole variable, @items[0] removes one list item, "
              "and @data[\"key\"] removes one dictionary key. List indexes "
              "are zero-based, and an index or key may be an @variable. The "
              "action fails when the base variable or path does not exist. "
              "Inside a subflow, a variable owned by the caller cannot be "
              "deleted.",
    ),
    ActionSpec(
        "Math_Operation", "Variables & Data",
        "Evaluate an arithmetic or text expression and store the result in a "
        "variable or container item. The target uses the same target = "
        "expression syntax as Set Variable.",
        (
            Param("assignment", "Assignment", ParamType.EXPRESSION,
                  placeholder="total = (@price + 5) * 2",
                  help="Write target = expression. Supports +, -, *, /, %, "
                       "parentheses, unary signs, @variables, and expression "
                       "functions such as len(), lower(), upper(), trim(), "
                       "int(), float(), str(), bool(), contains(), "
                       "startswith(), endswith(), matches(), json(), and "
                       "now(). + concatenates text when either side is not a "
                       "number, and * can repeat text by a whole number; / "
                       "and % need two numbers and fail on zero. Validation "
                       "rejects a target whose current value is a list, "
                       "dictionary, or other non-text/number value.",
                  widget="assignment"),
        ),
        catalog_summary="Calculate and save a value",
        notes="The expression is evaluated and written to a plain variable, "
              "list item, or dictionary key, replacing any previous value. "
              "The target is created when it does not exist, but an indexed "
              "target needs its base variable to exist. Division / always "
              "produces a decimal. For text concatenation or type checks, "
              "use String_Operation instead; for assignments without "
              "calculation, use Set_Variable. A legacy fallback keeps older "
              "target = a + b projects working when the expression parser "
              "rejects the text.",
    ),
    ActionSpec(
        "Action_Group", "Organization",
        "Group related child actions under a colored, named heading. The "
        "group has no condition or scope, and its children run in order "
        "whenever the group is reached.",
        (
            Param("note", "Group Heading", ParamType.MULTILINE,
                  required=False, default="",
                  aliases=("label", "title", "heading"),
                  placeholder="Log in and open the dashboard",
                  help="Optional heading shown on the group row. It is "
                       "display text only, is not evaluated, and does not "
                       "change execution. Leave empty for an unlabeled "
                       "group."),
            chip_color("Background color of the group's chip row. It is "
                       "display only and does not affect execution."),
        ),
        kind="block", block_role="group",
        catalog_summary="Run grouped child actions under a heading",
        notes="Use it to organize related actions under a heading and chip "
              "color; it adds no condition, variable scope, or output. "
              "Children run in order whenever the group is reached, and a "
              "Break, Continue, Return, or Stop from a child propagates out "
              "of the group. The group may sit between Try_Catch and its "
              "Catch or Finally without ending that try group.",
    ),
    ActionSpec(
        "Comment", "Organization",
        "Show a non-executable note in the workflow. A comment has no "
        "children and does nothing when the workflow runs.",
        (
            Param("note", "Comment Text", ParamType.MULTILINE,
                  required=False, default="",
                  aliases=("label", "title", "heading", "text"),
                  placeholder="Wait for the invoice page before reading totals",
                  help="Comment text shown as the row heading. It may use "
                       "several lines and is never evaluated. Leaving it "
                       "empty still creates a visible but blank comment."),
            chip_color("Background color of the comment chip. It is display "
                       "only and does not affect execution."),
        ),
        catalog_summary="Show a note without running anything",
        notes="A comment is documentation only: it never runs, has no "
              "children, and produces no output. Its text is shown as the "
              "row heading, and the chip color is display only. It may sit "
              "between Try_Catch and its Catch or Finally without ending "
              "that try group.",
    ),
    ActionSpec(
        "If_Condition", "Logic & Control Flow",
        "Evaluate a condition and run the child actions only when it is "
        "true. The result controls the following Else If and Else siblings.",
        (
            Param("condition", "Condition", ParamType.CONDITION,
                  placeholder="@count > 3 and @status == active",
                  help="Expression evaluated as true or false, for example "
                       "@count > 3 and @status == active. Supports ==, !=, "
                       ">, <, >=, <=, and, or, not, parentheses, contains, "
                       "startsWith, endsWith, matches, and in. Unquoted words "
                       "are text, so quote text that contains spaces or "
                       "operator words. A missing @variable is kept as its "
                       "literal text, so verify that it exists.",
                  widget="expression"),
        ),
        kind="block", block_role="if",
        catalog_summary="Run child actions when a condition is true",
        notes="Children are optional and run in order only when the "
              "condition evaluates true. A following Else If or Else Block "
              "must be a sibling at the same level; only the first true "
              "branch in the chain runs, and an unrelated action ends the "
              "chain. A malformed condition fails the run with an error, "
              "while a missing @variable is treated as literal text. The "
              "action has no output variable; use Set_Variable in a branch "
              "to save a result.",
    ),
    ActionSpec(
        "Else_If", "Logic & Control Flow",
        "Add another branch to an If chain. It runs its children only when "
        "every earlier branch was false and its own condition is true.",
        (
            Param("condition", "Condition", ParamType.CONDITION,
                  placeholder="@status == active",
                  help="Expression checked only when the preceding If and "
                       "Else If branches were false. It uses the same syntax "
                       "as If Condition: comparisons, and/or/not, "
                       "parentheses, contains, startsWith, endsWith, "
                       "matches, and in. It is not evaluated when an earlier "
                       "branch already ran.",
                  widget="expression"),
        ),
        kind="block", block_role="else_if",
        catalog_summary="Add a conditional branch to an If chain",
        notes="Place it as the next sibling after If_Condition or another "
              "Else_If; only organization actions such as Action_Group and "
              "Comment may sit between them. It evaluates its condition only "
              "while the chain is still false and runs its children when "
              "true. If there is no preceding If, it prints a warning and is "
              "skipped. Use a final Else_Block for the fallback branch.",
    ),
    ActionSpec(
        "Else_Block", "Logic & Control Flow",
        "Run its child actions when every condition in the preceding If "
        "chain was false. It is the fallback branch and has no condition of "
        "its own.",
        (), kind="block", block_role="else",
        catalog_summary="Run child actions when the If chain is false",
        notes="Place it as the last sibling in an If/Else If chain; it runs "
              "only if every earlier condition in the chain was false. It "
              "has no condition or output variable. If there is no preceding "
              "If, it prints a warning and is skipped. Only the branch that "
              "runs has an effect; the other branches are skipped.",
    ),
    ActionSpec(
        "Repeat_Loop", "Logic & Control Flow",
        "Run its child actions a fixed number of times. The count is read "
        "once before the first iteration, and a zero or negative count runs "
        "the body no times.",
        (
            Param("count", "Number of Repetitions", ParamType.INTEGER,
                  default="1", placeholder="3",
                  help="Whole number of repetitions, for example 3, or an "
                       "@variable holding one. The value is read once before "
                       "the loop starts; negative values are treated as 0, "
                       "so no iteration runs. Limited by Maximum Loop "
                       "Iterations in Preferences, where 0 means no limit."),
        ),
        kind="block", block_role="loop",
        catalog_summary="Run child actions a fixed number of times",
        notes="Children run in order on each iteration, and the count is "
              "read again only when the loop action is reached again. Break "
              "stops this loop, Continue skips to the next iteration, and "
              "Return or Stop unwinds immediately. A negative count runs "
              "zero times. The maximum Loop Iterations setting (default "
              "10000) applies; 0 disables the limit.",
    ),
    ActionSpec(
        "While_Loop", "Logic & Control Flow",
        "Run its child actions repeatedly while a condition stays true, "
        "checking the condition before every iteration.",
        (
            Param("condition", "Condition", ParamType.CONDITION,
                  placeholder="@count < 10",
                  help="Expression checked before each iteration, for "
                       "example @count < 10. Supports comparisons, "
                       "and/or/not, parentheses, contains, startsWith, "
                       "endsWith, matches, and in, plus @variables. The loop "
                       "ends when it evaluates false; a malformed expression "
                       "stops the run with an error. A missing @variable is "
                       "treated as literal text.",
                  widget="expression"),
        ),
        kind="block", block_role="loop",
        catalog_summary="Repeat child actions while a condition is true",
        notes="The condition is checked before every iteration, so a "
              "condition that starts false runs the body zero times. "
              "Children run in order; Break stops this loop, Continue jumps "
              "back to the condition, and Return or Stop unwinds "
              "immediately. Change a variable inside the body so the "
              "condition can become false. The maximum Loop Iterations "
              "setting (default 10000) applies; 0 disables the limit.",
    ),
    ActionSpec(
        "For_Each", "Logic & Control Flow",
        "Run its child actions once for each item of a list, dictionary, "
        "folder, or inclusive number range, exposing the current item and "
        "position as variables.",
        (
            Param("source", "Source", ParamType.TEXT,
                  placeholder="@items  |  1..10  |  /home/me/invoices",
                  help="The collection to iterate: an @variable holding a "
                       "list, dictionary, or folder path, a literal folder "
                       "path, or a start..end range such as 1..10. In Auto, "
                       "text matching start..end is a range, including text "
                       "held in an @variable, and an existing folder path is "
                       "read as folder entries. Number range mode accepts "
                       "only the literal start..end form, not an @variable."),
            Param("mode", "Source Type", ParamType.SELECT,
                  options=FOR_EACH_MODES, default="Auto",
                  help="Auto detects lists, dictionaries, folders, and "
                       "ranges. List items gives each list value; Dictionary "
                       "values gives each value with its key; Dictionary "
                       "keys gives each key; Folder entries gives each child "
                       "path; Number range iterates inclusive start..end, "
                       "counting downward when start is greater than end."),
            Param("item_var", "Item Variable", ParamType.VARIABLE,
                  default="item", ref_prefix="@", placeholder="item",
                  help="Variable that receives each value, dictionary value, "
                       "folder path, or range number; in Dictionary keys "
                       "mode it receives the key. The name is stored "
                       "without @. An existing variable with this name is "
                       "replaced on every iteration."),
            Param("index_var", "Index Variable (optional)",
                  ParamType.VARIABLE, required=False, default="",
                  ref_prefix="@", placeholder="index",
                  help="Optional variable that receives the zero-based "
                       "position of each iteration. Leave empty to skip it. "
                       "For dictionary modes this is the order position, not "
                       "the dictionary key."),
            Param("key_var", "Key Variable (optional)",
                  ParamType.VARIABLE, required=False, default="",
                  ref_prefix="@", placeholder="key",
                  help="Optional variable that receives the current "
                       "dictionary key. For lists, folders, and ranges it "
                       "receives the same zero-based index as Index "
                       "Variable. Leave empty to skip it."),
        ),
        kind="block", block_role="loop",
        catalog_summary="Repeat child actions for each item in a collection",
        notes="Auto mode treats a list or tuple as list items, a dictionary "
              "as dictionary values, a start..end text as an inclusive "
              "number range, and an existing folder path as folder entries. "
              "Set Source Type explicitly to iterate dictionary keys or to "
              "force a mode. Item, index, and key variables are overwritten "
              "on each iteration, and item receives a detached copy so "
              "changing it does not change the source. Folder entries are "
              "full child paths in natural name order and include files and "
              "folders. Break stops this loop only, Continue moves to the "
              "next item, and Return or Stop unwinds immediately; the loop "
              "iteration limit still applies.",
    ),
    ActionSpec(
        "Break", "Logic & Control Flow",
        "Exit the innermost enclosing loop and continue with the action "
        "after that loop.",
        (),
        catalog_summary="Exit the current loop",
        notes="Place it inside Repeat Loop, While Loop, or For Each, "
              "including inside nested If or group blocks in that loop. It "
              "stops only the innermost loop; outer loops continue with "
              "their next iteration. Finally blocks of enclosing Try blocks "
              "still run during the exit. Outside a loop it unwinds the whole "
              "run, and in a called subflow that is an error.",
    ),
    ActionSpec(
        "Continue", "Logic & Control Flow",
        "Skip the rest of the current loop iteration and start the next "
        "iteration.",
        (),
        catalog_summary="Skip to the next loop iteration",
        notes="Place it inside Repeat Loop, While Loop, or For Each, "
              "including inside nested If or group blocks in that loop. It "
              "affects only the innermost loop: the rest of the current "
              "iteration is skipped, then the loop count, condition, or next "
              "item is evaluated normally. Finally blocks of enclosing Try "
              "blocks still run while unwinding. Outside a loop it unwinds "
              "the whole run, and in a called subflow that is an error.",
    ),
    ActionSpec(
        "Return", "Subflows",
        "End the current subflow and return a dictionary of selected local "
        "variables to its caller.",
        (
            Param("variables", "Variables to Return", ParamType.MULTILINE,
                  required=False, default="", aliases=("value",),
                  widget="variables", placeholder="sum, status",
                  help="Names of local variables to include in the returned "
                       "dictionary, separated by commas or new lines. Names "
                       "are stored without @. Leave empty to return every "
                       "local variable. A named variable that does not exist "
                       "when Return runs causes an error. The caller stores "
                       "the whole dictionary in its Output Variable."),
        ),
        catalog_summary="Return values from a subflow",
        notes="Use it inside a subflow run by Call_Subflow; the caller "
              "receives one dictionary in its Output Variable, and the "
              "returned names are not merged into the caller's variables. "
              "An empty setting returns every local variable, including "
              "inputs and variables set by the body. Every named variable "
              "must exist when Return runs, otherwise the action fails. "
              "Actions after Return do not run, but Finally blocks of "
              "enclosing Try blocks still run. Outside a subflow, Return "
              "ends the run and the dictionary is discarded.",
    ),
)

def _action_group(ctx):
    result = ctx.run_children()
    if result is not None:
        return result


def _comment(ctx):
    pass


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


def _math_operation(ctx):
    target, result = run_math(
        ctx.action.get("assignment", ""), ctx.runtime_vars, ctx.pw)
    ctx.notify()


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
    config = execution_config(ctx.pw)
    try:
        return max(0, int(config.get("max_loop_iterations", 10000)))
    except (TypeError, ValueError):
        return 10000


def _check_loop_limit(ctx, iterations, limit):
    if limit and iterations >= limit:
        raise RuntimeError(
            f"Loop iteration limit ({limit}) reached. Increase "
            "Maximum Loop Iterations in Preferences, or use 0 for no limit.")


def _repeat_loop(ctx):
    count = max(0, ctx.to_int(ctx.res(ctx.action.get("count", "1"))))
    limit = _loop_limit(ctx)
    for iteration in range(count):
        _check_loop_limit(ctx, iteration, limit)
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


def _break(ctx):
    return ControlFlow.BREAK


def _continue(ctx):
    return ControlFlow.CONTINUE


def _return_value(ctx):
    from webstudio.project.subflows import return_dictionary

    value = return_dictionary(
        ctx.runtime_vars, ctx.action.get("variables") or "")
    value = ctx.detach(value)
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
            f'"Assignment" needs a text, whole number, or decimal number '
            f'variable, but "@{target}" has type {type_label(value)}.']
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
