# -*- coding: utf-8 -*-
"""What the subflow commands do to the app-level project library."""

import copy
import os

from webstudio.actions.registry import new_action, validate_action
from webstudio.actions.tree import action_list, action_path, strip_action_ids
from webstudio.command_engine.handlers.common import (
    arguments, guard, words_only,
)
from webstudio.command_engine.language import CommandError
from webstudio.project.subflows import (
    create_subflow, delete_subflow, export_subflow, find_subflow,
    import_subflow_file, load_library, rename_subflow, unique_subflow_name,
)


def _subflows(target):
    subflows = getattr(target, "subflows", None)
    if not isinstance(subflows, list):
        subflows = []
        target.subflows = subflows
    return subflows


def _refresh_library(target):
    target.subflows = load_library()
    refresh = getattr(target, "refresh_subflows", None)
    if callable(refresh):
        refresh()
    rebuild = getattr(target, "rebuild_list_box", None)
    if callable(rebuild):
        rebuild()


def _name_taken(subflows, name):
    wanted = str(name or "").strip().lower()
    return any(str(item.get("name") or "").strip().lower() == wanted
               for item in subflows)


def add_subflow(target, tail, context=None):
    named, settings = arguments(tail)
    settings = dict(settings)
    name = str(settings.get("name") or (named[0] if named else "")).strip()
    if len(named) > 1:
        raise CommandError(f'"{named[1]}" is not part of this command.')
    if not name:
        raise CommandError("A subflow needs a name.")
    subflows = _subflows(target)
    if _name_taken(subflows, name):
        raise CommandError(f'A subflow named "{name}" already exists.')
    guard(target)
    try:
        create_subflow(
            name, variables={},
            webdriver_config=getattr(target, "webdriver_config", None) or {})
    except Exception as exc:
        raise CommandError(str(exc)) from exc
    _refresh_library(target)
    created = find_subflow(target.subflows, name)
    if context is not None:
        context["added_subflow"] = created or {}
    return f'Added subflow "{name}".'


def rename_subflow_command(target, tail, context=None):
    named, settings = words_only(tail, 1)
    settings = dict(settings)
    if not named:
        raise CommandError("Name the subflow to rename.")
    new_name = str(settings.get("name") or "").strip()
    if not new_name:
        raise CommandError("A subflow needs a new name.")
    subflow = find_subflow(_subflows(target), named[0])
    if subflow is None:
        raise CommandError(f'There is no subflow called "{named[0]}".')
    guard(target)
    try:
        rename_subflow(subflow["path"], new_name)
    except Exception as exc:
        raise CommandError(str(exc)) from exc
    _refresh_library(target)
    return f'Renamed subflow "{subflow.get("name")}" to "{new_name}".'


def delete_subflow_command(target, tail, context=None):
    named, _settings = words_only(tail, 1)
    if not named:
        raise CommandError("Name the subflow to delete.")
    subflow = find_subflow(_subflows(target), named[0])
    if subflow is None:
        raise CommandError(f'There is no subflow called "{named[0]}".')
    guard(target)
    try:
        delete_subflow(subflow["path"])
    except Exception as exc:
        raise CommandError(str(exc)) from exc
    _refresh_library(target)
    return f'Deleted subflow "{subflow.get("name")}".'


def extract_action_to_subflow(target, tail, context=None):
    """Move one action into a new subflow project and call it in place."""
    named, settings = arguments(tail)
    settings = dict(settings)
    if len(named) != 1:
        raise CommandError("Name one action id to extract.")
    extra = [key for key in settings if key not in ("name", "save_to")]
    if extra:
        raise CommandError(f'"{extra[0]}" is not part of this command.')
    subflows = _subflows(target)
    name = str(settings.get("name") or "").strip()
    if not name:
        name = unique_subflow_name(subflows, "Subflow")
    if _name_taken(subflows, name):
        raise CommandError(f'A subflow named "{name}" already exists.')
    save_to = str(settings.get("save_to") or "").strip()

    path, action = action_path(target.actions, named[0])
    holding = action_list(target.actions, path)
    index = path[-1] - 1

    body_action = copy.deepcopy(action)
    strip_action_ids(body_action)
    returning = new_action("Return", target)
    returning["variables"] = ""
    try:
        create_subflow(
            name,
            actions=[body_action, returning],
            variables=copy.deepcopy(getattr(target, "variables", {}) or {}),
            webdriver_config=copy.deepcopy(
                getattr(target, "webdriver_config", {}) or {}),
        )
    except Exception as exc:
        raise CommandError(str(exc)) from exc

    created = find_subflow(load_library(), name)
    call = new_action("Call_Subflow", target)
    call["subflow"] = name
    call["arguments"] = ""
    call["save_to"] = save_to
    problems = validate_action(
        call, variables=getattr(target, "variables", None),
        subflows=([created] if created else []))
    if problems:
        try:
            delete_subflow(created["path"])
        except Exception:
            pass
        raise CommandError(" ".join(problems))

    guard(target)
    target.push_undo_state()
    del holding[index]
    holding.insert(index, call)
    target.command_changed()
    _refresh_library(target)
    if context is not None:
        context["added_subflow"] = created or {}
    action_name = action.get("name", "the action")
    return f'Extracted "{action_name}" into subflow "{name}".'


def import_subflow_file_command(target, tail, context=None):
    _named, settings = arguments(tail)
    settings = dict(settings)
    path = str(settings.get("path") or "").strip()
    if not path:
        raise CommandError("Name the .webstudio file to import.")
    guard(target)
    context = context or {}
    try:
        subflow = import_subflow_file(
            path,
            install_embedded_profile=context.get(
                "install_embedded_profile", True),
            install_embedded_subflows=context.get(
                "install_embedded_subflows", True),
            profile_name=context.get("profile_name"),
            profile_token=context.get("profile_token"),
        )
    except Exception as exc:
        raise CommandError(str(exc)) from exc
    _refresh_library(target)
    if context is not None:
        context["added_subflow"] = find_subflow(
            target.subflows, subflow.get("id")) or subflow
    return f'Imported subflow "{subflow["name"]}".'


def export_subflow_file(target, tail, context=None):
    named, settings = words_only(tail, 1)
    settings = dict(settings)
    if not named:
        raise CommandError("Name the subflow to export.")
    path = str(settings.get("path") or "").strip()
    if not path:
        raise CommandError("Name the destination file.")
    subflow = find_subflow(_subflows(target), named[0])
    if subflow is None:
        raise CommandError(f'There is no subflow called "{named[0]}".')
    try:
        export_subflow(subflow["path"], path)
    except Exception as exc:
        raise CommandError(f"The subflow could not be written: {exc}") from exc
    return f'Exported subflow "{subflow.get("name")}" to {os.path.basename(path)}.'


HANDLERS = {
    "subflows/add": add_subflow,
    "subflows/rename": rename_subflow_command,
    "subflows/delete": delete_subflow_command,
    "subflows/extract": extract_action_to_subflow,
    "subflows/import": import_subflow_file_command,
    "subflows/export": export_subflow_file,
}
