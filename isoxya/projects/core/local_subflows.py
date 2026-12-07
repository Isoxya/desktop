# -*- coding: utf-8 -*-
"""Subflows that live inside a project file.

A local subflow is an ordinary subflow (see :mod:`isoxya.projects.core.subflows`)
whose actions and input defaults are stored in the project that uses it, under
``local_subflows``.  It is called with the same ``Call_Subflow`` action and
follows the same rules: inputs in, a ``Return`` dictionary out, a local scope.
Where it is stored is the only difference, so the project travels with its
helpers and editing one cannot change another project.

In memory a local subflow is a record with ``local`` set and no ``path``.
Everything that reads subflows (the runtime, the dialogs, the AI tools) reads
these.
"""

import copy

from isoxya import variables as variable_module
from isoxya.actions.tree import ensure_action_ids
from isoxya.projects.core.errors import StateLoadError
from isoxya.projects.core.subflows import (
    normalize_subflow_description, normalize_subflow_input_descriptions,
    normalize_subflow_inputs, normalize_subflow_resolution,
    normalize_subflow_tab_mode, normalize_subflow_tab_profile,
)
from isoxya.secrets import decode_secret_values, encode_secret_values

MAX_NAME_LENGTH = 80


def clean_name(name):
    """A subflow name as typed, without the whitespace around it."""
    return " ".join(str(name or "").split())


def name_problem(name):
    """Why ``name`` cannot name a subflow, or ``""``."""
    name = clean_name(name)
    if not name:
        return "Give the subflow a name."
    if len(name) > MAX_NAME_LENGTH:
        return f"Use at most {MAX_NAME_LENGTH} characters."
    if any(ch in name for ch in "=@\n\r"):
        return "A subflow name cannot contain =, @ or line breaks."
    return ""


def local_record(name, actions=None, variables=None, inputs=None,
                 description="", input_descriptions=None, tab_mode=None,
                 tab_profile=None, resolution=None):
    """The in-memory record of one local subflow."""
    name = clean_name(name)
    return {
        "id": name,
        "name": name,
        "path": "",
        "actions": actions if actions is not None else [],
        "variables": variables if variables is not None else {},
        "webdriver_config": {},
        "project_locked": False,
        "chat": [],
        "subflow_inputs": inputs,
        "subflow_description": str(description or ""),
        "subflow_input_descriptions": dict(input_descriptions or {}),
        "subflow_tab_mode": tab_mode,
        "subflow_tab_profile": tab_profile,
        "subflow_resolution": resolution,
        "missing": False,
        "loaded": True,
        "local": True,
    }


def is_local(subflow):
    return isinstance(subflow, dict) and bool(subflow.get("local"))


def visible_subflows(local):
    """The subflows a call can name in this project."""
    return list(local or [])


def find_local(records, name):
    wanted = clean_name(name).lower()
    if not wanted:
        return None
    for record in records or []:
        if clean_name(record.get("name")).lower() == wanted:
            return record
    return None


def unique_name(records, wanted):
    """A name no local subflow has yet."""
    base = clean_name(wanted) or "Subflow"
    if find_local(records, base) is None:
        return base
    counter = 2
    while find_local(records, f"{base} {counter}") is not None:
        counter += 1
    return f"{base} {counter}"


# -- saving and loading --------------------------------------------------------- #
def to_storage(records):
    """The JSON form of a project's local subflows."""
    stored = []
    for record in records or []:
        variables = record.get("variables") or {}
        entry = {
            "name": clean_name(record.get("name")),
            "actions": copy.deepcopy(record.get("actions") or []),
            "variables": encode_secret_values(variables),
        }
        inputs = record.get("subflow_inputs")
        if inputs is not None:
            entry["inputs"] = normalize_subflow_inputs(inputs, variables)
        description = normalize_subflow_description(
            record.get("subflow_description") or None)
        if description:
            entry["description"] = description
        described = normalize_subflow_input_descriptions(
            record.get("subflow_input_descriptions") or None, variables)
        if described:
            entry["input_descriptions"] = described
        tab_mode = normalize_subflow_tab_mode(record.get("subflow_tab_mode"))
        if tab_mode is not None:
            entry["tab_mode"] = tab_mode
        tab_profile = normalize_subflow_tab_profile(
            record.get("subflow_tab_profile"))
        if tab_profile:
            entry["tab_profile"] = tab_profile
        resolution = normalize_subflow_resolution(
            record.get("subflow_resolution"))
        if resolution:
            entry["resolution"] = resolution
        stored.append(entry)
    return stored


def from_storage(value, validate_actions=None):
    """The in-memory records for a project's saved ``local_subflows``."""
    if value is None:
        return []
    if not isinstance(value, list):
        raise StateLoadError("'local_subflows' is not a list.")
    records = []
    for index, entry in enumerate(value):
        where = f"local_subflows[{index}]"
        if not isinstance(entry, dict):
            raise StateLoadError(f"'{where}' is not an object.")
        problem = name_problem(entry.get("name"))
        if problem:
            raise StateLoadError(f"'{where}' has a bad name: {problem}")
        name = clean_name(entry["name"])
        if find_local(records, name) is not None:
            raise StateLoadError(f'Two local subflows are named "{name}".')
        actions = entry.get("actions", [])
        if validate_actions is not None:
            validate_actions(actions, f"{where}.actions")
        elif not isinstance(actions, list):
            raise StateLoadError(f"'{where}.actions' is not a list.")
        ensure_action_ids(actions)
        variables = entry.get("variables", {})
        if not isinstance(variables, dict):
            raise StateLoadError(f"'{where}.variables' is not a dictionary.")
        variables = variable_module.as_variable_lists(
            decode_secret_values(variables))
        records.append(local_record(
            name, actions, variables,
            normalize_subflow_inputs(entry.get("inputs"), variables),
            normalize_subflow_description(entry.get("description")) or "",
            normalize_subflow_input_descriptions(
                entry.get("input_descriptions"), variables) or {},
            normalize_subflow_tab_mode(entry.get("tab_mode")),
            normalize_subflow_tab_profile(entry.get("tab_profile")),
            normalize_subflow_resolution(entry.get("resolution"))))
    return records


def read_local_subflows(path):
    """The local subflows saved in a project file, without loading the rest."""
    from isoxya.projects.core.archive import read_project_json

    data = read_project_json(path)
    value = data.get("local_subflows") if isinstance(data, dict) else None
    return from_storage(value)
