# -*- coding: utf-8 -*-
"""Saving variables as JSON or CSV inside the run's virtual filesystem."""

import json
import os

from webstudio.actions.constants import SAVE_VARIABLE_FORMATS
from webstudio.actions.registry import action
from webstudio.actions.runtime.files import csv_text
from webstudio.actions.runtime.values import resolve_path, resolve_val
from webstudio.actions.runtime.vfs import virtual_basename
from webstudio.actions.spec import ActionSpec, Param, ParamType, save_to

_VARIABLE_PARAM = Param(
    "variable", "Variable to Save", ParamType.VARIABLE,
    ref_prefix="@", aliases=("dictionary", "dict"),
    help="Any variable holding text, a number, true/false, a list, or a "
         "dictionary. Write @name or a bare name; an existing variable with "
         "that name is read.")

_PATH_HELP = (
    "Run-scoped virtual path to write, such as out/report. Missing parent "
    "folders are created. If the last name has no extension, the format's "
    "extension is added. Use Save_to_Disk to copy the file to your computer.")


def _path_with_extension(ctx, raw, extension):
    resolved = resolve_path(raw or "data", ctx.runtime_vars, ctx.pw)
    path = ctx.vfs.runtime_path(resolved)
    if not os.path.splitext(virtual_basename(path))[1]:
        path += extension
    return path


def _write(ctx, value, file_format):
    path = _path_with_extension(
        ctx, ctx.action.get("path"),
        ".csv" if file_format == "CSV" else ".json")
    if file_format == "CSV":
        payload = csv_text(value)
    else:
        pretty = ctx.action.get("pretty", "true")
        if isinstance(pretty, str):
            pretty = pretty.strip().lower() not in ("false", "0", "no", "off")
        payload = json.dumps(
            value, indent=4 if pretty else None,
            ensure_ascii=False, default=str)
    ctx.vfs.write_text(path, payload)
    target = ctx.dest("save_to", "")
    if target:
        ctx.runtime_vars[target] = path
    ctx.notify()


def _variable(ctx):
    variable = str(
        ctx.action.get("variable")
        or ctx.action.get("dictionary")
        or "").strip()
    if not variable:
        raise ValueError("Save needs a variable to save.")
    if not variable.startswith("@"):
        variable = "@" + variable
    return resolve_val(variable, ctx.runtime_vars, ctx.pw, strict=True)


def _save_json(ctx):
    _write(ctx, _variable(ctx), "JSON")


def _save_csv(ctx):
    _write(ctx, _variable(ctx), "CSV")


def _save_legacy(ctx):
    file_format = str(
        ctx.action.get("format") or "JSON").strip().upper()
    if file_format not in SAVE_VARIABLE_FORMATS:
        raise ValueError(
            f"Unknown save format '{file_format}'. Use JSON or CSV.")
    _write(ctx, _variable(ctx), file_format)


JSON_SPEC = ActionSpec(
    "Save_as_JSON", "Files & Folders",
    "Serialize any variable to JSON and write it to a file in the run's "
    "virtual filesystem.",
    (
        _VARIABLE_PARAM,
        Param("path", "File Path", ParamType.PATH, default="data.json",
              placeholder="out/report.json", help=_PATH_HELP),
        Param("pretty", "Pretty Print", ParamType.BOOLEAN,
              required=False, default=True,
              help="True writes JSON with four-space indentation for "
                   "readability; False writes compact JSON."),
        save_to("Save path into variable name", default="saved_file"),
    ),
    catalog_summary="Save a variable as a JSON file inside the run",
    notes="Writes a run-scoped file and creates missing parent folders; use "
          "Save_to_Disk to copy it to the computer. The path gets .json added "
          "when its last name has no extension. Pretty Print true uses "
          "four-space indentation, false writes compact JSON; non-JSON values "
          "are converted with str(). An existing run file is replaced, and "
          "the saved run path is stored in Save Path Variable, default "
          "saved_file.",
)

CSV_SPEC = ActionSpec(
    "Save_as_CSV", "Files & Folders",
    "Serialize a variable as CSV and write it to a file in the run's virtual "
    "filesystem.",
    (
        _VARIABLE_PARAM,
        Param("path", "File Path", ParamType.PATH, default="data.csv",
              placeholder="out/report.csv", help=_PATH_HELP),
        save_to("Save path into variable name", default="saved_file"),
    ),
    catalog_summary="Save a variable as a CSV file inside the run",
    notes="Writes a run-scoped file and creates missing parent folders; use "
          "Save_to_Disk to copy it to the computer. The path gets .csv added "
          "when its last name has no extension. A dictionary becomes columns "
          "with one row of values, or a multi-row table when every value is "
          "an equal-length list; a list of dictionaries becomes a table with "
          "a header; a list of lists is written as rows; and a flat list "
          "becomes one cell per row. Nested dictionaries and lists are "
          "written as JSON text in their cell. An existing file is replaced, "
          "and the saved run path is stored in Save Path Variable, default "
          "saved_file.",
)

LEGACY_SPEC = ActionSpec(
    "Save_Variable", "Variables & Data",
    "Legacy action that writes any variable to a JSON or CSV file in the run.",
    (
        _VARIABLE_PARAM,
        Param("format", "File Format", ParamType.SELECT,
              options=SAVE_VARIABLE_FORMATS, default="JSON",
              help="Choose JSON for a JSON file with four-space indentation "
                   "or CSV for CSV rows. The extension .json or .csv is added "
                   "when File Path has none."),
        Param("path", "File Path", ParamType.PATH, default="data",
              placeholder="out/report",
              help="Run-scoped virtual path such as out/report. The format's "
                   "extension is added when the last name has none. Use "
                   "Save_to_Disk to copy the file to your computer."),
    ),
    catalog_summary="Write a variable to a JSON or CSV file",
    notes="This is a legacy action kept for existing projects; prefer "
          "Save_as_JSON or Save_as_CSV in new workflows. File Format picks "
          "JSON with four-space indentation or CSV rows. The path gets .json "
          "or .csv added when it has no extension. It writes inside the run "
          "only, replaces an existing run file, and does not save the path to "
          "a variable.",
)

JSON_ACTION = action(JSON_SPEC, run=_save_json)
CSV_ACTION = action(CSV_SPEC, run=_save_csv)
LEGACY_ACTION = action(LEGACY_SPEC, run=_save_legacy, legacy=True)
