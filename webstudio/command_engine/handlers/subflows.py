# -*- coding: utf-8 -*-
"""Opening a library subflow in the editor, and returning to the project."""

from webstudio.command_engine.handlers.common import no_arguments, words_only
from webstudio.command_engine.language import CommandError
from webstudio.project.subflows import find_subflow


def switch_to_subflow(target, tail, context=None):
    """Open an unprotected library subflow in the editor."""
    named, settings = words_only(tail, 1)
    if settings:
        raise CommandError("Open a subflow by its name only.")
    if not named:
        raise CommandError("Name the subflow to open.")
    reference = named[0]
    subflow = find_subflow(getattr(target, "subflows", None) or [], reference)
    if subflow is None:
        raise CommandError(f'No subflow named "{reference}" is installed.')
    if subflow.get("subflow_protected"):
        raise CommandError(
            f'The subflow "{subflow.get("name") or reference}" is protected '
            "and cannot be opened through commands. Edit it manually in the "
            "Subflow Library instead.")
    if getattr(target, "has_unsaved_changes", False):
        raise CommandError(
            "Save the current project before switching to a subflow.")
    if not target.switch_to_subflow(reference):
        raise CommandError(
            f'The subflow "{subflow.get("name") or reference}" could not be '
            "opened.")
    return f'Opened subflow "{subflow.get("name") or reference}".'


def switch_back_to_project(target, tail, context=None):
    """Leave the open subflow and return to the calling project."""
    no_arguments(tail, "subflows\\switch_back")
    if not getattr(target, "main_project_path", None):
        raise CommandError(
            "There is no project to return to. Open a project first.")
    if getattr(target, "has_unsaved_changes", False):
        raise CommandError(
            "Save the subflow before returning to the project.")
    if not target.switch_back_to_project():
        raise CommandError("The project could not be reopened.")
    return "Returned to the project."


HANDLERS = {
    "subflows/switch_to": switch_to_subflow,
    "subflows/switch_back": switch_back_to_project,
}
