# -*- coding: utf-8 -*-
"""The action loop: dispatch each action to its own module."""

from webstudio.actions.registry import get_definition
from webstudio.actions.runtime.context import ActionContext, FlowState
from webstudio.actions.runtime.errors import ControlFlow, FlowResult
from webstudio.actions.runtime.logging import log_verbose
from webstudio.app.events import Highlight

_EXEC_DEPTH = 0


def execute_actions(parent_window, actions_list, runtime_vars, driver=None):
    """Run an action list and write mutated browser profiles back afterwards.

    Returns ``(driver, flow)`` where ``flow`` is ``None`` for normal
    completion or a :class:`FlowResult` describing a break, continue, stop or
    return.  Nested blocks recurse through this wrapper, so the profile
    snapshot runs exactly once per outermost run -- on success, stop and error
    alike.
    """
    global _EXEC_DEPTH
    _EXEC_DEPTH += 1
    try:
        return _execute_actions_impl(
            parent_window, actions_list, runtime_vars, driver)
    finally:
        _EXEC_DEPTH -= 1
        if _EXEC_DEPTH == 0:
            try:
                from webstudio.browser import profiles
                profiles.sync_dirty_profiles()
            except Exception as exc:
                print(f"Could not write browser profile changes back: {exc}")


def _execute_actions_impl(parent_window, actions_list, runtime_vars, driver=None):
    pw = parent_window
    flow = FlowState(driver or getattr(pw, "active_driver", None))

    for index, action in enumerate(actions_list):
        if pw.check_pause_and_stop():
            log_verbose(pw, "[VERBOSE] Execution paused or stopped by user.")
            return flow.driver, FlowResult(ControlFlow.STOP)

        name = action.get("name", "")
        if name not in ("If_Condition", "Else_If", "Else_Block",
                        "Action_Group", "Comment", "Comment_Note"):
            flow.prev_if = None
        if name not in ("Try_Catch", "Catch_Block", "Finally_Block",
                        "Action_Group", "Comment", "Comment_Note"):
            flow.prev_try = None

        pw.ui_queue.put(Highlight(action))
        log_verbose(
            pw,
            f"[VERBOSE] >>> Starting Action [{index + 1}/{len(actions_list)}]: "
            f"'{name}' | Details: {action}")

        definition = get_definition(name)
        if definition is None or definition.run is None:
            pw.log_message(
                f"WARNING: action '{name}' is not implemented and was skipped.")
            continue

        ctx = ActionContext(
            pw, action, runtime_vars, flow, index, len(actions_list))
        try:
            result = definition.run(ctx)
        except Exception as exc:
            log_verbose(
                pw, f"[VERBOSE ERROR] Error executing action '{name}': {exc}")
            raise

        driver = flow.driver
        if isinstance(result, FlowResult):
            return driver, result
        # Older action modules return a bare ControlFlow value.  Keep them
        # working while the interpreter hands every caller one shape.
        if isinstance(result, ControlFlow):
            return driver, FlowResult(result)

    return flow.driver, None
