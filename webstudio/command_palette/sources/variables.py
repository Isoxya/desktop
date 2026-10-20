# -*- coding: utf-8 -*-
"""Variable paths for the palette."""

from webstudio import variables as variable_module
from webstudio.command_engine.language import SEPARATOR, escape_piece


def variable_candidates(palette, accepts=()):
    """Every variable, including the ones inside dictionaries."""
    found = list(variable_module.walk(palette.variables))
    if accepts:
        found = [(name, value) for name, value in found
                 if isinstance(value, accepts)]
    return found


def transient_choice_entries(palette, typing="", insert_separator=False):
    """The transient registry entries, which have no variables-dict value."""
    needle = str(typing or "").strip().lstrip("@").lower()
    entries = []
    for entry in getattr(palette, "variable_meta", None) or []:
        name = getattr(entry, "name", None) if not isinstance(entry, dict) \
            else entry.get("name")
        transient = (getattr(entry, "transient", False)
                     if not isinstance(entry, dict)
                     else entry.get("kind") == "transient"
                     or bool(entry.get("hidden")))
        if not name or not transient:
            continue
        if needle and needle not in str(name).lower():
            continue
        insert = escape_piece(str(name)) + (
            SEPARATOR if insert_separator else "")
        entries.append((str(name), "Transient value", insert))
    return entries


def variable_choice_entries(palette, typing="", only_dict=False,
                            only_containers=False, insert_separator=False,
                            exclude=""):
    """The variables of the project, keyed by their path."""
    needle = str(typing or "").strip().lstrip("@").lower()
    excluded = str(exclude or "").strip()
    accepts = ((dict,) if only_dict else
               ((dict, list) if only_containers else ()))
    entries = []
    for name, value in variable_candidates(palette, accepts):
        if excluded and (name == excluded
                         or name.startswith(excluded + ".")
                         or name.startswith(excluded + "[")):
            continue
        if needle and needle not in name.lower():
            continue
        insert = escape_piece(name) + (SEPARATOR if insert_separator else "")
        entries.append((name, variable_module.describe(value), insert))
    return entries
