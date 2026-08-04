# -*- coding: utf-8 -*-
"""Headless CLI for running WebStudio projects with the built-in browser.

Usage::

    python3 -m webstudio.cli run path/to/project.webstudio [--var name=value] ...

The CLI never opens the application window.  It creates a hidden
:class:`webstudio.browser.headless.HeadlessWindow`, attaches the built-in
WebKitGTK driver, and runs the project's actions.  No GTK widgets, no
Selenium, no external browser.

GTK-dependent imports are lazy so ``python3 -m webstudio.cli --help`` works
even on a machine without a working GTK stack.
"""

import argparse
import os
import sys
import uuid


def _parse_variables(items):
    """Turn ``["name=value", "name2=value2"]`` into a dict."""
    variables = {}
    for item in items or []:
        if "=" not in item:
            raise SystemExit(f"Invalid variable '{item}': use name=value")
        name, value = item.split("=", 1)
        variables[name.strip()] = value
    return variables


def _event_summary(event):
    """A one-line description of a run event for the CLI log."""
    from webstudio.app.events import (
        ActionStarted, ActionFinished, ActionFailed, StatusUpdate,
        VariablesUpdated,
    )
    if isinstance(event, ActionStarted):
        return f"  → {event.action.get('name', '?')}"
    if isinstance(event, ActionFinished):
        return f"  ✓ {event.action.get('name', '?')} ({event.status})"
    if isinstance(event, ActionFailed):
        return f"  ✗ {event.action.get('name', '?')} failed"
    if isinstance(event, StatusUpdate):
        return f"  · {event.text}"
    if isinstance(event, VariablesUpdated):
        return "  · variables updated"
    return f"  · {type(event).__name__}"


def _import_runtime():
    """Import GTK-dependent modules only when a run is actually starting."""
    from webstudio.browser.headless import HeadlessWindow
    from webstudio.browser.config import normalize_project_config
    from webstudio.browser.builtin import create_builtin_driver
    from webstudio.actions.runtime.browser import start_driver
    from webstudio.actions.runtime.interpreter import execute_actions
    from webstudio.actions.runtime.vfs import cleanup_run
    from webstudio.actions.runtime.execution.errors import ActionError
    from webstudio.app.events import RunStarted
    from webstudio.project import load_app_state
    from webstudio.settings.defaults import (
        DEFAULT_PROJECT_CONFIG, DEFAULT_VARIABLES,
    )
    from webstudio.settings.execution import strip_execution_settings
    return (HeadlessWindow, normalize_project_config, create_builtin_driver,
            start_driver, execute_actions, cleanup_run, ActionError, RunStarted,
            load_app_state, DEFAULT_PROJECT_CONFIG, DEFAULT_VARIABLES,
            strip_execution_settings)


def run_project(path, variables=None, run_timeout=0, offscreen=False,
                report_events=True):
    """Load ``path`` and run its actions headlessly.

    Returns the exit code: 0 for success, non-zero for failure.
    """
    if offscreen:
        os.environ["WEBSTUDIO_HEADLESS_OFFSCREEN"] = "1"

    (HeadlessWindow, normalize_project_config, create_builtin_driver,
     start_driver, execute_actions, cleanup_run, ActionError, RunStarted,
     load_app_state, DEFAULT_PROJECT_CONFIG, DEFAULT_VARIABLES,
     strip_execution_settings) = _import_runtime()

    window = HeadlessWindow()
    window.install_signal_handlers()
    window.start()

    run_id = uuid.uuid4().hex
    window.run_id = run_id
    window.is_running = True

    # Load the project.  Legacy external browser configs are normalized to
    # the built-in browser on load (B5).
    actions, project_vars, config, _locked, _chat = load_app_state(
        path, DEFAULT_VARIABLES, DEFAULT_PROJECT_CONFIG)

    config = normalize_project_config(strip_execution_settings(config))
    window.webdriver_config = config
    window.default_webdriver_config = {
        k: v for k, v in config.items()
        if k in ("max_loop_iterations", "run_timeout", "run_journal",
                 "failure_snapshots")
    }

    runtime_vars = dict(project_vars)
    if variables:
        runtime_vars.update(variables)

    if run_timeout > 0:
        window.webdriver_config["run_timeout"] = run_timeout

    driver = None
    exit_code = 0
    try:
        driver = start_driver(window, None)

        window.enqueue_event(RunStarted(run_id=run_id))
        if report_events:
            print(f"Running {path} (run {run_id[:8]})")

        result_driver, flow = execute_actions(
            window, actions, runtime_vars, driver=driver, run_id=run_id,
            cleanup=True)

        # Drain any remaining events.
        for event in window.drain_events():
            if report_events:
                print(_event_summary(event))

        if flow is not None:
            from webstudio.actions.runtime.errors import ControlFlow
            if flow.kind is ControlFlow.STOP:
                if report_events:
                    print("Run stopped by user.")
                exit_code = 0
            else:
                if report_events:
                    print(f"Run ended with {flow.kind}.")
                exit_code = 1
        else:
            if report_events:
                print("Run completed successfully.")

    except ActionError as exc:
        exit_code = 1
        if report_events:
            print(f"Action failed: {exc}", file=sys.stderr)
            if exc.details:
                print(f"  details: {exc.details}", file=sys.stderr)
    except Exception as exc:  # Keep the exit code meaningful.
        exit_code = 1
        if report_events:
            print(f"Run failed: {exc}", file=sys.stderr)
    finally:
        window.is_running = False
        window.stop()
        try:
            cleanup_run(run_id)
        except Exception:
            pass

    return exit_code


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="webstudio",
        description="Run WebStudio projects headlessly with the built-in browser.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser(
        "run", help="Run a project file headlessly.")
    run_parser.add_argument("project", help="Path to the .webstudio project file.")
    run_parser.add_argument(
        "--var", action="append", metavar="NAME=VALUE",
        help="Set a runtime variable (repeatable).")
    run_parser.add_argument(
        "--timeout", type=int, default=0, metavar="SECONDS",
        help="Run timeout in seconds. 0 means no deadline.")
    run_parser.add_argument(
        "--offscreen", action="store_true",
        help="Use GTK offscreen mode (no display compositor needed).")

    args = parser.parse_args(argv)

    if args.command == "run":
        # The headless command may be the first entry point used after an
        # update, so migrate before loading the project or its settings.
        from webstudio.app.migration import migrate_legacy_data
        migrate_legacy_data()
        variables = _parse_variables(args.var)
        return run_project(
            args.project, variables=variables, run_timeout=args.timeout,
            offscreen=args.offscreen)

    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
