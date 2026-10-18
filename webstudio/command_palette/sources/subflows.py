# -*- coding: utf-8 -*-
"""Subflow names for the palette's subflow commands."""

from webstudio.command_engine.language import SEPARATOR, escape_piece


def subflow_choice_entries(palette, typing="", insert_separator=False,
                           local_only=False):
    """The subflows a command can name, narrowed by what is typed.

    ``local_only`` leaves out library subflows, for the commands that change
    a subflow rather than open it.
    """
    needle = str(typing or "").strip().lower()
    entries = []
    for record in getattr(palette, "subflows", None) or []:
        local = bool(record.get("local"))
        if record.get("subflow_protected") and not local:
            continue
        if local_only and not local:
            continue
        name = str(record.get("name") or "").strip()
        if not name:
            continue
        if needle and needle not in name.lower():
            continue
        detail = str(record.get("subflow_description") or "").strip()
        if not detail:
            detail = "In this project" if local else "In the library"
        insert = escape_piece(name)
        if insert_separator:
            insert += SEPARATOR
        entries.append((name, detail, insert))
    return entries
