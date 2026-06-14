# -*- coding: utf-8 -*-
"""Parsing, text/list/dictionary operations and dates, without the disk."""

import base64
import csv
import datetime as dt
import io
import json
import urllib.parse

from webstudio.actions.registry import action
from webstudio.actions.runtime.values import (
    auto_cast, resolve_typed, resolve_val,
)
from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, save_to,
)
from webstudio.variables import FileValue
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
    "Parse_JSON", "Variables & Data",
    "Parse JSON text, a @variable, or a file value into a value. The optional "
    "path selects one nested value using dot or bracket notation.",
    (
        Param("source", "JSON Source", ParamType.MULTILINE,
              placeholder="@response  |  {\"name\": \"Ada\"}  |  @data_file",
              help="JSON text or a @variable holding text, a parsed value, "
                   "or a file value. A file value is read as UTF-8 text "
                   "before parsing."),
        Param("path", "Value Path (Optional)", ParamType.TEXT,
              required=False, default="", placeholder="users[0].name",
              help="Optional dot or bracket path to one value inside the "
                   "parsed JSON, such as users[0].name or users.0.name. Leave "
                   "empty to keep the whole value. A missing key or index "
                   "raises an error. Subscripts are literal, not @variables."),
        save_to("Save parsed value into variable name", default="json_data"),
    ),
    catalog_summary="Parse JSON text or a file into a variable",
    notes="Saves the parsed value to the output variable, default json_data. "
          "Source may be JSON text, a @variable already holding a value, or a "
          "file value produced by Load_from_Disk. An empty path keeps the "
          "whole value, while a missing path raises an error. Dot and bracket "
          "parts such as users[0].name are supported.",
)

PARSE_CSV_SPEC = ActionSpec(
    "Parse_CSV", "Variables & Data",
    "Parse CSV text or a file value into a list of rows, optionally using the "
    "first row as column names.",
    (
        Param("source", "CSV Source", ParamType.MULTILINE,
              placeholder="@csv_text  |  @report_file",
              help="CSV text or a @variable holding text or a file value. "
                   "File input is read with the chosen encoding."),
        Param("delimiter", "Delimiter", ParamType.TEXT,
              required=False, default=",", placeholder=",",
              help="One character separating fields, such as , or ;. The "
                   "escapes \\t, \\n, and \\r are accepted. An empty value "
                   "falls back to a comma."),
        Param("has_header", "First Row is a Header", ParamType.BOOLEAN,
              required=False, default=True,
              help="True treats the first row as column names and returns "
                   "one dictionary per remaining row. False returns every "
                   "row as a list of text cells."),
        Param("encoding", "File Encoding", ParamType.TEXT,
              required=False, default="utf-8", placeholder="utf-8",
              help="Text encoding used when Source is a file, such as utf-8 "
                   "or latin-1. Ignored when Source is CSV text or a "
                   "@variable."),
        save_to("Save rows into variable name", default="csv_rows"),
    ),
    catalog_summary="Parse CSV text or a file into rows",
    notes="Saves rows to the output variable, default csv_rows. With First "
          "Row is a Header true, each following row becomes a dictionary "
          "keyed by the header; otherwise every row is a list of text cells. "
          "All CSV cells stay text. A missing file, invalid encoding, or "
          "multi-character delimiter raises an error.",
)

STRING_SPEC = ActionSpec(
    "String_Operation", "Variables & Data",
    "Apply one text transformation to a string or list and save the result.",
    (
        Param("operation", "Operation", ParamType.SELECT,
              options=STRING_OPERATIONS, default="Trim",
              help="Choose the transformation. Trim strips surrounding "
                   "whitespace; Lowercase and Uppercase change case; Replace "
                   "replaces every Find with Replace With; Split divides on "
                   "Separator or Find; Join combines list items with "
                   "Separator; Substring takes Start and Length; Pad Left and "
                   "Pad Right fill to Pad Width; URL Encode and URL Decode "
                   "use percent encoding; Base64 Encode and Base64 Decode "
                   "convert UTF-8 text."),
        Param("text", "Text or List", ParamType.MULTILINE,
              placeholder="  hello world  |  @message  |  @items",
              help="Text, a @variable, or a list variable for Join. Other "
                   "operations convert the value to text with str()."),
        Param("search", "Find Text", ParamType.TEXT,
              required=False, default="", placeholder="-",
              help="Text or @variable to find. Used by Replace as the text "
                   "to replace, and by Split as the delimiter when Separator "
                   "is empty.",
              visible_when=(("operation", ("Replace", "Split")),)),
        Param("replace", "Replace With", ParamType.TEXT,
              required=False, default="", placeholder="/",
              help="Replacement text for Replace. Leave empty to delete the "
                   "found text.",
              visible_when=(("operation", ("Replace",)),)),
        Param("separator", "Separator", ParamType.TEXT,
              required=False, default="", placeholder=",",
              help="Text joining items for Join, or the delimiter for Split. "
                   "For Split, an empty Separator falls back to Find and "
                   "then to whitespace.",
              visible_when=(("operation", ("Join", "Split")),)),
        Param("start", "Substring Start", ParamType.INTEGER,
              required=False, default=0, placeholder="0",
              help="Zero-based character index for Substring; negative "
                   "indexes count from the end. Used only by Substring.",
              visible_when=(("operation", ("Substring",)),)),
        Param("length", "Substring Length", ParamType.INTEGER,
              required=False, default=0, placeholder="5",
              help="Number of characters for Substring. 0 or a negative "
                   "value takes the rest of the text. Used only by "
                   "Substring.",
              visible_when=(("operation", ("Substring",)),)),
        Param("width", "Pad Width", ParamType.INTEGER,
              required=False, default=0, placeholder="10",
              help="Target total length for Pad Left or Pad Right. Used "
                   "only by those operations.",
              visible_when=(("operation", ("Pad Left", "Pad Right")),)),
        Param("padding", "Pad Character", ParamType.TEXT,
              required=False, default=" ", placeholder="0",
              help="One character used to fill Pad Left or Pad Right; only "
                   "the first character is used, and an empty value means a "
                   "space.",
              visible_when=(("operation", ("Pad Left", "Pad Right")),)),
        save_to("Save result into variable name", default="string_result"),
    ),
    catalog_summary="Transform text and save the result",
    notes="Saves the result to the output variable, default string_result. "
          "Text is resolved from a literal or @variable; Join expects a list "
          "variable and joins its items, while other operations convert the "
          "value to text. Fields are used only by their operation: Find for "
          "Replace and Split, Replace With for Replace, Separator for Join "
          "and Split, Start and Length for Substring, and Pad Width with Pad "
          "Character for padding. Base64 Decode requires valid base64 that "
          "decodes as UTF-8.",
)

LIST_SPEC = ActionSpec(
    "List_Operation", "Variables & Data",
    "Apply one list operation and save either a new list, one item, or a "
    "number.",
    (
        Param("list", "List", ParamType.VARIABLE, ref_prefix="@",
              help="A variable holding a list, written as @name. The original "
                   "list is not modified."),
        Param("operation", "Operation", ParamType.SELECT,
              options=LIST_OPERATIONS, default="Length",
              help="Choose the operation. Length returns the item count; "
                   "Append adds Value at the end; Insert puts Value at Index; "
                   "Remove At returns and removes the item at Index; Remove "
                   "Value removes the first matching Value; Sort orders items "
                   "with Sort Descending; Reverse flips the order; Slice "
                   "keeps items from Slice Start up to Slice End; Unique keeps "
                   "first occurrences; Contains returns true when Value is "
                   "present; Index Of returns its zero-based position or -1; "
                   "Sum adds numeric items."),
        Param("value", "Item Value", ParamType.TEXT, required=False,
              default="", placeholder="new item",
              help="Item used by Append, Insert, Remove Value, Contains, and "
                   "Index Of. Numbers, true, and false are typed "
                   "automatically; text stays text. A @variable is read.",
              visible_when=(("operation", (
                  "Append", "Insert", "Remove Value", "Contains",
                  "Index Of")),)),
        Param("index", "Insert or Remove Index", ParamType.INTEGER,
              required=False, default=0, placeholder="0",
              help="Zero-based position used by Insert and Remove At. "
                   "Negative values count from the end. Used only by those "
                   "operations.",
              visible_when=(("operation", ("Insert", "Remove At")),)),
        Param("start", "Slice Start", ParamType.INTEGER,
              required=False, default=0, placeholder="0",
              help="Zero-based first item kept by Slice; negative values "
                   "count from the end. Used only by Slice.",
              visible_when=(("operation", ("Slice",)),)),
        Param("end", "Slice End (Exclusive)", ParamType.INTEGER,
              required=False, default=0, placeholder="3",
              help="Zero-based end for Slice, not included. 0 means through "
                   "the last item; negative values count from the end. Used "
                   "only by Slice.",
              visible_when=(("operation", ("Slice",)),)),
        Param("descending", "Sort Descending", ParamType.BOOLEAN,
              required=False, default=False,
              help="True sorts from highest to lowest for Sort. Used only "
                   "by Sort.",
              visible_when=(("operation", ("Sort",)),)),
        save_to("Save result into variable name", default="list_result"),
    ),
    catalog_summary="Read or transform a list and save the result",
    notes="Saves to the output variable, default list_result. List must be a "
          "list variable; the original list is not changed. Append and "
          "Insert return a new list, Remove At returns the removed item, "
          "Contains and Index Of return a boolean or integer, and Length and "
          "Sum return a number. Value is converted to true/false, a whole "
          "number, a decimal number, or left as text before it is used. "
          "Remove At and Remove Value raise when the item is absent, and Sum "
          "raises when an item is not numeric.",
)

DICT_SPEC = ActionSpec(
    "Dictionary_Operation", "Variables & Data",
    "Read or combine a dictionary and save one value, a list, or a number.",
    (
        Param("dictionary", "Dictionary", ParamType.VARIABLE,
              ref_prefix="@",
              help="A variable holding a dictionary, written as @name."),
        Param("operation", "Operation", ParamType.SELECT,
              options=DICT_OPERATIONS, default="Get",
              help="Choose the operation. Get returns the value named by Key "
                   "and fails if it is absent; Keys and Values return lists "
                   "in insertion order; Merge combines Other Dictionary "
                   "into Dictionary with the other value winning on duplicate "
                   "keys; Has Key returns true when Key exists; Length "
                   "returns the key count."),
        Param("key", "Dictionary Key", ParamType.TEXT, required=False,
              default="", placeholder="name",
              help="Key used by Get and Has Key. A @variable is read. "
                   "Used only by those operations.",
              visible_when=(("operation", ("Get", "Has Key")),)),
        Param("other", "Other Dictionary", ParamType.VARIABLE,
              required=False, default="", ref_prefix="@",
              help="A dictionary variable merged over Dictionary when "
                   "Operation is Merge; its values win on duplicate keys. "
                   "Required only for Merge.",
              visible_when=(("operation", ("Merge",)),)),
        save_to("Save result into variable name",
                default="dictionary_result"),
    ),
    catalog_summary="Read or combine dictionaries and save the result",
    notes="Saves to the output variable, default dictionary_result. "
          "Dictionary must be a dictionary variable. Get raises an error "
          "when Key is missing, while Has Key returns false. Merge combines "
          "Other Dictionary over Dictionary, so its keys win. Keys and Values "
          "keep insertion order.",
)

DATE_SPEC = ActionSpec(
    "Date_Time", "Variables & Data",
    "Create, format, parse, shift, or compare dates and times and save the "
    "result as text or a number of seconds.",
    (
        Param("operation", "Operation", ParamType.SELECT,
              options=DATE_OPERATIONS, default="Now",
              help="Choose what to do. Now ignores Value and returns the "
                   "current local time; Format parses Value and writes it "
                   "with Output Format; Parse returns ISO 8601 text; Add or "
                   "Subtract moves Value by Amount and Unit; Difference "
                   "returns the number of seconds from Value to now."),
        Param("value", "Date or Time", ParamType.TEXT,
              required=False, default="",
              placeholder="2026-11-04T09:30:00",
              help="Date or time text or a @variable. Reading tries Input "
                   "Format first, then ISO 8601 and common date formats. "
                   "Not used by Now.",
              visible_when=(("operation", (
                  "Format", "Parse", "Add", "Subtract", "Difference")),)),
        Param("input_format", "Input Format", ParamType.TEXT,
              required=False, default="",
              placeholder="%Y-%m-%d %H:%M",
              help="Python strptime format used to read Value, such as "
                   "%Y-%m-%d %H:%M. Leave empty to try ISO 8601 and common "
                   "date formats. Not used by Now.",
              visible_when=(("operation", (
                  "Format", "Parse", "Add", "Subtract", "Difference")),)),
        Param("output_format", "Output Format", ParamType.TEXT,
              required=False, default="%Y-%m-%dT%H:%M:%S",
              placeholder="%d/%m/%Y",
              help="Python strftime format for Now, Format, Add, and "
                   "Subtract, such as %Y-%m-%dT%H:%M:%S. Empty falls back "
                   "to %Y-%m-%dT%H:%M:%S.",
              visible_when=(("operation", (
                  "Now", "Format", "Add", "Subtract")),)),
        Param("amount", "Amount", ParamType.NUMBER,
              required=False, default=0, placeholder="1",
              help="Number of Unit values added or subtracted. Decimals are "
                   "allowed; negative values reverse the direction. Used "
                   "only by Add and Subtract.",
              visible_when=(("operation", ("Add", "Subtract")),)),
        Param("unit", "Unit", ParamType.SELECT,
              options=DATE_UNITS, default="days",
              help="Unit for Amount: seconds, minutes, hours, days, or weeks. "
                   "Used only by Add and Subtract.",
              visible_when=(("operation", ("Add", "Subtract")),)),
        save_to("Save result into variable name", default="date_result"),
    ),
    catalog_summary="Create, format, parse, or calculate dates",
    notes="Saves to the output variable, default date_result. Value may be "
          "text or a @variable and defaults to empty, which means now. Now "
          "returns text in Output Format, Format rewrites a date, Parse "
          "returns ISO 8601 text, Add and Subtract apply Amount in Unit, and "
          "Difference returns seconds from Value to now. A non-empty Input "
          "Format must match Value exactly; without it several common ISO and "
          "slash formats are tried. An unparseable date or invalid format "
          "raises an error.",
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
    if isinstance(value, FileValue):
        return value.read_bytes().decode(encoding)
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
        raise TypeError("Parse CSV needs text or a file value.")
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
        if index < -len(values) or index >= len(values):
            raise IndexError(
                f"List index {index} is out of range for "
                f"{len(values)} item(s).")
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
