# -*- coding: utf-8 -*-
"""Call_Subflow: run an app-level project file as a reusable subflow."""

from webstudio.actions.registry import action
from webstudio.actions.runtime.errors import ControlFlow, FlowResult
from webstudio.actions.runtime.scope import RuntimeScope
from webstudio.actions.spec import ActionSpec, Param, ParamType
from webstudio.secrets import resolve_secret_refs
from webstudio.project.subflows import (
    apply_subflow_inputs, call_argument_problems, find_subflow,
    parse_argument_lines,
)

MAX_SUBFLOW_DEPTH = 32

# The names of the subflows currently running, innermost last.  It is only
# used for the depth limit and for a readable error; the action loop itself is
# single-threaded.
_CALL_STACK = []


def _call_arguments(ctx, subflow):
    try:
        raw = parse_argument_lines(ctx.action.get("arguments", ""))
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    problems = call_argument_problems(subflow, raw)
    if problems:
        raise ValueError(" ".join(problems))
    return apply_subflow_inputs(subflow, raw, ctx.resolve_typed)


def _call_subflow(ctx):
    subflows = getattr(ctx.pw, "subflows", None) or []
    reference = str(ctx.action.get("subflow") or "").strip()
    subflow = find_subflow(subflows, reference)
    if subflow is None:
        raise ValueError(
            f'The subflow "{reference}" is missing from the subflow library. '
            "Import its project file again or choose another subflow.")
    name = str(subflow.get("name") or subflow.get("id") or reference)

    if len(_CALL_STACK) >= MAX_SUBFLOW_DEPTH:
        stack = " -> ".join([*_CALL_STACK, name])
        raise RuntimeError(
            f"Subflow recursion limit ({MAX_SUBFLOW_DEPTH}) reached: {stack}. "
            "Check that the subflow does not call itself without a stop.")
    local = resolve_secret_refs(_call_arguments(ctx, subflow))
    scope = RuntimeScope(local, ctx.runtime_vars, name=name)

    _CALL_STACK.append(name)
    try:
        from webstudio.actions.runtime.interpreter import execute_actions
        driver, result = execute_actions(
            ctx.pw, subflow.get("actions") or [], scope, ctx.driver,
            run_id=ctx.flow.run_id, run_deadline=ctx.flow.run_deadline,
            debug=ctx.flow.debug, depth=ctx.flow.depth + 1,
            path_prefix=ctx.flow.child_path(ctx.index),
            run_report=ctx.flow.run_report)
    finally:
        _CALL_STACK.pop()
    ctx.flow.driver = driver

    if isinstance(result, FlowResult):
        if result.kind is ControlFlow.STOP:
            return FlowResult(ControlFlow.STOP)
        if result.kind in (ControlFlow.BREAK, ControlFlow.CONTINUE):
            raise ValueError(
                f"Subflow '{name}' used {result.kind.value} outside a loop.")

    value = (result.value
             if isinstance(result, FlowResult)
             and result.kind is ControlFlow.RETURN else None)
    if value is not None:
        # A project written before Return became a dictionary may still hand
        # back one scalar.  Keep it available under its old save_to name.
        value = ctx.detach(value)

    destination = str(ctx.action.get("save_to") or "").strip().lstrip("@")
    if destination and value is not None:
        # The returned dictionary is a single value in the caller's output
        # variable.  Never merge its keys into the caller's variables: a
        # returned name must not overwrite an unrelated project variable.
        ctx.runtime_vars[destination] = value
        ctx.notify()
    return None


def _validate_call(action, wanted, variables, subflows=None):
    if wanted is not None and not ({"subflow", "arguments"} & set(wanted)):
        return []
    reference = str(action.get("subflow") or "").strip()
    if not reference:
        return []
    subflow = find_subflow(subflows or [], reference)
    if subflow is None:
        return [f'The subflow "{reference}" is missing from the library.']
    try:
        arguments = parse_argument_lines(action.get("arguments", ""))
    except ValueError as exc:
        return [str(exc)]
    return call_argument_problems(subflow, arguments)


SPEC = ActionSpec(
    "Call_Subflow", "Subflows",
    "Run a subflow project file with editable variable values",
    (
        Param("subflow", "Subflow", ParamType.SELECT,
              options_from="subflows",
              help="The project file to run. Manage the library in Settings."),
        Param("arguments", "Input Values", ParamType.MULTILINE,
              required=False, default="", widget="subflow_arguments",
              placeholder="user_id=@id\nmode=fast",
              help="One variable=value per line. Values may be @variables "
                   "or literals. Variables left out keep the values from "
                   "the subflow project file."),
        Param("save_to", "Output Variable",
              ParamType.VARIABLE, required=False, default="",
              help="The returned dictionary is stored in this variable. It "
                   "is not merged into the caller's variables. Leave empty "
                   "to discard the result."),
    ),
    catalog_summary="Run a subflow project file",
    notes="The subflow runs in its own local variable scope. Its variables "
          "are its inputs, and its Return action produces the dictionary "
          "stored in the output variable.",
)

ACTIONS = [
    action(SPEC, run=_call_subflow, validate=_validate_call),
]
