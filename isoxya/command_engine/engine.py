# -*- coding: utf-8 -*-
"""Read, check and carry out a command line."""

from isoxya.actions.tree import ActionTreeError
from isoxya.browser.selection import SelectionError
from isoxya.command_engine.checks import CHECKS
from isoxya.command_engine.definitions import command_steps
from isoxya.command_engine.handlers import HANDLERS
from isoxya.command_engine.language import (
    CommandError, advance, parse_command, provided_settings, split_arguments,
)
from isoxya.command_engine.outcomes import CommandOutcome
from isoxya.variables.tree import VariablePathError

_DOMAIN_ERRORS = (ActionTreeError, VariablePathError, SelectionError)


def run(target, command, tail, context=None):
    """Carry out a command.  Returns what to tell the user.

    ``context`` carries things the command line cannot say, such as the
    block a freshly built action is to go into.  The same command line is
    used by the palette and by the dialogs.
    """
    if target.is_running and command["id"] != "run/stop":
        raise CommandError(
            "Stop the automation before using commands.")
    handler = HANDLERS.get(command["id"])
    if handler is None:
        raise CommandError(
            f"There is nothing to do for \"{command['id']}\".")
    try:
        return handler(target, tail, context=context)
    except _DOMAIN_ERRORS as exc:
        raise CommandError(str(exc)) from exc


def carry_out(target, text, context=None):
    """Read a command line and carry it out.

    This is the one way into the command engine: the palette and every
    dialog built from the schema use it, so neither can drift from the
    other.  Successful writes are also handed to the target's command history;
    run requests are run events, not undoable edits, so they are not recorded.
    """
    command, tail = parse_command(text)
    undo_before = len(getattr(target, "undo_stack", None) or [])
    outcome = run(target, command, tail, context=context)
    message = outcome.message if isinstance(outcome, CommandOutcome) else outcome
    is_run = (
        str(command.get("id") or "").startswith("run/")
        or (isinstance(outcome, CommandOutcome)
            and outcome.run_request is not None))
    recorder = getattr(target, "record_command_history", None)
    if not is_run and callable(recorder):
        try:
            recorder(command, text, message, undo_before)
        except Exception as exc:
            # History is a convenience; it must never turn a command that
            # already happened into an error.
            print(f"Could not record command history: {exc}")
    return outcome


def is_complete(command, tail, project=None):
    """Whether a command line says everything the command needs.

    ``project`` is the command target (or anything with ``actions`` and
    ``variables``); it lets a check look at what a change would become.
    """
    if (project is not None and getattr(project, "is_running", False)
            and command["id"] != "run/stop"):
        return False
    steps = command_steps(command)
    provided = {}
    if not steps:
        if split_arguments(tail):
            return False
    else:
        index, provided = advance(steps, split_arguments(tail))
        extra = provided_settings(command, provided)

        for position, step in enumerate(steps):
            if step.get("dynamic"):
                if len(extra) < int(step.get("at_least") or 0):
                    return False
                continue
            if not step.get("required"):
                continue
            if position > index:
                return False
            key = step.get("key")
            if key not in provided:
                return False
            if (not step.get("allow_empty")
                    and not str(provided.get(key) or "").strip()):
                return False

    check_name = (command.get("params") or {}).get("check")
    if check_name:
        checker = CHECKS.get(str(check_name))
        if checker is None:
            return False
        return bool(checker(provided, project, command))
    return True
