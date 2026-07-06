# -*- coding: utf-8 -*-
"""The action loop: dispatch each action to its own module."""

from webstudio.actions.registry import get_definition
from webstudio.actions.runtime.context import ActionContext, FlowState
from webstudio.actions.runtime.errors import ControlFlow, FlowResult
from webstudio.actions.runtime.execution.errors import (
    ActionError, as_action_error,
)
from webstudio.actions.runtime.logging import log_verbose
from webstudio.app.events import Highlight

_EXEC_DEPTH = 0

# Actions that may sit between Try_Catch and its Catch/Finally siblings.
_TRY_ORGANIZATION = ("Action_Group", "Comment", "Comment_Note")


def execute_actions(parent_window, actions_list, runtime_vars, driver=None,
                    cleanup=False, cleanup_deadline=None, caught_error=None):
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
            parent_window, actions_list, runtime_vars, driver,
            cleanup=cleanup, cleanup_deadline=cleanup_deadline,
            caught_error=caught_error)
    finally:
        _EXEC_DEPTH -= 1
        if _EXEC_DEPTH == 0:
            try:
                from webstudio.browser import profiles
                profiles.sync_dirty_profiles()
            except Exception as exc:
                print(f"Could not write browser profile changes back: {exc}")


def _execute_actions_impl(parent_window, actions_list, runtime_vars, driver=None,
                          cleanup=False, cleanup_deadline=None,
                          caught_error=None):
    pw = parent_window
    flow = FlowState(
        driver or getattr(pw, "active_driver", None),
        cleanup=cleanup, cleanup_deadline=cleanup_deadline,
        caught_error=caught_error)
    total = len(actions_list)
    index = 0
    while index < total:
        action = actions_list[index]
        if flow.should_stop(pw):
            log_verbose(pw, "[VERBOSE] Execution paused or stopped by user.")
            return flow.driver, FlowResult(ControlFlow.STOP)

        name = action.get("name", "")
        if name not in ("If_Condition", "Else_If", "Else_Block",
                        "Action_Group", "Comment", "Comment_Note"):
            flow.prev_if = None
        if name not in ("Try_Catch", "Catch_Block", "Finally_Block",
                        "Action_Group", "Comment", "Comment_Note"):
            flow.prev_try = None

        if name == "Try_Catch":
            try:
                index, result = _run_try_group(
                    pw, actions_list, index, runtime_vars, flow)
            except ActionError:
                raise
            except Exception as exc:
                raise as_action_error(exc, action, index) from exc
            if result is not None:
                return flow.driver, result
            continue

        _announce_action(pw, action, index, total)
        result = _dispatch(pw, action, runtime_vars, flow, index, total)
        result = _normalize_flow(result)
        if result is not None:
            return flow.driver, result
        index += 1

    return flow.driver, None


def _announce_action(pw, action, index, total):
    pw.ui_queue.put(Highlight(action))
    log_verbose(
        pw,
        f"[VERBOSE] >>> Starting Action [{index + 1}/{total}]: "
        f"'{action.get('name', '')}' | Details: {action}")


def _dispatch(pw, action, runtime_vars, flow, index, total):
    """Run one action, converting raw failures into structured errors."""
    name = action.get("name", "")
    definition = get_definition(name)
    if definition is None or definition.run is None:
        pw.log_message(
            f"WARNING: action '{name}' is not implemented and was skipped.")
        return None
    ctx = ActionContext(pw, action, runtime_vars, flow, index, total)
    try:
        return definition.run(ctx)
    except ActionError:
        raise
    except Exception as exc:
        log_verbose(
            pw, f"[VERBOSE ERROR] Error executing action '{name}': {exc}")
        raise as_action_error(exc, action, index) from exc


def _normalize_flow(result):
    """The interpreter hands every caller one flow-result shape."""
    if isinstance(result, FlowResult):
        return result
    if isinstance(result, ControlFlow):
        return FlowResult(result)
    return None


def _find_try_group(actions, start):
    """Find the Catch/Finally siblings that belong to a Try_Catch.

    Returns ``(catch_index, finally_index, before, after, end)``.  ``before``
    holds organization actions between Try_Catch and the first handler;
    ``after`` holds organization actions between Catch and Finally.  Scanning
    stops at the first unrelated action.
    """
    catch_index = None
    finally_index = None
    before = []
    after = []
    index = start + 1
    while index < len(actions):
        name = actions[index].get("name", "")
        if name == "Catch_Block" and catch_index is None:
            catch_index = index
        elif name == "Finally_Block" and finally_index is None:
            finally_index = index
            index += 1
            break
        elif name in _TRY_ORGANIZATION:
            if catch_index is None:
                before.append((index, actions[index]))
            else:
                after.append((index, actions[index]))
        else:
            break
        index += 1
    return catch_index, finally_index, before, after, index


def _run_between(pw, entries, runtime_vars, flow, state, total):
    """Run organization actions inside a try group, deferring their result."""
    for offset, action in entries:
        _announce_action(pw, action, offset, total)
        try:
            result = _dispatch(
                pw, action, runtime_vars, flow, offset, total)
        except ActionError as exc:
            state["error"] = exc
            state["handled"] = True
            return
        except Exception as exc:
            state["error"] = as_action_error(exc, action, offset)
            state["handled"] = True
            return
        result = _normalize_flow(result)
        if result is not None:
            state["flow"] = result
            return


def _run_try_group(pw, actions, start, runtime_vars, flow):
    """Run Try_Catch, Catch_Block and Finally_Block as one unit.

    Finally must run on every path, including Break, Continue, Return and
    Stop.  Deferring the try/catch flow result until after Finally is what
    makes that possible.
    """
    catch_index, finally_index, before, after, end = _find_try_group(
        actions, start)
    try_action = actions[start]
    _announce_action(pw, try_action, start, len(actions))
    try:
        _dispatch(pw, try_action, runtime_vars, flow, start, len(actions))
    except ActionError as exc:
        flow.prev_try = {"error": exc, "flow": None, "handled": True}
    except Exception as exc:
        flow.prev_try = {
            "error": as_action_error(exc, try_action, start),
            "flow": None,
            "handled": True,
        }

    state = flow.prev_try
    if state is None:
        return end, None

    # Organization actions between Try_Catch and Catch/Finally are siblings.
    # They run after a normal or failed try, but not while a Break, Continue,
    # Return or Stop is unwinding.
    if state.get("flow") is None:
        _run_between(pw, before, runtime_vars, flow, state, len(actions))

    if catch_index is not None and state.get("flow") is None:
        catch_action = actions[catch_index]
        _announce_action(pw, catch_action, catch_index, len(actions))
        try:
            _dispatch(
                pw, catch_action, runtime_vars, flow, catch_index,
                len(actions))
        except ActionError as exc:
            state["error"] = exc
            state["flow"] = None
            state["handled"] = True
        except Exception as exc:
            state["error"] = as_action_error(exc, catch_action, catch_index)
            state["flow"] = None
            state["handled"] = True

    if state.get("flow") is None and state.get("error") is None:
        _run_between(pw, after, runtime_vars, flow, state, len(actions))

    if finally_index is not None:
        finally_action = actions[finally_index]
        _announce_action(pw, finally_action, finally_index, len(actions))
        try:
            _dispatch(
                pw, finally_action, runtime_vars, flow, finally_index,
                len(actions))
        except ActionError:
            raise
        except Exception as exc:
            raise as_action_error(
                exc, finally_action, finally_index) from exc

    state = flow.prev_try
    flow.prev_try = None
    if state is not None:
        if state.get("flow") is not None:
            return end, state["flow"]
        if state.get("error") is not None:
            raise state["error"]
    return end, None
