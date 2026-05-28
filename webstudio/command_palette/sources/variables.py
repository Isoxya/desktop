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
