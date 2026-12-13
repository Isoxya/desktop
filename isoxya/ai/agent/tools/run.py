# -*- coding: utf-8 -*-
"""Build and start terminal run requests for ``run_command``."""

import copy
import threading

from isoxya.actions.tree import (
    action_list, action_path, is_block_action, split_action_placement,
)
from isoxya.ai.agent.tools.common import ToolError, _written_action_settings
from isoxya.ai.runtime.action_policy import ActionPolicy, PolicyVerdict
from isoxya.command_engine.builders import action_with_settings
from isoxya.command_engine.language import CommandError, canonical_action_name

# Siblings that belong to a conditional or a try block.  They only make
# sense after the block that opened them, so a scoped run includes them.
_IF_CHAIN = ("If_Condition", "Else_If", "Else_Block")
_TRY_CHAIN = ("Try_Catch", "Catch_Block", "Finally_Block")
_TRY_ORGANIZATION = ("Action_Group", "Comment", "Comment_Note")


class TestRunWaiter:
    """A one-shot hand-off from the run bar back to the waiting tool."""

    def __init__(self):
        self.event = threading.Event()
        self.result = None


def _document_label(window):
    """What the open document is called in a run summary."""
    if str(getattr(window, "editor_context", "project") or "") == "subflow":
        name = str(getattr(window, "active_subflow_id", "") or "").strip()
        return f"subflow {name}" if name else "subflow"
    return "project"


def _action_label(action):
    name = str(action.get("name") or "action")
    action_id = str(action.get("id") or "").strip()
    return f"{name} ({action_id})" if action_id else name


def _chain_end(actions, index):
    """The exclusive end of a Try group or an If/Else chain at ``index``."""
    name = str(actions[index].get("name") or "")
    if name not in ("Try_Catch", "If_Condition"):
        return index + 1
    chain = _TRY_CHAIN if name == "Try_Catch" else _IF_CHAIN
    end = index + 1
    while end < len(actions):
        sibling = str(actions[end].get("name") or "")
        if sibling in chain:
            end += 1
            continue
        if name == "Try_Catch" and sibling in _TRY_ORGANIZATION:
            end += 1
            continue
        break
    return end


def _top_level_list(actions):
    """The top-level list that holds an action."""
    return actions if isinstance(actions, list) else []


def _scope_path(window, reference):
    """Find the list and positions a scoped run should execute."""
    actions = _top_level_list(getattr(window, "actions", None))
    if not reference:
        return actions
    wanted = str(reference or "").strip()
    try:
        path, action = action_path(actions, wanted)
    except Exception as exc:
        raise ToolError(str(exc)) from exc
    name = str(action.get("name") or "")
    if name in ("Catch_Block", "Finally_Block"):
        raise ToolError(
            f"{name} cannot run alone. Test its Try_Catch block instead.")
    if name in ("Else_If", "Else_Block"):
        raise ToolError(
            f"{name} cannot run alone. Test its If_Condition block instead.")
    siblings = action_list(actions, path)
    index = path[-1] - 1
    end = _chain_end(siblings, index)
    scoped = siblings[index:end]
    if not scoped:
        raise ToolError(f'There is no action with the id "{reference}".')
    return scoped


def _scope_summary(window, reference):
    """The human label and detail shown on the approval card."""
    actions = _top_level_list(getattr(window, "actions", None))
    where = _document_label(window)
    if not reference:
        return (f"Run the whole {where}", f"{len(actions)} top-level actions")
    try:
        _path, action = action_path(actions, reference)
    except Exception as exc:
        raise ToolError(str(exc)) from exc
    name = str(action.get("name") or "action")
    if is_block_action(action) or name in ("If_Condition", "Try_Catch"):
        kind = "block"
        detail = (f"Runs {name} and the actions nested inside it. "
                  "The project is not changed.")
    else:
        kind = "action"
        detail = f"Runs only {name}. The project is not changed."
    return (f"Run {kind} {_action_label(action)} in the {where}", detail)


def _subflow_actions(window):
    """A name/id to actions map for the project's subflows."""
    result = {}
    for subflow in getattr(window, "subflows", None) or []:
        if not isinstance(subflow, dict):
            continue
        actions = subflow.get("actions")
        actions = actions if isinstance(actions, list) else []
        for key in ("id", "name"):
            value = str(subflow.get(key) or "").strip()
            if value:
                result[value] = actions
    return result


def _check_action_capabilities(window, actions):
    """Deny a saved run if its tree needs a disabled capability."""
    policy = ActionPolicy.from_config(
        getattr(window, "ai_config", None) or {})
    result = policy.check_tree(
        actions, subflows=_subflow_actions(window))
    if result.verdict is not PolicyVerdict.DENY:
        return result
    capabilities = sorted(
        capability.value for capability in result.denied)
    hints = [
        policy.hint_for(capability) for capability in result.denied
    ]
    hints = [hint for hint in hints if hint]
    detail = ", ".join(capabilities) or "recursive execution"
    message = (
        f"This run was not started because it needs a disabled capability: "
        f"{detail}. {result.reason}")
    if hints:
        message += (
            " Enable " + ", ".join(sorted(set(hints)))
            + " in AI Settings, or remove the action from the run.")
    raise ToolError(message)


def _run_window(target):
    """The window behind a command target, or the target itself in tests."""
    return getattr(target, "_window", target)


def _build_run_request(window, actions, label, detail, reference, scope):
    """Snapshot a scope and check the capability policy before approval."""
    try:
        snapshot = copy.deepcopy(actions)
    except Exception as exc:
        raise CommandError(
            f"The actions could not be copied for a run: {exc}") from exc
    try:
        policy_result = _check_action_capabilities(window, snapshot)
    except ToolError as exc:
        raise CommandError(str(exc)) from exc
    capabilities = sorted(
        capability.value for capability in policy_result.capabilities)
    return {
        "actions": snapshot,
        "summary": label,
        "detail": detail,
        "test_scope": str(reference or ""),
        "scope": scope,
        "risk": (
            "destructive" if "destructive" in capabilities else "execute"),
        "capabilities": capabilities,
        "destructive": "destructive" in capabilities,
    }


def _transient_run_request(target, name, action):
    """The request for one detached action built by ``actions/execute``."""
    window = _run_window(target)
    label = f"Run {name} once"
    return _build_run_request(
        window, [action], label,
        "Runs the action in the current browser. The project is not changed.",
        "", "transient")


def _saved_run_request(target, reference):
    """The request for a saved action or block and its control-flow chain."""
    window = _run_window(target)
    try:
        actions = _scope_path(window, reference)
        label, detail = _scope_summary(window, reference)
    except ToolError as exc:
        raise CommandError(str(exc)) from exc
    if not actions:
        raise CommandError(
            "There is nothing to run: the selected scope has no actions.")
    return _build_run_request(
        window, actions, label, detail, reference, "saved")


def _document_run_request(target):
    """The request for the open project or subflow."""
    window = _run_window(target)
    actions = _top_level_list(getattr(window, "actions", None))
    if not actions:
        raise CommandError(
            "There is nothing to run: the open document has no actions.")
    label, detail = _scope_summary(window, "")
    return _build_run_request(
        window, actions, label, detail, "", "document")


def _run_request_preview(window, command_id, pieces):
    """Build the run request for a command without starting it.

    This is the prepare-time capability check.  The handler builds it again at
    execution time because the project may have changed after approval.
    """
    if command_id == "actions/execute":
        if not pieces:
            raise ToolError("actions\\execute needs an action name.")
        name = canonical_action_name(str(pieces[0]))
        settings, placement = split_action_placement(
            _written_action_settings(pieces[1:]))
        if placement:
            raise ToolError(
                "actions\\execute cannot place an action. It is not saved "
                "in the project.")
        action = action_with_settings(window, {"name": name}, settings)
        return _transient_run_request(window, name, action)
    if command_id == "run/action":
        if not pieces:
            raise ToolError("run\\action needs an action or block id.")
        return _saved_run_request(window, pieces[0])
    if command_id == "run/document":
        return _document_run_request(window)
    return None


def _start_run_request(window, request):
    """Start a prepared command run and return the run-bar waiter."""
    prepared = dict(request)
    prepared["tool"] = "run_command"
    return _execute_test_run(window, prepared)


def _run_outcome(event):
    """A compact, readable result for one terminal run event."""
    from isoxya.app.events import RunFailed, RunFinished

    message = str(getattr(event, "message", "") or "").strip()
    if isinstance(event, RunFailed):
        action = getattr(event, "failed_action", None) or {}
        name = str(action.get("name") or "action")
        action_id = str(action.get("id") or "").strip()
        where = f"{name} ({action_id})" if action_id else name
        error = getattr(event, "error", None)
        reason = str(error or message or "The action failed.").strip()
        return {
            "ok": False,
            "status": "failed",
            "message": message or "The test run failed.",
            "failed_action": where,
            "error": reason,
            "run_id": str(getattr(event, "run_id", "") or ""),
        }
    if isinstance(event, RunFinished):
        stopped = bool(getattr(event, "stopped", False))
        status = str(getattr(event, "status", "") or "")
        if stopped:
            status = "stopped"
        elif not status:
            status = "failed" if getattr(event, "error", None) else "success"
        error = getattr(event, "error", None)
        return {
            "ok": status == "success",
            "status": status,
            "message": message or "The test run finished.",
            "failed_action": "",
            "error": str(error) if error is not None else "",
            "run_id": str(getattr(event, "run_id", "") or ""),
        }
    return {
        "ok": False,
        "status": "failed",
        "message": message or "The test run ended unexpectedly.",
        "failed_action": "",
        "error": message,
        "run_id": str(getattr(event, "run_id", "") or ""),
    }


def _execute_test_run(window, prepared):
    """Start the requested run in the visible run bar and hand back a waiter."""
    if getattr(window, "is_running", False):
        return {
            "ok": False,
            "content": "The automation is already running. Stop it first.",
        }
    waiter = TestRunWaiter()
    actions = prepared.get("actions") or []
    label = str(prepared.get("summary") or "test run")

    def finished(event):
        try:
            waiter.result = _run_outcome(event)
        except Exception as exc:
            waiter.result = {
                "ok": False,
                "status": "failed",
                "message": "The test run ended unexpectedly.",
                "error": str(exc),
            }
        finally:
            waiter.event.set()

    # The editor exposes one run entry point for its Run button, the palette
    # and the assistant.  Falling back to ``start_test_run`` keeps lightweight
    # test hosts and older windows working.
    starter = getattr(window, "start_run_request", None)
    if callable(starter):
        started = starter(prepared, on_finish=finished)
    else:
        starter = getattr(window, "start_test_run", None)
        if not callable(starter):
            return {
                "ok": False,
                "content": "Test runs are not available in this window.",
            }
        started = starter(actions, label=label, on_finish=finished)
    if not started:
        return {
            "ok": False,
            "content": "The test run could not start. Stop the current run "
                       "and try again.",
        }
    return {"ok": True, "await_run": waiter}
