# -*- coding: utf-8 -*-
"""Parsing, text/list/dictionary operations and dates, without the disk."""

import base64
import csv
import datetime as dt
import io
import json
import os
import urllib.parse

from webstudio.actions.registry import action
from webstudio.actions.runtime.values import (
    auto_cast, resolve_typed, resolve_val,
)
from webstudio.actions.runtime.vfs import is_virtual, virtual_path
from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, save_to,
)
from webstudio.variables.references import path_parts

STRING_OPERATIONS = (
    "Trim", "Lowercase", "Uppercase", "Replace", "Split", "Join",
    "Substring", "Pad Left", "Pad Right", "URL Encode", "URL Decode",
    "Base64 Encode", "Base64 Decode",
)
LIST_OPERATIONS = (
    "Length", "Append", "Insert", "Remove At", "Remove Value", "Sort",
    "Reverse", "Slice", "Unique", "Contains", "Index Of", "Sum",
)
DICT_OPERATIONS = (
    "Get", "Keys", "Values", "Merge", "Has Key", "Length",
)
DATE_OPERATIONS = ("Now", "Format", "Parse", "Add", "Subtract", "Difference")
DATE_UNITS = ("seconds", "minutes", "hours", "days", "weeks")

PARSE_JSON_SPEC = ActionSpec(
    "Parse_JSON", "Variables & Data Handling",
    "Parse JSON text or a JSON file into a variable",
    (
        Param("source", "JSON Source", ParamType.MULTILINE,
              placeholder="@response  |  {\"name\": \"Ada\"}  |  data.json",
              help="JSON text, a @variable, or a run/imported file path."),
        Param("path", "Take Path (optional)", ParamType.TEXT,
              required=False, default="", placeholder="users[0].name"),
        save_to("Save parsed value into variable name", default="json_data"),
    ),
)

PARSE_CSV_SPEC = ActionSpec(
    "Parse_CSV", "Variables & Data Handling",
    "Parse CSV text or a CSV file into rows",
    (
        Param("source", "CSV Source", ParamType.MULTILINE,
              placeholder="@csv_text  |  report.csv",
              help="CSV text, a @variable, or a run/imported file path."),
        Param("delimiter", "Delimiter", ParamType.TEXT,
              required=False, default=","),
        Param("has_header", "First Row is a Header", ParamType.BOOLEAN,
              required=False, default=True),
        Param("encoding", "File Encoding", ParamType.TEXT,
              required=False, default="utf-8"),
        save_to("Save rows into variable name", default="csv_rows"),
    ),
)

STRING_SPEC = ActionSpec(
    "String_Operation", "Variables & Data Handling",
    "Transform text and save the result",
    (
        Param("operation", "Operation", ParamType.SELECT,
              options=STRING_OPERATIONS, default="Trim"),
        Param("text", "Text", ParamType.MULTILINE,
              help="Text or @variable. For Join, use a list variable."),
        Param("search", "Find", ParamType.TEXT,
              required=False, default="", help="Replace/Split."),
        Param("replace", "Replace With", ParamType.TEXT,
              required=False, default=""),
        Param("separator", "Separator", ParamType.TEXT,
              required=False, default=""),
        Param("start", "Start", ParamType.INTEGER,
              required=False, default=0),
        Param("length", "Length", ParamType.INTEGER,
              required=False, default=0),
        Param("width", "Pad Width", ParamType.INTEGER,
              required=False, default=0),
        Param("padding", "Pad Character", ParamType.TEXT,
              required=False, default=" "),
        save_to("Save result into variable name", default="string_result"),
    ),
)

LIST_SPEC = ActionSpec(
    "List_Operation", "Variables & Data Handling",
    "Read or transform a list and save the result",
    (
        Param("list", "List", ParamType.VARIABLE, ref_prefix="@",
              aliases=("items",)),
        Param("operation", "Operation", ParamType.SELECT,
              options=LIST_OPERATIONS, default="Length"),
        Param("value", "Value", ParamType.TEXT, required=False, default=""),
        Param("index", "Index", ParamType.INTEGER,
              required=False, default=0),
        Param("start", "Slice Start", ParamType.INTEGER,
              required=False, default=0),
        Param("end", "Slice End", ParamType.INTEGER,
              required=False, default=0),
        Param("descending", "Sort Descending", ParamType.BOOLEAN,
              required=False, default=False),
        save_to("Save result into variable name", default="list_result"),
    ),
)

DICT_SPEC = ActionSpec(
    "Dictionary_Operation", "Variables & Data Handling",
    "Read or combine dictionaries and save the result",
    (
        Param("dictionary", "Dictionary", ParamType.VARIABLE,
              ref_prefix="@", aliases=("dict",)),
        Param("operation", "Operation", ParamType.SELECT,
              options=DICT_OPERATIONS, default="Get"),
        Param("key", "Key", ParamType.TEXT, required=False, default=""),
        Param("other", "Other Dictionary", ParamType.VARIABLE,
              required=False, default="", ref_prefix="@",
              help="Only used by Merge."),
        save_to("Save result into variable name",
                default="dictionary_result"),
    ),
)

DATE_SPEC = ActionSpec(
    "Date_Time", "Variables & Data Handling",
    "Create, format, parse or calculate dates and times",
    (
        Param("operation", "Operation", ParamType.SELECT,
              options=DATE_OPERATIONS, default="Now"),
        Param("value", "Date or Time", ParamType.TEXT,
              required=False, default="",
              placeholder="2026-11-04T09:30:00",
              help="Leave empty to use now."),
        Param("input_format", "Input Format", ParamType.TEXT,
              required=False, default="",
              placeholder="%Y-%m-%d %H:%M"),
        Param("output_format", "Output Format", ParamType.TEXT,
              required=False, default="%Y-%m-%dT%H:%M:%S"),
        Param("amount", "Amount", ParamType.NUMBER,
              required=False, default=0),
        Param("unit", "Unit", ParamType.SELECT,
              options=DATE_UNITS, default="days"),
        save_to("Save result into variable name", default="date_result"),
    ),
)


def _text(ctx, key, default=""):
    value = resolve_val(
        ctx.action.get(key, default), ctx.runtime_vars, ctx.pw)
    return "" if value is None else str(value)


def _typed(ctx, key, default=""):
    value = resolve_typed(
        ctx.action.get(key, default), ctx.runtime_vars, ctx.pw)
    return auto_cast(value) if isinstance(value, str) else value


def _source(ctx, key, encoding="utf-8"):
    value = resolve_val(
        ctx.action.get(key, ""), ctx.runtime_vars, ctx.pw)
    if isinstance(value, str):
        stripped = value.strip()
        if is_virtual(stripped):
            return ctx.vfs.read_text(stripped, encoding=encoding)
        candidate = virtual_path(stripped)
        if ctx.vfs.exists(candidate):
            return ctx.vfs.read_text(candidate, encoding=encoding)
        expanded = os.path.expanduser(stripped)
        if os.path.isabs(expanded) and os.path.isfile(expanded):
            candidate = ctx.vfs.runtime_read_path(stripped)
            return ctx.vfs.read_text(candidate, encoding=encoding)
    return value


def _parse_json(ctx):
    value = _source(ctx, "source")
    if isinstance(value, (dict, list)):
        parsed = value
    else:
        try:
            parsed = json.loads(str(value))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Parse JSON could not parse the text: {exc}") \
                from exc
    path = _text(ctx, "path").strip()
    if path:
        for part in path_parts(path):
            try:
                if isinstance(parsed, list):
                    parsed = parsed[int(part)]
                else:
                    parsed = parsed[part]
            except (KeyError, IndexError, TypeError, ValueError) as exc:
                raise KeyError(
                    f"Parse JSON path '{path}' does not exist.") from exc
    ctx.runtime_vars[ctx.dest("save_to", "json_data")] = ctx.detach(parsed)
    ctx.notify()


def _parse_csv(ctx):
    value = _source(ctx, "source", _text(ctx, "encoding", "utf-8"))
    if not isinstance(value, str):
        raise TypeError("Parse CSV needs text or a file path.")
    delimiter = _text(ctx, "delimiter", ",")
    delimiter = (delimiter.replace("\\t", "\t")
                 .replace("\\n", "\n").replace("\\r", "\r")) or ","
    rows = list(csv.reader(io.StringIO(value), delimiter=delimiter))
    has_header = str(ctx.action.get("has_header", "true")).strip().lower() \
        in ("true", "1", "yes", "on")
    if has_header and rows:
        header = rows[0]
        result = [
            {key: (row[index] if index < len(row) else "")
             for index, key in enumerate(header)}
            for row in rows[1:]
        ]
    else:
        result = rows
    ctx.runtime_vars[ctx.dest("save_to", "csv_rows")] = result
    ctx.notify()


def _string(ctx):
    operation = str(ctx.action.get("operation") or "Trim")
    raw = resolve_val(ctx.action.get("text", ""), ctx.runtime_vars, ctx.pw)
    text = "" if raw is None else str(raw)
    search = _text(ctx, "search")
    replacement = _text(ctx, "replace")
    separator = _text(ctx, "separator")
    start = int(_typed(ctx, "start", 0) or 0)
    length = int(_typed(ctx, "length", 0) or 0)
    width = int(_typed(ctx, "width", 0) or 0)
    padding = _text(ctx, "padding", " ")
    if operation == "Trim":
        result = text.strip()
    elif operation == "Lowercase":
        result = text.lower()
    elif operation == "Uppercase":
        result = text.upper()
    elif operation == "Replace":
        result = text.replace(search, replacement)
    elif operation == "Split":
        splitter = separator or search
        result = text.split(splitter) if splitter else text.split()
    elif operation == "Join":
        values = raw if isinstance(raw, (list, tuple)) else [text]
        result = separator.join(str(item) for item in values)
    elif operation == "Substring":
        result = text[start:] if length <= 0 else text[start:start + length]
    elif operation == "Pad Left":
        result = text.rjust(width, (padding or " ")[:1])
    elif operation == "Pad Right":
        result = text.ljust(width, (padding or " ")[:1])
    elif operation == "URL Encode":
        result = urllib.parse.quote(text, safe="")
    elif operation == "URL Decode":
        result = urllib.parse.unquote(text)
    elif operation == "Base64 Encode":
        result = base64.b64encode(text.encode("utf-8")).decode("ascii")
    elif operation == "Base64 Decode":
        try:
            result = base64.b64decode(text).decode("utf-8")
        except (ValueError, UnicodeDecodeError) as exc:
            raise ValueError("Text is not valid base64 UTF-8.") from exc
    else:
        raise ValueError(f"Unknown string operation '{operation}'.")
    ctx.runtime_vars[ctx.dest("save_to", "string_result")] = result
    ctx.notify()


def _list(ctx):
    raw = resolve_val(
        ctx.action.get("list", ""), ctx.runtime_vars, ctx.pw, strict=True)
    if not isinstance(raw, list):
        raise TypeError(
            f"List Operation needs a list, got {type(raw).__name__}.")
    values = list(raw)
    operation = str(ctx.action.get("operation") or "Length")
    value = _typed(ctx, "value", "")
    index = int(_typed(ctx, "index", 0) or 0)
    start = int(_typed(ctx, "start", 0) or 0)
    end = int(_typed(ctx, "end", 0) or 0)
    descending = str(ctx.action.get("descending", "false")).strip().lower() \
        in ("true", "1", "yes", "on")
    if operation == "Length":
        result = len(values)
    elif operation == "Append":
        values.append(value)
        result = values
    elif operation == "Insert":
        values.insert(index, value)
        result = values
    elif operation == "Remove At":
        result = values.pop(index)
    elif operation == "Remove Value":
        values.remove(value)
        result = values
    elif operation == "Sort":
        try:
            result = sorted(values, reverse=descending)
        except TypeError:
            result = sorted(values, key=str, reverse=descending)
    elif operation == "Reverse":
        result = list(reversed(values))
    elif operation == "Slice":
        result = values[start:end or None]
    elif operation == "Unique":
        result = []
        for item in values:
            if item not in result:
                result.append(item)
    elif operation == "Contains":
        result = value in values
    elif operation == "Index Of":
        try:
            result = values.index(value)
        except ValueError:
            result = -1
    elif operation == "Sum":
        result = sum(values)
    else:
        raise ValueError(f"Unknown list operation '{operation}'.")
    ctx.runtime_vars[ctx.dest("save_to", "list_result")] = ctx.detach(result)
    ctx.notify()


def _dictionary(ctx):
    raw = resolve_val(
        ctx.action.get("dictionary", ""), ctx.runtime_vars, ctx.pw,
        strict=True)
    if not isinstance(raw, dict):
        raise TypeError(
            f"Dictionary Operation needs a dictionary, "
            f"got {type(raw).__name__}.")
    operation = str(ctx.action.get("operation") or "Get")
    key = _text(ctx, "key")
    if operation == "Get":
        if key not in raw:
            raise KeyError(f"There is no key called '{key}'.")
        result = raw[key]
    elif operation == "Keys":
        result = list(raw.keys())
    elif operation == "Values":
        result = list(raw.values())
    elif operation == "Merge":
        other = resolve_val(
            ctx.action.get("other", ""), ctx.runtime_vars, ctx.pw,
            strict=True)
        if not isinstance(other, dict):
            raise TypeError("Merge needs a second dictionary.")
        result = {**raw, **other}
    elif operation == "Has Key":
        result = key in raw
    elif operation == "Length":
        result = len(raw)
    else:
        raise ValueError(f"Unknown dictionary operation '{operation}'.")
    ctx.runtime_vars[ctx.dest("save_to", "dictionary_result")] = \
        ctx.detach(result)
    ctx.notify()


def _parse_date(text, input_format=""):
    text = str(text or "").strip()
    if not text:
        return dt.datetime.now()
    if input_format:
        return dt.datetime.strptime(text, input_format)
    try:
        return dt.datetime.fromisoformat(text)
    except ValueError:
        pass
    for pattern in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M",
                    "%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y"):
        try:
            return dt.datetime.strptime(text, pattern)
        except ValueError:
            continue
    raise ValueError(f"Could not read the date '{text}'.")


def _date(ctx):
    operation = str(ctx.action.get("operation") or "Now")
    value = _text(ctx, "value")
    input_format = _text(ctx, "input_format")
    output_format = _text(ctx, "output_format") or "%Y-%m-%dT%H:%M:%S"
    amount = float(_typed(ctx, "amount", 0) or 0)
    unit = str(ctx.action.get("unit") or "days")
    if operation == "Now":
        result = dt.datetime.now().strftime(output_format)
    elif operation == "Format":
        result = _parse_date(value, input_format).strftime(output_format)
    elif operation == "Parse":
        result = _parse_date(value, input_format).isoformat()
    elif operation in ("Add", "Subtract"):
        delta = dt.timedelta(**{unit: amount})
        moment = _parse_date(value, input_format)
        result = (moment + delta if operation == "Add" else moment - delta) \
            .strftime(output_format)
    elif operation == "Difference":
        first = _parse_date(value, input_format)
        second = dt.datetime.now()
        result = (second - first).total_seconds()
    else:
        raise ValueError(f"Unknown date operation '{operation}'.")
    ctx.runtime_vars[ctx.dest("save_to", "date_result")] = result
    ctx.notify()


PARSE_JSON_ACTION = action(PARSE_JSON_SPEC, run=_parse_json)
PARSE_CSV_ACTION = action(PARSE_CSV_SPEC, run=_parse_csv)
STRING_ACTION = action(STRING_SPEC, run=_string)
LIST_ACTION = action(LIST_SPEC, run=_list)
DICT_ACTION = action(DICT_SPEC, run=_dictionary)
DATE_ACTION = action(DATE_SPEC, run=_date)
