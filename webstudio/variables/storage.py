# -*- coding: utf-8 -*-
"""Store project variables and their registry metadata in one JSON section.

A current project writes ``project.json`` with a single ``variables`` list.
Each record holds a top-level variable's name, value (when it has one), and
the registry fields the graph and variable panel need.  Metadata is therefore
never a parallel section that can drift away from the values.

Version 1 projects used a value dictionary plus a ``variable_meta`` list.
:func:`decode_records` is only for the current list form; the persistence
layer keeps reading the old pair through the registry normalizer.
"""

from webstudio import variables as variable_module
from webstudio.variables import registry as variable_registry

_NO_VALUE = object()


def encode(variables, registry):
    """Return the single ``variables`` section for a project.

    Values keep their project order.  Metadata-only entries (transients and
    workflow-local definitions) follow, in registry order.  List-item names
    stay beside the value that owns them instead of in a separate side map.
    """
    values = variables if isinstance(variables, dict) else {}
    entries = {
        item.name: item for item in registry or ()
        if isinstance(item, variable_registry.Variable)
    }
    records = []
    seen = set()

    def add(name, value=_NO_VALUE):
        entry = entries.get(name)
        if entry is None:
            entry = variable_registry.Variable(
                name, has_initial=value is not _NO_VALUE)
        record = {
            "name": name,
            "scope": entry.scope,
            "kind": entry.kind,
            "type": entry.type,
        }
        if value is not _NO_VALUE:
            record["value"] = value
            names = variable_module.list_names(value)
            if names:
                record["list_names"] = names
        records.append(record)
        seen.add(name)

    for name, value in values.items():
        add(name, value)
    for entry in registry or ():
        if not isinstance(entry, variable_registry.Variable):
            continue
        if entry.name in seen:
            continue
        add(entry.name)
    return records


def decode_records(raw, warn=None):
    """Return ``(variables, variable_meta)`` from a current record list.

    The returned metadata is in the shape the registry normalizer accepts, so
    validation and warnings stay in one place.  Record-local list names are
    applied to their value before it reaches the rest of the project.
    """
    values = {}
    meta = []
    seen = set()

    def note(message):
        if warn is not None:
            warn(message)

    for item in raw if isinstance(raw, list) else ():
        if not isinstance(item, dict):
            note("dropped an invalid variable record")
            continue
        name = variable_registry.clean_name(item.get("name"))
        if name is None or name in seen:
            note("dropped an invalid or duplicate variable record")
            continue
        seen.add(name)
        entry = {
            key: value for key, value in item.items()
            if key not in ("value", "list_names")
        }
        entry["name"] = name
        meta.append(entry)
        if "value" not in item:
            continue
        value = item["value"]
        names = item.get("list_names")
        if isinstance(names, dict):
            value = variable_module.as_variable_lists(value, names)
        values[name] = value
    return values, meta


def values_from_section(raw):
    """The variable values in either storage shape, without registry work."""
    if isinstance(raw, list):
        return decode_records(raw)[0]
    return raw if isinstance(raw, dict) else {}
