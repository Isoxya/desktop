# -*- coding: utf-8 -*-
"""What the run commands do: prepare a run request, or stop the run."""

from isoxya.command_engine.handlers.common import words_only
from isoxya.command_engine.language import CommandError
from isoxya.command_engine.outcomes import CommandOutcome


def run_action(target, tail, context=None):
    """Run one saved action or block, including its control-flow siblings."""
    named, _settings = words_only(tail, 1)
    if not named:
        raise CommandError("No action or block id was given.")
    from isoxya.ai.agent.tools.run import _saved_run_request
    request = _saved_run_request(target, named[0])
    return CommandOutcome(
        message=f"Run {named[0]} without changing the project.",
        run_request=request,
    )


def run_document(target, tail, context=None):
    """Run the open project or subflow from the top."""
    from isoxya.ai.agent.tools.run import _document_run_request
    request = _document_run_request(target)
    return CommandOutcome(
        message="Run the open document without changing the project.",
        run_request=request,
    )


def run_stop(target, tail, context=None):
    """Stop the current run."""
    if not (getattr(target, "is_running", False)
            or getattr(target, "run_complete", False)
            or getattr(target, "run_failed_pending", False)):
        return "Nothing is running."
    stopper = getattr(target, "stop_run_from_command", None)
    if not callable(stopper):
        stopper = getattr(target, "stop_test_run", None)
    if not callable(stopper):
        raise CommandError("This window cannot stop the run from here.")
    stopper()
    return "Stopping the run."


HANDLERS = {
    "run/action": run_action,
    "run/document": run_document,
    "run/stop": run_stop,
}
