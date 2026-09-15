# -*- coding: utf-8 -*-
"""Saving variables as JSON or CSV file values."""

import json

from webstudio.actions.registry import action
from webstudio.actions.runtime.files import csv_text
from webstudio.actions.runtime.values import resolve_val
from webstudio.actions.spec import ActionSpec, Param, ParamType, save_to
from webstudio.variables import FileValue, encode_file_values

_VARIABLE_PARAM = Param(
    "variable", "Variable to Save", ParamType.VARIABLE,
    ref_prefix="@",
    help="Any variable holding text, a number, true/false, a list, or a "
         "dictionary. Write @name or a bare name; an existing variable with "
         "that name is read.")


def _save_file(ctx, file_format):
    """Build a file value instead of writing into the run VFS."""
    value = _variable(ctx)
    if file_format == "CSV":
        payload = csv_text(value)
        name = "data.csv"
    else:
        pretty = ctx.action.get("pretty", "true")
        if isinstance(pretty, str):
            pretty = pretty.strip().lower() not in ("false", "0", "no", "off")
        payload = json.dumps(
            encode_file_values(value), indent=4 if pretty else None,
            ensure_ascii=False, default=str)
        name = "data.json"
    target = ctx.dest("save_to", "saved_file")
    if target:
        ctx.runtime_vars[target] = FileValue.from_text(name, payload)
    ctx.notify()


def _variable(ctx):
    variable = str(ctx.action.get("variable") or "").strip()
    if not variable:
        raise ValueError("Save needs a variable to save.")
    if not variable.startswith("@"):
        variable = "@" + variable
    return resolve_val(variable, ctx.runtime_vars, ctx.pw, strict=True)


def _save_json(ctx):
    _save_file(ctx, "JSON")


def _save_csv(ctx):
    _save_file(ctx, "CSV")


JSON_SPEC = ActionSpec(
    "Save_as_JSON", "Files & Folders",
    "Serialize any variable to JSON and save the result as a file value.",
    (
        _VARIABLE_PARAM,
        Param("pretty", "Pretty Print", ParamType.BOOLEAN,
              required=False, default=True,
              help="True writes JSON with four-space indentation for "
                   "readability; False writes compact JSON."),
        save_to("Save file into variable name", default="saved_file"),
    ),
    catalog_summary="Save a variable as a JSON file value",
    notes="Creates a FileValue named data.json and saves it in Save File "
          "Variable, default saved_file. No real path is written; use "
          "Save_to_Disk to copy the value to the computer. Pretty Print true "
          "uses four-space indentation, false writes compact JSON. File "
          "values inside the variable become small blob descriptors.",
)

CSV_SPEC = ActionSpec(
    "Save_as_CSV", "Files & Folders",
    "Serialize a variable as CSV and save the result as a file value.",
    (
        _VARIABLE_PARAM,
        save_to("Save file into variable name", default="saved_file"),
    ),
    catalog_summary="Save a variable as a CSV file value",
    notes="Creates a FileValue named data.csv and saves it in Save File "
          "Variable, default saved_file. No real path is written; use "
          "Save_to_Disk to copy the value to the computer. A dictionary "
          "becomes columns with one row of values, or a multi-row table when "
          "every value is an equal-length list; a list of dictionaries "
          "becomes a table with a header; a list of lists is written as rows; "
          "and a flat list becomes one cell per row. Nested dictionaries and "
          "lists are written as JSON text in their cell.",
)

JSON_ACTION = action(JSON_SPEC, run=_save_json)
CSV_ACTION = action(CSV_SPEC, run=_save_csv)
