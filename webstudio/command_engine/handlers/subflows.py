# -*- coding: utf-8 -*-
"""Making, opening, renaming and removing a project's subflows."""

from webstudio.command_engine.handlers.common import no_arguments, words_only
from webstudio.command_engine.language import CommandError
from webstudio.graph import extract, subflow_ops
from webstudio.graph.edit import GraphEditError
from webstudio.project.subflows import find_subflow


def _plain(arguments_text, most, what):
    named, settings = words_only(arguments_text, most)
    if settings:
        raise CommandError(
            f'"{settings[0][0]}" is not part of this command: {what}.')
    return named


def _library_names(target):
    return [str(item.get("name") or "")
            for item in getattr(target, "subflows", None) or []
            if not item.get("local")]


def switch_to_subflow(target, tail, context=None):
    """Open one of the project's subflows in the editor."""
    named = _plain(tail, 1, "open a subflow by its name only")
    if not named:
        raise CommandError("Name the subflow to open.")
    reference = named[0]
    subflow = find_subflow(getattr(target, "subflows", None) or [], reference)
    if subflow is None:
        raise CommandError(f'No subflow named "{reference}" is installed.')
    name = subflow.get("name") or reference
    local = bool(subflow.get("local"))
    if not local and subflow.get("subflow_protected"):
        raise CommandError(
            f'The subflow "{name}" is protected and cannot be opened '
            "through commands. Edit it manually in the Subflow Library "
            "instead.")
    # A subflow of the project is part of the same document, so nothing has
    # to be saved first.
    if not local and getattr(target, "has_unsaved_changes", False):
        raise CommandError(
            "Save the current project before switching to a subflow.")
    if not target.switch_to_subflow(reference):
        raise CommandError(f'The subflow "{name}" could not be opened.')
    return f'Opened subflow "{name}".'


def switch_back_to_project(target, tail, context=None):
    """Leave the open subflow and return to the calling project."""
    no_arguments(tail, "subflows\\switch_back")
    local = bool(getattr(target, "active_local_subflow", ""))
    if not local:
        if not getattr(target, "main_project_path", None):
            raise CommandError(
                "There is no project to return to. Open a project first.")
        if getattr(target, "has_unsaved_changes", False):
            raise CommandError(
                "Save the subflow before returning to the project.")
    if not target.switch_back_to_project():
        raise CommandError("The project could not be reopened.")
    return "Returned to the project."


def new_subflow(target, tail, context=None):
    """Add an empty subflow to the project."""
    named = _plain(tail, 1, "give the name only")
    if not named:
        raise CommandError("Name the new subflow.")
    try:
        record = subflow_ops.create_local(target, named[0])
    except GraphEditError as exc:
        raise CommandError(str(exc)) from exc
    name = record["name"]
    return (f'Made the subflow "{name}". Open it with '
            f"subflows\\switch_to\\{name} to add its actions.")


def extract_subflow(target, tail, context=None):
    """Move actions into a new subflow and call it."""
    named = _plain(tail, 3, "name the subflow, then the first and last ids")
    if len(named) < 2:
        raise CommandError(
            "Give the name of the new subflow and the id of the action to "
            "move.")
    name, first = named[0], named[1]
    last = named[2] if len(named) > 2 else ""
    try:
        ids = extract.ids_between(target, first, last)
        result, call = extract.extract_to_local(
            target, ids, name, _library_names(target))
    except GraphEditError as exc:
        raise CommandError(str(exc)) from exc
    note = (" " + " ".join(result.warnings)) if result.warnings else ""
    return (
        f'Moved {len(ids)} action{"s" if len(ids) != 1 else ""} into the '
        f'subflow "{result.name}"; {call.get("id", "a call")} '
        "(Call_Subflow) runs it now. "
        f"Passed in: {', '.join(result.inputs) or 'nothing'}. "
        f"Handed back: {', '.join(result.outputs) or 'nothing'}." + note)


def rename_subflow(target, tail, context=None):
    """Rename a subflow of the project and update its callers."""
    named = _plain(tail, 2, "give the subflow and its new name")
    if len(named) < 2:
        raise CommandError("Give the subflow and the new name.")
    try:
        count = subflow_ops.rename_local(target, named[0], named[1])
    except GraphEditError as exc:
        raise CommandError(str(exc)) from exc
    return (f'Renamed to "{named[1].strip()}". {count} call'
            f'{"s" if count != 1 else ""} updated.')


def delete_subflow(target, tail, context=None):
    """Remove a subflow nothing calls."""
    named = _plain(tail, 1, "give the subflow name only")
    if not named:
        raise CommandError("Name the subflow to delete.")
    try:
        subflow_ops.delete_local(target, named[0])
    except GraphEditError as exc:
        raise CommandError(str(exc)) from exc
    return f'Deleted the subflow "{named[0].strip()}".'


HANDLERS = {
    "subflows/switch_to": switch_to_subflow,
    "subflows/switch_back": switch_back_to_project,
    "subflows/new": new_subflow,
    "subflows/extract": extract_subflow,
    "subflows/rename": rename_subflow,
    "subflows/delete": delete_subflow,
}
