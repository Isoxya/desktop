# -*- coding: utf-8 -*-
"""Headless CLI for running WebStudio projects with the built-in browser.

Usage::

    python3 -m webstudio.cli run path/to/project.webstudio [--input name=value] ...

The CLI never opens the application window.  It creates a hidden
:class:`webstudio.browser.headless.HeadlessWindow`, attaches the built-in
WebKitGTK driver, and runs the project's actions.  No GTK widgets, no
Selenium, no external browser.

GTK-dependent imports are lazy so ``python3 -m webstudio.cli --help`` and
``--dry-run`` work even on a machine without a working GTK stack.
"""

import argparse
import contextlib
import copy
import json
import os
import sys
import uuid

EXIT_SUCCESS = 0
EXIT_RUN_FAILED = 1
EXIT_VALIDATION = 2
EXIT_STOPPED = 3


def _parse_assignments(items, option="--set"):
    """Turn ``["name=value", ...]`` into a dictionary."""
    variables = {}
    for item in items or []:
        text = str(item)
        if "=" not in text:
            raise ValueError(f"Invalid {option} '{text}': use name=value")
        name, value = text.split("=", 1)
        name = name.strip()
        if not name:
            raise ValueError(
                f"Invalid {option} '{text}': the name is empty")
        variables[name] = value
    return variables


def _event_summary(event):
    """A one-line description of a run event for the CLI log."""
    from webstudio.secrets import redact_text
    from webstudio.app.events import (
        ActionStarted, ActionFinished, ActionFailed, StatusUpdate,
        VariablesUpdated,
    )
    if isinstance(event, ActionStarted):
        return redact_text(f"  → {event.action.get('name', '?')}")
    if isinstance(event, ActionFinished):
        return redact_text(
            f"  ✓ {event.action.get('name', '?')} ({event.status})")
    if isinstance(event, ActionFailed):
        return redact_text(f"  ✗ {event.action.get('name', '?')} failed")
    if isinstance(event, StatusUpdate):
        return redact_text(f"  · {event.text}")
    if isinstance(event, VariablesUpdated):
        return "  · variables updated"
    return f"  · {type(event).__name__}"


def _walk_action_paths(actions, prefix=()):
    """Yield ``(dotted_path, action)`` for every action, parents first."""
    for index, action in enumerate(actions or []):
        if not isinstance(action, dict):
            continue
        path = prefix + (index + 1,)
        yield ".".join(str(step) for step in path), action
        children = action.get("children")
        if isinstance(children, list):
            yield from _walk_action_paths(children, path)


def _load_project(path):
    """Read a project with its inputs and outputs, without importing GTK."""
    from webstudio.project import load_app_state
    from webstudio.settings.defaults import (
        DEFAULT_PROJECT_CONFIG, DEFAULT_VARIABLES,
    )
    return load_app_state(
        path, DEFAULT_VARIABLES, DEFAULT_PROJECT_CONFIG,
        include_project=True)


def _load_subflows(directory=None, project_path=None):
    """The subflows a run can call: the project's own, then the library's
    (or an explicit override of it)."""
    from webstudio.project.local_subflows import (
        read_local_subflows, visible_subflows,
    )
    from webstudio.project.subflows import load_library
    # A corrupt subflow is reported on stderr so ``--json`` stdout stays
    # machine-readable.
    with contextlib.redirect_stdout(sys.stderr):
        library = load_library(directory)
    local = read_local_subflows(project_path) if project_path else []
    return visible_subflows(local, library)


def _prepare_variables(project_vars, project_inputs, input_values=None,
                       set_values=None):
    """Build the runtime variables and report input problems.

    Precedence is: saved variables, project-input defaults, ``--input``,
    then ``--set``.  A saved variable satisfies a required input, matching
    the editor's behavior.
    """
    from webstudio.project.subflows import (
        coerce_param_value, normalize_project_inputs, param_default_value,
    )
    variables = copy.deepcopy(project_vars or {})
    params = [
        param for param in normalize_project_inputs(project_inputs or [])
        if param.get("name")
    ]
    by_name = {param["name"]: param for param in params}
    problems = []
    set_values = set_values or {}
    for name, param in by_name.items():
        if (name in variables or name in (input_values or {})
                or name in set_values):
            continue
        if param.get("default") not in (None, ""):
            try:
                variables[name] = param_default_value(param)
            except Exception as exc:
                problems.append(f'Input "{name}": {exc}')
        elif param.get("required"):
            problems.append(f'Input "{name}": "{name}" is required.')
    for name, value in (input_values or {}).items():
        param = by_name.get(name)
        if param is None:
            problems.append(f'Unknown project input "{name}".')
            continue
        try:
            variables[name] = coerce_param_value(param, value)
        except Exception as exc:
            problems.append(f'Input "{name}": {exc}')
    variables.update(set_values)
    return variables, problems


def _validation_variables(value):
    """Replace secret values before static type checks.

    Validation must not read a keyring or expose a secret, and a secret
    reference is a string at runtime even though it is a descriptor in the
    project file.
    """
    from webstudio.secrets import is_secret
    if is_secret(value):
        return ""
    if isinstance(value, dict):
        return {
            key: _validation_variables(item) for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_validation_variables(item) for item in value]
    return value


def _validate_actions(actions, variables, subflows):
    """Validate every action in the tree, with its location."""
    from webstudio.actions.registry import validate_action
    safe_variables = _validation_variables(variables)
    problems = []
    for path, action in _walk_action_paths(actions):
        name = str(action.get("name") or "")
        try:
            messages = validate_action(
                action, variables=safe_variables, subflows=subflows)
        except Exception as exc:
            messages = [str(exc)]
        for message in messages:
            problems.append({
                "path": path,
                "action": name or "<missing>",
                "id": str(action.get("id") or ""),
                "message": str(message),
            })
    return problems


def _safe_json(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, default=str)


def validate_project(path, inputs=None, set_values=None,
                     subflow_library=None):
    """Check a project without executing it or writing project files.

    Returns a JSON-ready dictionary with ``ok``, ``exit_code``, counts, and
    a list of ``problems``.  This path deliberately imports no GTK or UI
    modules.
    """
    from webstudio.actions.tree import iter_actions

    result = {
        "ok": False,
        "exit_code": EXIT_VALIDATION,
        "project": os.path.abspath(os.fspath(path)),
        "action_count": 0,
        "inputs": [],
        "outputs": [],
        "subflows": [],
        "variables": [],
        "problems": [],
    }
    try:
        (actions, project_vars, _config, _locked, _chat,
         project_inputs, project_outputs) = _load_project(path)
        subflows = _load_subflows(subflow_library, path)
        variables, problems = _prepare_variables(
            project_vars, project_inputs, inputs, set_values)
    except Exception as exc:
        result["problems"].append({
            "path": "", "action": "", "id": "",
            "message": str(exc),
        })
        return result

    result["action_count"] = sum(1 for _ in iter_actions(actions))
    result["inputs"] = [
        str(param.get("name") or "") for param in project_inputs or []
    ]
    result["outputs"] = [str(name) for name in project_outputs or []]
    result["subflows"] = [
        str(item.get("name") or "") for item in subflows or []
    ]
    result["variables"] = sorted(str(name) for name in variables)
    for message in problems:
        result["problems"].append({
            "path": "", "action": "", "id": "", "message": message,
        })
    result["problems"].extend(
        _validate_actions(actions, variables, subflows))
    result["ok"] = not result["problems"]
    result["exit_code"] = (
        EXIT_SUCCESS if result["ok"] else EXIT_VALIDATION)
    return result


def _print_validation(result, json_output=False):
    if json_output:
        print(_safe_json(result))
        return
    if result["ok"]:
        print(
            f"Validation passed: {result['action_count']} action(s), "
            f"{len(result['subflows'])} subflow(s).")
        return
    for problem in result["problems"]:
        location = str(problem.get("path") or "")
        action = str(problem.get("action") or "")
        prefix = f"{location}: " if location else ""
        if action:
            prefix += f"{action}: "
        print(f"{prefix}{problem['message']}", file=sys.stderr)
    print(
        f"Validation failed: {len(result['problems'])} problem(s).",
        file=sys.stderr)


def _import_runtime():
    """Import GTK-dependent modules only when a run is actually starting."""
    from webstudio.browser.headless import HeadlessWindow
    from webstudio.browser.config import normalize_project_config
    from webstudio.browser.builtin import create_builtin_driver
    from webstudio.actions.runtime.browser import start_driver
    from webstudio.actions.runtime.interpreter import execute_actions
    from webstudio.actions.runtime.vfs import cleanup_run
    from webstudio.actions.runtime.execution.errors import ActionError
    from webstudio.actions.runtime.execution.journal import (
        canonical_project_hash, load_journal,
    )
    from webstudio.actions.runtime.execution.report import RunReport
    from webstudio.app.events import RunStarted
    from webstudio.project import load_app_state
    from webstudio.secrets import (
        SecretError, redact_text, redact_value, resolve_secret_refs,
    )
    from webstudio.settings.defaults import (
        DEFAULT_PROJECT_CONFIG, DEFAULT_VARIABLES,
    )
    from webstudio.settings.execution import (
        EXECUTION_SETTING_KEYS, strip_execution_settings,
    )
    from webstudio.settings.storage import load_app_settings
    from webstudio.utils.files import atomic_write_text
    return {
        "HeadlessWindow": HeadlessWindow,
        "normalize_project_config": normalize_project_config,
        "create_builtin_driver": create_builtin_driver,
        "start_driver": start_driver,
        "execute_actions": execute_actions,
        "cleanup_run": cleanup_run,
        "ActionError": ActionError,
        "RunStarted": RunStarted,
        "load_app_state": load_app_state,
        "DEFAULT_PROJECT_CONFIG": DEFAULT_PROJECT_CONFIG,
        "DEFAULT_VARIABLES": DEFAULT_VARIABLES,
        "strip_execution_settings": strip_execution_settings,
        "canonical_project_hash": canonical_project_hash,
        "load_journal": load_journal,
        "RunReport": RunReport,
        "SecretError": SecretError,
        "redact_text": redact_text,
        "redact_value": redact_value,
        "resolve_secret_refs": resolve_secret_refs,
        "EXECUTION_SETTING_KEYS": EXECUTION_SETTING_KEYS,
        "load_app_settings": load_app_settings,
        "atomic_write_text": atomic_write_text,
    }


def _project_hash(runtime, actions, variables, config, project_inputs,
                  project_outputs, subflows):
    """The same fingerprint the editor uses for journal resume."""
    hash_config = dict(config or {})
    with contextlib.redirect_stdout(sys.stderr):
        app_config = runtime["load_app_settings"]()
    for key in runtime["EXECUTION_SETTING_KEYS"]:
        if key in app_config:
            hash_config[key] = app_config[key]
    return runtime["canonical_project_hash"](
        actions, variables, hash_config, project_inputs, project_outputs,
        subflows)


def _emit_run_result(exit_code, status, message, json_output, report=None,
                     report_path=None, run_id="", redact_text=None,
                     redact_value=None, report_events=True):
    """Print the human or JSON result of a run."""
    safe_message = (
        redact_text(str(message)) if redact_text is not None
        else str(message))
    if json_output:
        payload = {
            "ok": exit_code == EXIT_SUCCESS,
            "status": status,
            "exit_code": exit_code,
            "run_id": run_id,
            "message": safe_message,
            "report_path": (
                os.path.abspath(report_path) if report_path else None),
            "report": report.data if report is not None else None,
        }
        if redact_value is not None:
            payload = redact_value(payload)
        print(_safe_json(payload))
        return exit_code
    if report_events:
        if exit_code == EXIT_SUCCESS:
            print(safe_message)
        else:
            print(safe_message, file=sys.stderr)
    return exit_code


def run_project(path, variables=None, run_timeout=0, offscreen=False,
                report_events=True, inputs=None, subflow_library=None,
                report_path=None, resume=False, json_output=False):
    """Load ``path`` and run its actions headlessly.

    Returns the exit code: 0 success, 1 run failure, 2 validation error,
    3 stopped by the user.
    """
    if offscreen:
        os.environ["WEBSTUDIO_HEADLESS_OFFSCREEN"] = "1"

    runtime = _import_runtime()
    run_id = uuid.uuid4().hex
    report = None
    journal = None
    redact_text = runtime["redact_text"]
    redact_value = runtime["redact_value"]

    try:
        (actions, project_vars, config, _locked, _chat,
         project_inputs, project_outputs) = runtime["load_app_state"](
            path, runtime["DEFAULT_VARIABLES"],
            runtime["DEFAULT_PROJECT_CONFIG"], include_project=True)
        subflows = _load_subflows(subflow_library, path)
    except Exception as exc:
        return _emit_run_result(
            EXIT_VALIDATION, "validation_error",
            f"Could not load the project: {exc}", json_output,
            run_id=run_id, redact_text=redact_text,
            redact_value=redact_value, report_events=report_events)

    config = runtime["normalize_project_config"](
        runtime["strip_execution_settings"](config))
    project_hash = _project_hash(
        runtime, actions, project_vars, config, project_inputs,
        project_outputs, subflows)

    try:
        if resume:
            journal = runtime["load_journal"](path)
            if journal is None or not journal.is_resumable():
                raise ValueError(
                    "There is no resumable run journal for this project.")
            if not journal.matches(project_hash):
                raise ValueError(
                    "The project changed since the journal was written, "
                    "so the run cannot be resumed safely.")
            if journal.status == "failed" and journal.failed_index is not None:
                start_index = journal.failed_index
                base_vars = copy.deepcopy(
                    journal.pre_snapshot or journal.variables)
                journal.prepare_retry(
                    start_index, base_vars, journal.variables)
            else:
                start_index = min(journal.next_index, len(actions))
                base_vars = copy.deepcopy(journal.variables)
                journal.mark_running()
        else:
            start_index = 0
            base_vars = project_vars
        runtime_vars, problems = _prepare_variables(
            base_vars, project_inputs, inputs, variables)
        if problems:
            raise ValueError(" ".join(problems))
        runtime_vars = runtime["resolve_secret_refs"](runtime_vars)
    except runtime["SecretError"] as exc:
        return _emit_run_result(
            EXIT_RUN_FAILED, "failed", f"Could not resolve a secret: {exc}",
            json_output, run_id=run_id, redact_text=redact_text,
            redact_value=redact_value, report_events=report_events)
    except Exception as exc:
        return _emit_run_result(
            EXIT_VALIDATION, "validation_error", str(exc), json_output,
            run_id=run_id, redact_text=redact_text,
            redact_value=redact_value, report_events=report_events)

    window = runtime["HeadlessWindow"]()
    window.install_signal_handlers()
    # The first tab binds to the project's profile, so the configuration must
    # be in place before ``start`` creates it.
    window.webdriver_config = config
    window.default_webdriver_config = {
        key: value for key, value in config.items()
        if key in ("max_loop_iterations", "run_timeout", "run_journal",
                   "failure_snapshots")
    }
    window.start()
    window.run_id = run_id
    window.is_running = True
    window.actions = actions
    window.variables = project_vars
    window.project_inputs = project_inputs
    window.project_outputs = project_outputs
    window.subflows = subflows
    window.state_file_path = os.path.abspath(os.fspath(path))
    if run_timeout > 0:
        window.webdriver_config["run_timeout"] = run_timeout

    if json_output or report_path:
        report = runtime["RunReport"](
            path,
            os.path.basename(os.fspath(path)).removesuffix(".webstudio"),
            project_hash, run_id, len(actions), durable=False)
        report.start(runtime_vars)
        if journal is not None:
            report.import_completed(journal.data.get("completed", []))

    status = "failed"
    exit_code = EXIT_RUN_FAILED
    message = "Run failed."
    error = None
    driver = None
    stdout_sink = (
        contextlib.redirect_stdout(sys.stderr)
        if json_output else contextlib.nullcontext())
    with stdout_sink:
        try:
            driver = runtime["start_driver"](window, None)
            window.enqueue_event(runtime["RunStarted"](run_id=run_id))
            if report_events and not json_output:
                print(f"Running {path} (run {run_id[:8]})")

            _driver, flow = runtime["execute_actions"](
                window, actions, runtime_vars, driver=driver, run_id=run_id,
                cleanup=True, start_index=start_index, journal=journal,
                run_report=report)

            for event in window.drain_events():
                if report_events and not json_output:
                    print(_event_summary(event))

            if flow is not None:
                from webstudio.actions.runtime.errors import ControlFlow
                if flow.kind is ControlFlow.STOP:
                    status = "stopped"
                    exit_code = EXIT_STOPPED
                    message = "Run stopped by user."
                else:
                    status = "failed"
                    exit_code = EXIT_RUN_FAILED
                    message = f"Run ended with {flow.kind}."
            else:
                status = "success"
                exit_code = EXIT_SUCCESS
                message = "Run completed successfully."
        except runtime["ActionError"] as exc:
            status = "failed"
            exit_code = EXIT_RUN_FAILED
            message = f"Action failed: {exc}"
            error = exc
        except Exception as exc:
            status = "failed"
            exit_code = EXIT_RUN_FAILED
            message = f"Run failed: {exc}"
            error = exc
        finally:
            window.is_running = False
            try:
                window.stop()
            except Exception:
                pass
            try:
                window.reset_incognito_session()
            except Exception:
                pass
            try:
                runtime["cleanup_run"](run_id)
            except Exception:
                pass

    if journal is not None:
        try:
            journal.finish(status)
        except Exception:
            pass
    if report is not None:
        try:
            report.finish(
                status, message, error=error, variables=runtime_vars)
        except Exception:
            pass
        if report_path:
            try:
                runtime["atomic_write_text"](
                    report_path, _safe_json(report.data))
            except Exception as exc:
                exit_code = EXIT_RUN_FAILED
                status = "failed"
                message = f"{message} Could not write the report: {exc}"
                if report_events and not json_output:
                    print(
                        f"Could not write the report: {exc}",
                        file=sys.stderr)

    return _emit_run_result(
        exit_code, status, message, json_output, report=report,
        report_path=report_path, run_id=run_id, redact_text=redact_text,
        redact_value=redact_value, report_events=report_events)


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="webstudio",
        description="Run WebStudio projects headlessly with the built-in browser.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser(
        "run", help="Run a project file headlessly.")
    run_parser.add_argument(
        "project", help="Path to the .webstudio project file.")
    run_parser.add_argument(
        "--input", action="append", metavar="NAME=VALUE",
        help="Set a declared project input (repeatable).")
    run_parser.add_argument(
        "--set", action="append", dest="set_vars", metavar="NAME=VALUE",
        help="Set a runtime variable (repeatable). Takes precedence over "
             "--input.")
    run_parser.add_argument(
        "--timeout", type=int, default=0, metavar="SECONDS",
        help="Run timeout in seconds. 0 means no deadline.")
    run_parser.add_argument(
        "--offscreen", action="store_true",
        help="Use GTK offscreen mode (no display compositor needed).")
    run_parser.add_argument(
        "--subflow-library", metavar="DIR",
        help="Read subflows from this directory instead of the application "
             "library.")
    run_parser.add_argument(
        "--report", metavar="PATH",
        help="Write a JSON run report to PATH.")
    run_parser.add_argument(
        "--resume", action="store_true",
        help="Resume the project's unfinished run journal.")
    run_parser.add_argument(
        "--dry-run", action="store_true",
        help="Validate the project without executing it.")
    run_parser.add_argument(
        "--json", action="store_true", dest="json_output",
        help="Write machine-readable JSON to stdout.")

    args = parser.parse_args(argv)

    if args.command != "run":
        parser.print_help()
        return EXIT_VALIDATION

    # The importable registry is built-ins only; a real run needs the same
    # user provider manifests the desktop app loads during startup.
    from webstudio.ai.providers import registry
    registry.reload_providers()
    # Actions that installed extensions provide, so a project that uses them
    # validates and runs the same as in the editor.
    from webstudio.extensions.store import load_installed
    with contextlib.redirect_stdout(sys.stderr):
        load_installed()

    try:
        inputs = _parse_assignments(args.input, "--input")
        set_values = _parse_assignments(args.set_vars or [], "--set")
    except ValueError as exc:
        if args.json_output:
            print(_safe_json({
                "ok": False,
                "status": "validation_error",
                "exit_code": EXIT_VALIDATION,
                "message": str(exc),
            }))
        else:
            print(str(exc), file=sys.stderr)
        return EXIT_VALIDATION

    if args.dry_run:
        result = validate_project(
            args.project, inputs=inputs, set_values=set_values,
            subflow_library=args.subflow_library)
        _print_validation(result, json_output=args.json_output)
        return result["exit_code"]

    # The headless command may be the first entry point used after an update,
    # so load user provider manifests before loading the project or settings.
    from webstudio.ai.providers import registry
    provider_output = (
        contextlib.redirect_stdout(sys.stderr)
        if args.json_output else contextlib.nullcontext())
    with provider_output:
        registry.reload_providers()
    return run_project(
        args.project, variables=set_values, run_timeout=args.timeout,
        offscreen=args.offscreen, inputs=inputs,
        subflow_library=args.subflow_library, report_path=args.report,
        resume=args.resume, json_output=args.json_output)


if __name__ == "__main__":
    sys.exit(main())
