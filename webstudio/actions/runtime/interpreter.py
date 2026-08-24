# -*- coding: utf-8 -*-
"""The action loop: dispatch each action to its own module."""

import time
import uuid

from webstudio.actions.registry import get_definition
from webstudio.actions.retry import retry_policy, should_retry
from webstudio.actions.runtime.context import ActionContext, FlowState
from webstudio.actions.runtime.errors import ControlFlow, FlowResult
from webstudio.actions.runtime.execution.errors import (
    ActionError, as_action_error,
)
from webstudio.actions.runtime.support import (
    flush_vars_notification, interruptible_sleep, snapshot_vars,
)
from webstudio.actions.runtime.scope import RunMetaScope
from webstudio.app.events import ActionFailed, ActionFinished, ActionStarted
from webstudio.settings.execution import execution_config

_EXEC_DEPTH = 0

# Actions that may sit between Try_Catch and its Catch/Finally siblings.
_TRY_ORGANIZATION = ("Action_Group", "Comment", "Comment_Note")


def execute_actions(parent_window, actions_list, runtime_vars, driver=None,
                    cleanup=False, cleanup_deadline=None, caught_error=None,
                    start_index=0, track_recovery=False, run_id="",
                    run_deadline=None, journal=None, run_report=None,
                    debug=None, depth=0, path_prefix=""):
    """Run an action list and write mutated browser profiles back afterwards.

    Returns ``(driver, flow)`` where ``flow`` is ``None`` for normal
    completion or a :class:`FlowResult` describing a break, continue, stop or
    return.  Nested blocks recurse through this wrapper, so the profile
    snapshot runs exactly once per outermost run -- on success, stop and error
    alike.

    ``start_index`` resumes in the middle of a list after a failed run.
    ``track_recovery`` asks the outermost list to remember the action index
    and the variable snapshot taken just before each top-level action; the
    window uses them for Retry/Skip.  ``run_id`` stays the same across a
    retry or skip, and ``run_deadline`` is inherited by nested blocks.
    ``journal``, when given, records each completed top-level action so an
    opt-in run can be resumed after a crash.
    """
    global _EXEC_DEPTH
    top_level = _EXEC_DEPTH == 0
    if not run_id:
        run_id = uuid.uuid4().hex
    _EXEC_DEPTH += 1
    try:
        return _execute_actions_impl(
            parent_window, actions_list, runtime_vars, driver,
            cleanup=cleanup, cleanup_deadline=cleanup_deadline,
            caught_error=caught_error, start_index=start_index,
            track_recovery=(track_recovery or journal is not None
                            or run_report is not None)
            and top_level,
            top_level=top_level, run_id=run_id, run_deadline=run_deadline,
            journal=journal, run_report=run_report, debug=debug,
            depth=depth, path_prefix=path_prefix)
    finally:
        _EXEC_DEPTH -= 1
        if _EXEC_DEPTH == 0:
            try:
                from webstudio.actions.runtime.vfs import cleanup_run
                # A normal application run keeps its scratch tree so Retry
                # can still see files created before the failure.  Tests and
                # one-off calls have no recovery path and clean up at once.
                if not track_recovery:
                    cleanup_run(run_id)
            except Exception as exc:
                print(f"Could not clean up the run folder: {exc}")
            try:
                from webstudio.browser import profiles
                profiles.sync_dirty_profiles()
            except Exception as exc:
                print(f"Could not write browser profile changes back: {exc}")


def _execute_actions_impl(parent_window, actions_list, runtime_vars, driver=None,
                          cleanup=False, cleanup_deadline=None,
                          caught_error=None, start_index=0,
                          track_recovery=False, top_level=False, run_id="",
                          run_deadline=None, journal=None, run_report=None,
                          debug=None, depth=0, path_prefix=""):
    pw = parent_window
    run_id = str(run_id or "")
    if not run_id:
        run_id = uuid.uuid4().hex
    timeout = 0
    if top_level:
        config = execution_config(pw)
        try:
            timeout = int(config.get("run_timeout", 0) or 0)
        except (TypeError, ValueError):
            timeout = 0
        if run_deadline is None and timeout > 0:
            run_deadline = time.monotonic() + timeout
    flow = FlowState(
        driver or getattr(pw, "active_driver", None),
        cleanup=cleanup, cleanup_deadline=cleanup_deadline,
        caught_error=caught_error, run_id=run_id,
        run_deadline=run_deadline, run_timeout=timeout,
        debug=debug, depth=depth, path_prefix=path_prefix,
        run_report=run_report)
    total = len(actions_list)
    index = max(0, min(int(start_index or 0), total))
    try:
        while index < total:
            action = actions_list[index]
            if flow.should_stop(pw):
                return flow.driver, FlowResult(ControlFlow.STOP)

            if track_recovery:
                flow.top_index = index
                if flow.pre_snapshot is None:
                    flow.pre_snapshot = _recovery_snapshot(runtime_vars)
            else:
                flow.top_index = index

            flow.action_started = time.monotonic()
            if top_level and flow.run_deadline is not None \
                    and time.monotonic() >= flow.run_deadline:
                raise ActionError(
                    f"The run exceeded its {flow.run_timeout}-second time limit.",
                    code="run_timeout",
                    details={"timeout": flow.run_timeout},
                )

            path = flow.child_path(index)
            if flow.debug is not None and flow.debug.pause_before_action(
                    pw, action, path, flow.depth):
                return flow.driver, FlowResult(ControlFlow.STOP)
            flow.action_started = time.monotonic()

            name = action.get("name", "")
            if name not in ("If_Condition", "Else_If", "Else_Block",
                            "Action_Group", "Comment", "Comment_Note"):
                flow.prev_if = None
            if name not in ("Try_Catch", "Catch_Block", "Finally_Block",
                            "Action_Group", "Comment", "Comment_Note"):
                flow.prev_try = None

            if name == "Try_Catch":
                group_index = index
                if run_report is not None:
                    run_report.action_started(
                        group_index, action, path=path)
                try:
                    index, result = _run_try_group(
                        pw, actions_list, index, runtime_vars, flow)
                except ActionError:
                    raise
                except Exception as exc:
                    raise as_action_error(exc, action, index) from exc
                status = ("stopped" if result is not None
                          and result.kind is ControlFlow.STOP
                          else "success")
                duration = max(0.0, time.monotonic() - flow.action_started)
                if run_report is not None:
                    run_report.action_finished(
                        group_index, status=status,
                        attempt=getattr(flow, "attempt", 1), path=path)
                pw.ui_queue.put(ActionFinished(
                    index=group_index, action=action, status=status,
                    attempt=getattr(flow, "attempt", 1), path=path,
                    duration=duration))
                if result is not None:
                    return flow.driver, result
                snapshot = (_recovery_snapshot(runtime_vars)
                            if track_recovery or journal is not None else None)
                _record_journal_action(
                    pw, journal, group_index, action, runtime_vars, flow,
                    next_index=index, snapshot=snapshot)
                if track_recovery:
                    flow.pre_snapshot = snapshot
                continue

            _announce_action(pw, action, index, path=path)
            if run_report is not None:
                run_report.action_started(index, action, path=path)
            try:
                result = _dispatch(
                    pw, action, runtime_vars, flow, index, total,
                    run_report=run_report, report_index=path)
            except ActionError:
                raise
            except Exception as exc:
                raise as_action_error(exc, action, index) from exc
            duration = max(0.0, time.monotonic() - flow.action_started)
            result = _normalize_flow(result)
            status = ("stopped" if result is not None
                      and result.kind is ControlFlow.STOP else "success")
            if run_report is not None:
                run_report.action_finished(
                    index, status=status,
                    attempt=getattr(flow, "attempt", 1), path=path)
            pw.ui_queue.put(ActionFinished(
                index=index, action=action, status=status,
                attempt=getattr(flow, "attempt", 1), path=path,
                duration=duration))
            if result is not None:
                return flow.driver, result
            snapshot = (_recovery_snapshot(runtime_vars)
                        if track_recovery or journal is not None else None)
            _record_journal_action(
                pw, journal, index, action, runtime_vars, flow,
                snapshot=snapshot)
            if track_recovery:
                flow.pre_snapshot = snapshot
            index += 1
    except ActionError as exc:
        if track_recovery:
            exc.top_index = flow.top_index
            exc.pre_snapshot = flow.pre_snapshot
        if run_report is not None and flow.top_index is not None:
            run_report.action_failed(
                flow.top_index, exc,
                attempt=getattr(exc, "attempt", getattr(flow, "attempt", 1)),
                path=flow.child_path(flow.top_index))
        if top_level and flow.top_index is not None:
            failed_action = (actions_list[flow.top_index]
                             if 0 <= flow.top_index < len(actions_list) else {})
            duration = max(
                0.0, time.monotonic() - getattr(
                    flow, "action_started", time.monotonic()))
            pw.ui_queue.put(ActionFailed(
                index=flow.top_index, action=failed_action, error=exc,
                attempt=getattr(exc, "attempt", getattr(flow, "attempt", 1)),
                path=flow.child_path(flow.top_index), duration=duration))
        raise
    finally:
        flush_vars_notification(pw, runtime_vars)

    return flow.driver, None


def _announce_action(pw, action, index, path=None):
    pw.ui_queue.put(ActionStarted(
        index=index, action=action,
        path=str(path if path is not None else index)))


def _recovery_snapshot(runtime_vars):
    """A variable snapshot without the run's own read-only bookkeeping."""
    snapshot = snapshot_vars(runtime_vars)
    if isinstance(snapshot, dict):
        snapshot = dict(snapshot)
        snapshot.pop("run_id", None)
        snapshot.pop("attempt", None)
    return snapshot


def _record_journal_action(pw, journal, index, action, runtime_vars, flow,
                           next_index=None, snapshot=None):
    """Record one completed top-level action; a journal must never stop a run."""
    if journal is None:
        return
    try:
        if snapshot is None:
            snapshot = _recovery_snapshot(runtime_vars)
        journal.record_action(
            index, action, snapshot,
            attempt=getattr(flow, "attempt", 1), next_index=next_index)
    except Exception as exc:
        print(f"Could not write the run journal: {exc}")


def _dispatch(pw, action, runtime_vars, flow, index, total,
              run_report=None, report_index=None):
    """Run one action, retrying it when its policy allows, and wrap failures."""
    name = action.get("name", "")
    definition = get_definition(name)
    if definition is None or definition.run is None:
        print(f"WARNING: action '{name}' is not implemented and was skipped.")
        return None
    policy = retry_policy(action)
    spec = getattr(definition, "spec", None)
    attempt = 0
    while True:
        attempt += 1
        flow.attempt = attempt
        # The view adds @run_id and @attempt without storing them in the
        # project variables or leaking them into a subflow's Return value.
        ctx_vars = RunMetaScope(runtime_vars, flow.run_id, attempt)
        ctx = ActionContext(pw, action, ctx_vars, flow, index, total)
        legacy = bool(getattr(definition, "legacy", False))
        try:
            if legacy:
                ctx.vfs.begin_legacy_action()
            result = definition.run(ctx)
            if legacy:
                try:
                    ctx.vfs.sync_legacy(runtime_vars)
                except Exception as exc:
                    print(f"Could not write legacy file changes back: {exc}")
            return result
        except ActionError as exc:
            if flow.should_stop(pw):
                return FlowResult(ControlFlow.STOP)
            if not should_retry(policy, exc, action, spec, attempt):
                exc.attempt = attempt
                raise
            _record_report_retry(
                run_report, report_index, attempt, exc, policy)
            _wait_for_retry(pw, policy, attempt, name, exc)
            if flow.should_stop(pw):
                return FlowResult(ControlFlow.STOP)
        except Exception as exc:
            error = as_action_error(exc, action, index)
            if flow.should_stop(pw):
                return FlowResult(ControlFlow.STOP)
            if not should_retry(policy, error, action, spec, attempt):
                error.attempt = attempt
                raise error from exc
            _record_report_retry(
                run_report, report_index, attempt, error, policy)
            _wait_for_retry(pw, policy, attempt, name, error)
            if flow.should_stop(pw):
                return FlowResult(ControlFlow.STOP)


def _record_report_retry(run_report, index, attempt, error, policy):
    if run_report is None or index is None:
        return
    try:
        run_report.record_retry(
            index, attempt, error, delay=policy.delay_for(attempt),
            path=str(index))
    except Exception:
        # Observability must never stop the workflow.
        pass


def _wait_for_retry(pw, policy, attempt, name, error):
    delay = policy.delay_for(attempt)
    if delay > 0:
        interruptible_sleep(pw, delay)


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
        _announce_action(pw, action, offset,
                         path=flow.child_path(offset))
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
    _announce_action(pw, try_action, start,
                     path=flow.child_path(start))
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
        _announce_action(pw, catch_action, catch_index,
                         path=flow.child_path(catch_index))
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
        _announce_action(pw, finally_action, finally_index,
                         path=flow.child_path(finally_index))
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


def execute_skipped_action(parent_window, actions, index, runtime_vars,
                           driver=None, error=None, run_id=""):
    """Skip one top-level action, still running a Try_Catch's Finally.

    Returns ``(driver, next_index)``.  Skipping a Try_Catch group does not
    re-run its body or its Catch; only the Finally cleanup runs, preserving
    the guarantee that cleanup blocks execute on every unwind path.
    """
    if index is None or index < 0 or index >= len(actions):
        return (driver or getattr(parent_window, "active_driver", None),
                (index + 1) if index is not None else 0)
    action = actions[index]
    flow = FlowState(
        driver or getattr(parent_window, "active_driver", None),
        run_id=run_id)
    if action.get("name") != "Try_Catch":
        return flow.driver, index + 1

    _, finally_index, _, _, end = _find_try_group(actions, index)
    if finally_index is None:
        return flow.driver, end

    flow.prev_try = {"error": error, "flow": None, "handled": True}
    flow.top_index = index
    flow.pre_snapshot = _recovery_snapshot(runtime_vars)
    finally_action = actions[finally_index]
    _announce_action(parent_window, finally_action, finally_index)
    try:
        _dispatch(
            parent_window, finally_action, runtime_vars, flow, finally_index,
            len(actions))
    except ActionError as exc:
        # A failure while skipping belongs to the skipped action, not index 0.
        exc.top_index = index
        exc.pre_snapshot = flow.pre_snapshot
        raise
    finally:
        flow.prev_try = None
    return flow.driver, end


def next_index_after_skip(actions, index):
    """Where the run continues when a top-level action is skipped.

    A skipped Try_Catch still consumes its Catch and Finally siblings, so the
    journal must not point at them after the skip.
    """
    if index is None or index < 0 or index >= len(actions):
        return (index + 1) if index is not None else 0
    if actions[index].get("name") != "Try_Catch":
        return index + 1
    _, _, _, _, end = _find_try_group(actions, index)
    return end
