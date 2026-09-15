# -*- coding: utf-8 -*-
"""Try, Catch and Finally blocks with structured errors."""

import re
import time

from webstudio.actions.registry import action
from webstudio.actions.runtime.errors import ControlFlow, FlowResult
from webstudio.actions.runtime.execution.errors import (
    as_action_error, matches_error_filter,
)
from webstudio.actions.spec import ActionSpec, Param, ParamType, save_to

# A Finally block may have to release resources after Stop.  It ignores the
# stop flag for this long, then gives up so a broken cleanup cannot hang the
# app forever.
CLEANUP_BUDGET_SECONDS = 5.0


SPECS = (
    ActionSpec(
        "Try_Catch", "Logic & Control Flow",
        "Run child actions and capture any failure so the following Catch and "
        "Finally siblings can handle it. The action itself has no condition "
        "and produces no result when its body succeeds.",
        (
            save_to("Save Error Message Variable", accepts=(str,),
                     default="error_message"),
            Param("save_error_code", "Save Error Code Variable",
                  ParamType.VARIABLE, required=False, accepts=(str,),
                  default="", placeholder="error_code",
                  help="Optional variable that receives the stable error code, "
                       "such as index_out_of_range or timeout. The name is "
                       "stored without @. Leave empty to skip saving the "
                       "code; the other error variables are saved "
                       "independently."),
            Param("save_error_details", "Save Error Details Variable",
                  ParamType.VARIABLE, required=False, accepts=(dict,),
                  default="", placeholder="error_details",
                  help="Optional variable that receives a dictionary with the "
                       "failing action's name, action_id, and index, plus any "
                       "extra details the failing action reported. The name "
                       "is stored without @. Leave empty to skip saving the "
                       "details."),
        ),
        kind="block", block_role="try",
        catalog_summary="Run actions and capture errors for Catch",
        notes="Save Error Message Variable receives the error text, and "
              "defaults to error_message; the optional code and details "
              "variables receive a stable code and a dictionary with action, "
              "action_id, and index. A following Catch Block can filter and "
              "handle the error, and a following Finally Block always runs. "
              "If no Catch handles the error, it is raised again after "
              "Finally. Place Catch and Finally as siblings after this "
              "block; organization actions may sit between the parts, but "
              "any other action ends the group. The saved variables are "
              "overwritten on each caught error.",
    ),
    ActionSpec(
        "Catch_Block", "Logic & Control Flow",
        "Handle a failure from the preceding Try Catch when its error code "
        "and message match the optional filters.",
        (
            Param("error_code", "Error Codes (optional)", ParamType.TEXT,
                  required=False, default="",
                  placeholder="index_out_of_range, timeout",
                  help="Comma-separated stable error codes, for example "
                       "index_out_of_range, timeout, or http_*. Codes are "
                       "matched case-sensitively as glob patterns, where * "
                       "matches any text and ? matches one character. Leave "
                       "empty to catch every code. An @variable holding the "
                       "comma-separated codes is also accepted."),
            Param("message_pattern", "Message Pattern (optional)",
                  ParamType.TEXT, required=False, default="",
                  placeholder="out of range",
                  help="Regular expression searched in the error message, for "
                       "example timeout or out of range.*index. Matching is "
                       "case-sensitive and does not have to cover the whole "
                       "message. Leave empty to ignore the message. An "
                       "@variable holding a pattern is also accepted; an "
                       "invalid pattern fails the action."),
        ),
        kind="block", block_role="catch",
        catalog_summary="Handle a caught error that matches filters",
        notes="It runs only when the Try Catch sibling failed and both "
              "filters match; otherwise the error stays pending and is raised "
              "after Finally. Error Codes is a comma-separated list of exact "
              "codes or glob patterns, and Message Pattern is a regular "
              "expression searched in the message. Inside the Catch body, "
              "Rethrow raises the same error again, and nested blocks inherit "
              "it. A Try group supports one Catch; place it as a sibling "
              "after Try Catch and before Finally. If the Catch body fails, "
              "its new error replaces the original.",
    ),
    ActionSpec(
        "Finally_Block", "Logic & Control Flow",
        "Run cleanup child actions after the preceding Try Catch group on "
        "every exit path.",
        (), kind="block", block_role="finally",
        catalog_summary="Run cleanup after a Try group",
        notes="Place it as a sibling after Try Catch and after Catch, if one "
              "is present; only organization actions may sit between the "
              "blocks. It runs after success, handled or unhandled failure, "
              "and Break, Continue, Return, or Stop. It has no condition or "
              "output. Stop unwinding gets a bounded cleanup window of about "
              "5 seconds, so it should not run long work. An error in "
              "Finally replaces the pending error, and a Break, Continue, "
              "Return, or Stop in Finally replaces the pending flow result.",
    ),
)


def _normalize_flow(result):
    if isinstance(result, FlowResult):
        return result
    if isinstance(result, ControlFlow):
        return FlowResult(result)
    return None


def _save_error(ctx, error):
    ctx.runtime_vars[ctx.dest("save_to", "error_message")] = str(error)
    code_dest = ctx.dest("save_error_code", "")
    if code_dest:
        ctx.runtime_vars[code_dest] = error.code
    details_dest = ctx.dest("save_error_details", "")
    if details_dest:
        ctx.runtime_vars[details_dest] = ctx.detach(error.details)
    ctx.notify()


def _try_catch(ctx):
    state = {"error": None, "flow": None, "handled": False,
             "index": ctx.index}
    try:
        result = ctx.run_children()
    except Exception as exc:
        ctx.driver = getattr(ctx.pw, "active_driver", None) or ctx.driver
        error = as_action_error(exc, ctx.action, ctx.index)
        state["error"] = error
        _save_error(ctx, error)
    else:
        state["flow"] = _normalize_flow(result)
    ctx.prev_try = state


def _catch_block(ctx):
    state = ctx.prev_try
    if state is None:
        ctx.warn("WARNING: 'Catch Block' has no preceding 'Try / Catch'; skipped.")
        return None
    error = state.get("error")
    if error is None or state.get("handled"):
        return None
    code_filter = ctx.res(ctx.action.get("error_code", ""))
    message_pattern = ctx.res(ctx.action.get("message_pattern", ""))
    if not matches_error_filter(error, code_filter, message_pattern):
        return None
    state["handled"] = True
    try:
        result = ctx.run_children(caught_error=error)
    except Exception as exc:
        state["error"] = as_action_error(exc, ctx.action, ctx.index)
        state["index"] = ctx.index
        state["flow"] = None
        return None
    state["error"] = None
    state["flow"] = _normalize_flow(result)
    return None


def _finally_block(ctx):
    state = ctx.prev_try
    if state is None:
        ctx.warn(
            "WARNING: 'Finally Block' has no preceding 'Try / Catch'; skipped.")
        return None
    flow = state.get("flow")
    cleanup = (
        (isinstance(flow, FlowResult) and flow.kind is ControlFlow.STOP)
        or bool(getattr(ctx.pw, "stop_requested", False))
    )
    if cleanup and ctx.flow.cleanup and ctx.flow.cleanup_deadline is not None:
        deadline = ctx.flow.cleanup_deadline
    else:
        deadline = (time.monotonic() + CLEANUP_BUDGET_SECONDS
                    if cleanup else None)
    try:
        result = ctx.run_children(
            cleanup=cleanup, cleanup_deadline=deadline)
    except Exception as exc:
        state["error"] = as_action_error(exc, ctx.action, ctx.index)
        state["index"] = ctx.index
        state["flow"] = None
        return None
    result = _normalize_flow(result)
    if result is not None:
        state["flow"] = result
        state["error"] = None
    return None


def _validate_catch(action, wanted, variables, subflows=None):
    if wanted is not None and not (wanted & {"error_code", "message_pattern"}):
        return []
    pattern = str(action.get("message_pattern") or "").strip()
    if pattern and not pattern.startswith("@"):
        try:
            re.compile(pattern)
        except re.error as exc:
            return [
                f'"Message Pattern" is not a valid regular expression: {exc}']
    return []


ACTIONS = (
    action(SPECS[0], run=_try_catch),
    action(SPECS[1], run=_catch_block, validate=_validate_catch),
    action(SPECS[2], run=_finally_block),
)
