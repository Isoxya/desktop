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
    help="Any variable: text, number, true/false, list, or dictionary.")

_PATH_HELP = (
    "The file is written inside the run. Use Save_to_Disk to copy it to "
    "your computer. A missing extension is added from the format.")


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
    "Save_as_JSON", "Variables & Data Handling",
    "Save a variable as a JSON file inside the run",
    (
        _VARIABLE_PARAM,
        Param("path", "File Path", ParamType.PATH, default="data.json",
              help=_PATH_HELP),
        Param("pretty", "Pretty Print", ParamType.BOOLEAN,
              required=False, default=True),
        save_to("Save path into variable name", default="saved_file"),
    ),
)

CSV_SPEC = ActionSpec(
    "Save_as_CSV", "Variables & Data Handling",
    "Save a variable as a CSV file inside the run",
    (
        _VARIABLE_PARAM,
        Param("path", "File Path", ParamType.PATH, default="data.csv",
              help=_PATH_HELP),
        save_to("Save path into variable name", default="saved_file"),
    ),
)

LEGACY_SPEC = ActionSpec(
    "Save_Variable", "Variables & Data Handling",
    "Export any variable to a JSON or CSV file in the run",
    (
        _VARIABLE_PARAM,
        Param("format", "File Format", ParamType.SELECT,
              options=SAVE_VARIABLE_FORMATS, default="JSON"),
        Param("path", "File Path", ParamType.PATH, default="data"),
    ),
)

JSON_ACTION = action(JSON_SPEC, run=_save_json)
CSV_ACTION = action(CSV_SPEC, run=_save_csv)
LEGACY_ACTION = action(LEGACY_SPEC, run=_save_legacy, legacy=True)
