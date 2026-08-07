# -*- coding: utf-8 -*-
"""Subflow names for the palette's switch commands."""

from webstudio.command_engine.language import SEPARATOR, escape_piece


def subflow_choice_entries(palette, typing="", insert_separator=False):
    """Unprotected library subflows, narrowed by what is typed."""
    needle = str(typing or "").strip().lower()
    entries = []
    for record in getattr(palette, "subflows", None) or []:
        if record.get("subflow_protected"):
            continue
        name = str(record.get("name") or "").strip()
        if not name:
            continue
        if needle and needle not in name.lower():
            continue
        detail = str(record.get("subflow_description") or "").strip()
        if not detail:
            detail = "Unprotected subflow"
        insert = escape_piece(name)
        if insert_separator:
            insert += SEPARATOR
        entries.append((name, detail, insert))
    return entries
