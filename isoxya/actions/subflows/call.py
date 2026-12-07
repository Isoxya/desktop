# -*- coding: utf-8 -*-
"""Call_Subflow: run one of the project's subflows."""

from isoxya.actions.registry import action
from isoxya.actions.runtime.errors import ControlFlow, FlowResult
from isoxya.actions.runtime.execution.errors import ActionError
from isoxya.actions.runtime.scope import RuntimeScope
from isoxya.actions.spec import ActionSpec, Param, ParamType
from isoxya.secrets import resolve_secret_refs
from isoxya.projects.core.subflows import (
    SUBFLOW_TAB_SEPARATE, apply_subflow_inputs, call_argument_problems,
    find_subflow, parse_argument_lines, subflow_call_settings,
)

MAX_SUBFLOW_DEPTH = 32

# The names of the subflows currently running, innermost last.  It is only
# used for the depth limit and for a readable error; the action loop itself is
# single-threaded.
_CALL_STACK = []


def _call_arguments(ctx, subflow, raw):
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
            f'The subflow "{reference}" is missing from this project. '
            "Choose another subflow, or make one from the actions you want "
            "to reuse.")
    try:
        raw = parse_argument_lines(ctx.action.get("arguments", ""))
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    return run_subflow_record(ctx, subflow, raw, reference)


def run_subflow_record(ctx, subflow, raw_arguments, reference=""):
    """Run a subflow's body for the action in ``ctx``.

    ``raw_arguments`` maps an input name to the text it was given (a literal
    or an ``@variable``).  The returned dictionary goes into the action's
    ``save_to`` variable.  Both ``Call_Subflow`` and the actions an extension
    provides run through here.
    """
    name = str(subflow.get("name") or subflow.get("id") or reference)

    if len(_CALL_STACK) >= MAX_SUBFLOW_DEPTH:
        stack = " -> ".join([*_CALL_STACK, name])
        raise RuntimeError(
            f"Subflow recursion limit ({MAX_SUBFLOW_DEPTH}) reached: {stack}. "
            "Check that the subflow does not call itself without a stop.")
    local = resolve_secret_refs(
        _call_arguments(ctx, subflow, raw_arguments))
    scope = RuntimeScope(local, ctx.runtime_vars, name=name)
    mode, profile, resolution = _subflow_tab_settings(subflow)

    def body(driver):
        from isoxya.actions.runtime.interpreter import execute_actions
        return execute_actions(
            ctx.pw, subflow.get("actions") or [], scope, driver,
            run_id=ctx.flow.run_id, run_deadline=ctx.flow.run_deadline,
            debug=ctx.flow.debug, depth=ctx.flow.depth + 1,
            path_prefix=ctx.flow.child_path(ctx.index),
            run_report=ctx.flow.run_report)

    _CALL_STACK.append(name)
    try:
        driver, result = _run_subflow_body(
            ctx, mode, profile, resolution, body, ctx.driver)
    except ActionError as exc:
        # Finish the call (including its Return value and output variable)
        # once the retried subflow body completes.  A retry must reopen the
        # temporary tab when this subflow uses one.
        _attach_subflow_retry(
            ctx, name, mode, profile, resolution, exc)
        raise
    finally:
        _CALL_STACK.pop()
    return _finish_subflow_call(ctx, name, driver, result)


def _subflow_tab_settings(subflow):
    """The call-tab mode, profile and resolution saved on a subflow."""
    settings = subflow_call_settings(subflow)
    mode = settings["tab_mode"]
    profile = settings["tab_profile"] or ""
    resolution = settings.get("resolution")
    if mode == SUBFLOW_TAB_SEPARATE:
        from isoxya.browser import profiles as browser_profiles
        from isoxya.browser.selection import (
            SelectionError, resolve_profile,
        )
        try:
            profile = resolve_profile(
                profile or browser_profiles.DEFAULT_PROFILE,
                browser_profiles.BUILTIN_TOKEN)
        except SelectionError:
            # The selected profile may have been deleted since the subflow
            # was configured.  A temporary tab must still be usable.
            profile = browser_profiles.DEFAULT_PROFILE
    viewport = None
    if mode == SUBFLOW_TAB_SEPARATE and resolution:
        from isoxya.settings.project_resolution import (
            parse_project_resolution,
        )
        viewport = parse_project_resolution(resolution)
    return mode, profile, viewport


def _run_subflow_body(ctx, mode, profile, resolution, body, driver=None):
    """Run a subflow body, using a temporary tab when it asks for one."""
    if mode != SUBFLOW_TAB_SEPARATE:
        return body(driver)
    return _run_in_separate_tab(ctx, profile, resolution, body, driver)


def _run_in_separate_tab(ctx, profile, resolution, body, driver=None):
    """Run ``body`` in a new tab, then close it and restore the caller tab."""
    from isoxya.actions.runtime.browser import start_driver

    driver = start_driver(
        ctx.pw, driver if driver is not None else ctx.driver)
    original_handle = driver.current_window_handle
    tab_handle = _open_separate_tab(ctx, driver, profile, resolution)
    try:
        driver.switch_to.window(tab_handle)
    except Exception:
        _close_separate_tab(driver, original_handle, tab_handle)
        raise
    try:
        return body(driver)
    finally:
        _close_separate_tab(driver, original_handle, tab_handle)


def _open_separate_tab(ctx, driver, profile, resolution=None):
    """Open the temporary tab through the driver's main-loop bridge."""
    # ``new_window`` runs the GTK work on the UI thread, unlike a direct call
    # to the window's tab helper from this worker thread.
    new_window = getattr(driver.switch_to, "new_window", None)
    if callable(new_window):
        try:
            handle = new_window(
                "tab", profile_name=profile, viewport=resolution)
        except TypeError:
            try:
                handle = new_window("tab", profile_name=profile)
            except TypeError:
                handle = None
        if handle:
            return handle

    create = getattr(ctx.pw, "create_browser_tab", None)
    if not callable(create):
        raise RuntimeError(
            "This browser cannot open the separate tab a subflow asked for.")
    before = set(driver.window_handles)
    page = create("about:blank", select=True, profile_name=profile)
    if page is None:
        raise RuntimeError(
            f"Could not open the separate subflow tab for profile "
            f"'{profile}'.")
    new_handles = [handle for handle in driver.window_handles
                   if handle not in before]
    if not new_handles:
        raise RuntimeError(
            "The separate subflow tab could not be attached to the browser.")
    return new_handles[-1]


def _close_separate_tab(driver, original_handle, tab_handle):
    """Close the temporary tab and select the caller's tab again."""
    if driver is None:
        return
    try:
        handles = list(driver.window_handles)
    except Exception as exc:
        print(f"Could not list tabs while closing a subflow tab: {exc}")
        return
    try:
        if tab_handle in handles:
            driver.switch_to.window(tab_handle)
            driver.close()
    except Exception as exc:
        print(f"Could not close the separate subflow tab: {exc}")
    try:
        handles = list(driver.window_handles)
        if original_handle in handles:
            driver.switch_to.window(original_handle)
        elif handles:
            driver.switch_to.window(handles[0])
    except Exception as exc:
        print(f"Could not return to the caller's browser tab: {exc}")


def _attach_subflow_retry(ctx, name, mode, profile, resolution, error):
    inner = getattr(error, "retry_continuation", None)
    if inner is None:
        return

    def chained(driver, runtime_vars=None):
        def retry_body(active_driver):
            try:
                return inner(active_driver, runtime_vars)
            except ActionError as exc:
                _attach_subflow_retry(
                    ctx, name, mode, profile, resolution, exc)
                raise

        driver, result = _run_subflow_body(
            ctx, mode, profile, resolution, retry_body, driver)
        return driver, _finish_subflow_call(ctx, name, driver, result)

    chained.runtime_root = getattr(inner, "runtime_root", None)
    chained.run_id = getattr(inner, "run_id", "")
    error.retry_continuation = chained


def _finish_subflow_call(ctx, name, driver, result):
    """Apply a completed subflow's control flow and saved output."""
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
        # A returned value is stored as one value in the caller's output.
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
        return [f'The subflow "{reference}" is missing from this project.']
    try:
        arguments = parse_argument_lines(action.get("arguments", ""))
    except ValueError as exc:
        return [str(exc)]
    return call_argument_problems(subflow, arguments)


SPEC = ActionSpec(
    "Call_Subflow", "Subflows",
    "Run one of the project's subflows with supplied input values and "
    "optionally store its returned dictionary in a caller variable.",
    (
        Param("subflow", "Subflow to Call", ParamType.SELECT,
              options_from="subflows",
              help="The subflow to call: one stored in this project. The "
                   "name must still exist when the action runs, or the call "
                   "fails before its body starts."),
        Param("arguments", "Input Values", ParamType.MULTILINE,
              required=False, default="", widget="subflow_arguments",
              placeholder="user_id=@id\ncount=3",
              help="One name=value argument per line for the subflow's "
                   "exposed input variables. Names are written without @; values "
                   "may be literals or @variables. Blank lines and lines "
                   "starting with # are ignored. Omit a name to keep the "
                   "value saved with the subflow; unknown or "
                   "duplicate names fail. Literal values must match the "
                   "variable's type, such as true/false for a boolean and a "
                   "whole number for an integer."),
        Param("save_to", "Output Variable",
              ParamType.VARIABLE, required=False, default="",
              placeholder="result",
              help="Optional caller variable that receives the complete "
                   "dictionary returned by the subflow's Return action, "
                   "without @. Key names are not merged into the caller's "
                   "variables. Leave empty to discard the returned "
                   "dictionary. If the subflow ends without Return, this "
                   "variable is not written."),
    ),
    catalog_summary="Run a subflow and save its returned values",
    notes="The subflow runs in a local scope: reads fall through to the "
          "caller, writes stay local, and its Return dictionary is stored "
          "whole in Output Variable without merging names into the caller. "
          "Input Values are one name=value line per exposed subflow "
          "variable; omit a name to keep that project variable's saved "
          "value. Unknown names, duplicate names, and literal type "
          "mismatches fail before or during the call. A subflow that ends "
          "without Return does not write the output variable, and a call "
          "nested deeper than 32 levels fails with a recursion error. A "
          "Break or Continue that escapes the subflow fails the call, while "
          "Stop stops the whole run.",
)

ACTIONS = [
    action(SPEC, run=_call_subflow, validate=_validate_call),
]
