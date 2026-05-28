# -*- coding: utf-8 -*-
"""The Save_Variable action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType,
)
from webstudio.actions.constants import (
    SAVE_VARIABLE_FORMATS,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Save_Variable", "Variables & Data Handling",
        "Export any variable to a JSON or CSV file on disk",
        (
            Param("variable", "Variable to Save", ParamType.VARIABLE,
                  ref_prefix="@", aliases=("dictionary", "dict"),
                  help="Any variable: text, number, true/false, list, or "
                       "dictionary."),
            Param("format", "File Format", ParamType.SELECT,
                  options=SAVE_VARIABLE_FORMATS, default="JSON",
                  help="JSON keeps the value's shape. CSV writes dictionaries "
                       "with their keys as columns, lists of dictionaries as "
                       "rows with a header, and lists of rows as-is."),
            Param("path", "Destination File Path", ParamType.PATH,
                  default="data", placeholder="data.json or data.csv",
                  help="The file is written here. When the path has no "
                       "extension, .json or .csv is added from the format."),
        ),
    )

import json

from webstudio.actions.runtime.files import csv_text, save_variable_path
from webstudio.actions.runtime.values import resolve_val
from webstudio.utils.files import atomic_write_text

def run(ctx):
    action = ctx.action
    variable = str(
        action.get("variable") or action.get("dictionary") or "").strip()
    if not variable:
        raise ValueError("Save Variable needs a variable to save.")
    if not variable.startswith("@"):
        variable = "@" + variable
    value = resolve_val(variable, ctx.runtime_vars, ctx.pw, strict=True)
    file_format = str(action.get("format") or "JSON").strip().upper()
    if file_format not in ("JSON", "CSV"):
        raise ValueError(
            f"Unknown save format '{file_format}'. Use JSON or CSV.")
    file_path = save_variable_path(
        action.get("path"), file_format, ctx.runtime_vars, ctx.pw)
    if file_format == "CSV":
        payload = csv_text(value)
    else:
        payload = json.dumps(value, indent=4, ensure_ascii=False, default=str)
    atomic_write_text(file_path, payload)
    ctx.log(f"[VERBOSE] Saved {file_format} to {file_path}")

ACTION = action(SPEC, run=run)
