# -*- coding: utf-8 -*-
"""Subflow references for the palette."""

from webstudio.command_engine.language import SEPARATOR, escape_piece


def _subflows(palette):
    return getattr(palette, "subflows", None) or []


def subflow_choice_entries(palette, typing="", insert_separator=False):
    """The library subflows, keyed by their project name."""
    needle = str(typing or "").strip().lower()
    entries = []
    for subflow in _subflows(palette):
        name = str(subflow.get("name") or "").strip()
        if not name:
            continue
        if needle and needle not in name.lower():
            continue
        variables = subflow.get("variables") or {}
        detail = name
        if variables:
            detail += f"  ({len(variables)} input(s))"
        path = str(subflow.get("path") or "").strip()
        if path:
            detail += f"  · {path}"
        insert = escape_piece(name) + (SEPARATOR if insert_separator else "")
        entries.append((name, detail, insert))
    return entries
