# -*- coding: utf-8 -*-
"""File actions that create ordinary, lazy file values.

These actions never touch a run filesystem or a user-visible path.  They build
or update a :class:`~webstudio.variables.FileValue`, which is stored in a
variable like any other value.  Use ``Save_to_Disk`` when the bytes need to
reach the real filesystem.
"""

import base64
import mimetypes
import os

from webstudio.actions.registry import action
from webstudio.actions.runtime.values import resolve_path, resolve_val
from webstudio.actions.spec import ActionSpec, Param, ParamType, save_to
from webstudio.variables import FileValue, BlobMissingError


def _text(ctx, key, default=""):
    value = resolve_val(
        ctx.action.get(key, default), ctx.runtime_vars, ctx.pw)
    return "" if value is None else str(value)


def _filename(ctx, default):
    raw = resolve_path(
        ctx.action.get("path") or default, ctx.runtime_vars, ctx.pw)
    raw = "" if raw is None else str(raw).strip()
    if not raw:
        raw = default
    return os.path.basename(raw.replace("\\", "/")) or default


def _existing_file(ctx):
    reference = str(ctx.action.get("variable") or "").strip()
    if not reference:
        return None
    value = resolve_val(
        reference, ctx.runtime_vars, ctx.pw, strict=True)
    if not isinstance(value, FileValue):
        raise TypeError(
            '"File Variable" must name a file value, not a '
            f"{type(value).__name__}.")
    return value


WRITE_TEXT_SPEC = ActionSpec(
    "Write_Text_File", "Files & Folders",
    "Create a text file value and save it in a variable.",
    (
        Param("path", "File Name", ParamType.TEXT, default="file.txt",
              placeholder="report.txt",
              help="Name stored on the new file value. A path is reduced to "
                   "its final name because file values carry no folder path. "
                   "The default is file.txt."),
        Param("content", "Content", ParamType.MULTILINE,
              required=False, default="", placeholder="Hello, world!",
              help="Text or a @variable. The file value is replaced with "
                   "exactly this text. Leave empty to create an empty file."),
        Param("encoding", "Encoding", ParamType.TEXT,
              required=False, default="utf-8", placeholder="utf-8",
              help="Text encoding used to create the bytes, such as utf-8 or "
                   "latin-1. An empty value falls back to utf-8."),
        save_to("Save file into variable name", default="file"),
    ),
    catalog_summary="Create a text file value in a variable",
    notes="Builds an in-memory FileValue and saves it in Save File Variable, "
          "default file. It never writes to the real disk and no path is "
          "stored in the variable. File Name is display metadata and is"
          " reduced to its final component. Content may be a literal or a "
          "@variable and defaults to empty. Use Append_Text_File to add to an "
          "existing file value, or Save_to_Disk to copy it to the computer.",
)

WRITE_BINARY_SPEC = ActionSpec(
    "Write_Binary_File", "Files & Folders",
    "Decode base64 text and save the bytes as a file value.",
    (
        Param("path", "File Name", ParamType.TEXT, default="file.bin",
              placeholder="data.bin",
              help="Name stored on the new file value. A path is reduced to "
                   "its final name because file values carry no folder path."),
        Param("content", "Base64 Content", ParamType.MULTILINE,
              placeholder="aGVsbG8=",
              help="Standard base64 text or a @variable holding it, for "
                   "example aGVsbG8= for hello. It must decode successfully; "
                   "empty content is rejected."),
        save_to("Save file into variable name", default="file"),
    ),
    catalog_summary="Create a binary file value from base64",
    notes="Creates an in-memory FileValue and saves it in Save File Variable, "
          "default file. Content must be valid standard base64; whitespace is "
          "stripped from the ends, and invalid input or empty content raises "
          "an error. No real path is created. Use Save_to_Disk to copy the "
          "value to the computer.",
)

APPEND_TEXT_SPEC = ActionSpec(
    "Append_Text_File", "Files & Folders",
    "Append text to a file value, creating a new value when none is given.",
    (
        Param("variable", "File Variable (optional)", ParamType.VARIABLE,
              required=False, default="", ref_prefix="@", placeholder="@log",
              accepts=(FileValue,),
              help="Optional file value to append to, written as @name. "
                   "Leave empty to create a new file value. The original "
                   "value is not changed; a new immutable value replaces it "
                   "in Save File Variable."),
        Param("path", "File Name (optional)", ParamType.TEXT,
              required=False, default="", placeholder="log.txt",
              help="Name for the new file value. Leave empty to keep the "
                   "existing value's name or use file.txt for a new empty "
                   "value. A path is reduced to its final component."),
        Param("content", "Content", ParamType.MULTILINE,
              required=False, default="", placeholder="more text",
              help="Text or a @variable appended exactly as written. Leave "
                   "empty to create or touch the file without adding text."),
        Param("encoding", "Encoding", ParamType.TEXT,
              required=False, default="utf-8", placeholder="utf-8",
              help="Text encoding used to append, such as utf-8 or latin-1. "
                   "An empty value falls back to utf-8."),
        save_to("Save file into variable name", default="file"),
    ),
    catalog_summary="Append text to a file value",
    notes="Reads the optional File Variable, appends Content, and saves a new "
          "FileValue in Save File Variable, default file. The original value "
          "is immutable and is not changed. With no File Variable the value "
          "starts empty and uses File Name, default file.txt. No real disk "
          "path is used; Save_to_Disk copies the result out.",
)

INFO_SPEC = ActionSpec(
    "File_Info", "Files & Folders",
    "Describe a file value: its name, size, MIME type, and blob id.",
    (
        Param("variable", "File Variable", ParamType.VARIABLE,
              required=True, ref_prefix="@", placeholder="@report",
              accepts=(FileValue,),
              help="A variable holding a file value, written as @name. "
                   "Folders are dictionaries, so use dictionary operations "
                   "for them."),
        save_to("Save details into variable name", default="file_info"),
    ),
    catalog_summary="Describe a file value",
    notes=(
        "Saves a dictionary to the output variable, default file_info. "
        "The dictionary always has these keys and types:\n"
        "- name (string): the file name without a folder path.\n"
        "- size (integer): the size in bytes.\n"
        "- mime_type (string): the MIME type guessed from the file name, "
        "or application/octet-stream when guessing fails.\n"
        "- blob_id (string): the run-local identifier for the stored file "
        "contents. It is not a path and is not stable outside the current "
        "run; use Save_to_Disk to write the file to the computer.\n"
        "- type (string): always the literal file.\n\n"
        "Example dictionary: {\"name\": \"report.pdf\", \"size\": 2048, "
        "\"mime_type\": \"application/pdf\", \"blob_id\": "
        "\"blob_abc123\", \"type\": \"file\"}.\n\n"
        "Folders are dictionary variables, not file values, so File_Info "
        "does not describe them. The file bytes are not read, which makes "
        "this action cheap even for large files."
    ),
)


def _write_text(ctx):
    encoding = _text(ctx, "encoding", "utf-8") or "utf-8"
    value = FileValue.from_text(
        _filename(ctx, "file.txt"), _text(ctx, "content"), encoding)
    destination = ctx.dest("save_to", "file")
    ctx.runtime_vars[destination] = value
    ctx.notify()


def _write_binary(ctx):
    payload = _text(ctx, "content").strip()
    if not payload:
        raise ValueError("Write Binary File needs base64 content.")
    try:
        data = base64.b64decode(payload, validate=True)
    except ValueError as exc:
        raise ValueError(
            "Write Binary File content is not valid base64.") from exc
    value = FileValue.from_bytes(_filename(ctx, "file.bin"), data)
    destination = ctx.dest("save_to", "file")
    ctx.runtime_vars[destination] = value
    ctx.notify()


def _append_text(ctx):
    encoding = _text(ctx, "encoding", "utf-8") or "utf-8"
    source = _existing_file(ctx)
    added = _text(ctx, "content").encode(encoding)
    if source is None:
        data = added
        name = _filename(ctx, "file.txt")
    else:
        try:
            data = source.read_bytes() + added
        except BlobMissingError as exc:
            raise ValueError(f"Could not read @{source.name}: {exc}") from exc
        name = source.name
    requested = str(resolve_path(
        ctx.action.get("path") or "", ctx.runtime_vars, ctx.pw) or "").strip()
    if requested:
        name = os.path.basename(requested.replace("\\", "/")) or name
    value = FileValue.from_bytes(name, data)
    destination = ctx.dest("save_to", "file")
    ctx.runtime_vars[destination] = value
    ctx.notify()


def _info(ctx):
    source = _existing_file(ctx)
    if source is None:
        raise ValueError("File Info needs a file variable.")
    destination = ctx.dest("save_to", "file_info")
    ctx.runtime_vars[destination] = {
        "name": source.name,
        "size": source.size,
        "mime_type": mimetypes.guess_type(source.name)[0] or "application/octet-stream",
        "blob_id": source.blob_id,
        "type": "file",
    }
    ctx.notify()


WRITE_TEXT_ACTION = action(WRITE_TEXT_SPEC, run=_write_text)
WRITE_BINARY_ACTION = action(WRITE_BINARY_SPEC, run=_write_binary)
APPEND_TEXT_ACTION = action(APPEND_TEXT_SPEC, run=_append_text)
INFO_ACTION = action(INFO_SPEC, run=_info)
