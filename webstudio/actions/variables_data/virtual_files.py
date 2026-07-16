# -*- coding: utf-8 -*-
"""File and folder actions that stay inside the run's virtual filesystem."""

import base64
import os

from webstudio.actions.registry import action
from webstudio.actions.runtime.values import resolve_path, resolve_val
from webstudio.actions.runtime.vfs import (
    is_virtual, virtual_basename, virtual_dirname, virtual_extension,
    virtual_join, virtual_path, virtual_stem,
)
from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, save_to,
)

PATH_OPERATIONS = ("Join", "Basename", "Dirname", "Extension", "Stem")

WRITE_TEXT_SPEC = ActionSpec(
    "Write_Text_File", "Variables & Data Handling",
    "Write text to a file inside the run",
    (
        Param("path", "File Path", ParamType.PATH, default="file.txt",
              help="A run path. Use Save_to_Disk to copy it to your computer."),
        Param("content", "Content", ParamType.MULTILINE,
              required=False, default="",
              help="Text, or @variable. The file is replaced."),
        Param("encoding", "Encoding", ParamType.TEXT,
              required=False, default="utf-8"),
    ),
)

WRITE_BINARY_SPEC = ActionSpec(
    "Write_Binary_File", "Variables & Data Handling",
    "Write base64 content to a file inside the run",
    (
        Param("path", "File Path", ParamType.PATH, default="file.bin"),
        Param("content", "Base64 Content", ParamType.MULTILINE,
              help="Base64 text, or @variable holding base64 text."),
    ),
)

APPEND_TEXT_SPEC = ActionSpec(
    "Append_Text_File", "Variables & Data Handling",
    "Append text to a file inside the run",
    (
        Param("path", "File Path", ParamType.PATH, default="file.txt"),
        Param("content", "Content", ParamType.MULTILINE,
              required=False, default="", help="Text, or @variable."),
        Param("encoding", "Encoding", ParamType.TEXT,
              required=False, default="utf-8"),
    ),
)

COPY_SPEC = ActionSpec(
    "Copy_File", "Variables & Data Handling",
    "Copy a file or folder into the run",
    (
        Param("source", "Source", ParamType.PATH,
              help="A run path, or a read-only project asset."),
        Param("destination", "Destination", ParamType.PATH,
              default="copy",
              help="A run path. It never writes outside the run."),
    ),
)

MOVE_SPEC = ActionSpec(
    "Move_File", "Variables & Data Handling",
    "Move or rename a file inside the run",
    (
        Param("source", "Source", ParamType.PATH,
              help="A run path. Real files cannot be moved."),
        Param("destination", "Destination", ParamType.PATH),
    ),
)

DELETE_SPEC = ActionSpec(
    "Delete_File", "Variables & Data Handling",
    "Delete a file or folder inside the run",
    (
        Param("path", "Path", ParamType.PATH,
              help="A run path. Real files cannot be deleted."),
        Param("recursive", "Delete Folders Recursively",
              ParamType.BOOLEAN, required=False, default=False),
    ),
    danger=True,
)

FOLDER_SPEC = ActionSpec(
    "Create_Folder", "Variables & Data Handling",
    "Create a folder inside the run",
    (
        Param("path", "Folder Path", ParamType.PATH, default="folder"),
    ),
)

LIST_FOLDER_SPEC = ActionSpec(
    "List_Folder", "Variables & Data Handling",
    "List files inside a folder in the run",
    (
        Param("folder", "Folder", ParamType.PATH, default="vfs:///",
              help="A run folder, or a read-only project asset folder."),
        Param("pattern", "Name Pattern", ParamType.TEXT,
              required=False, default="",
              placeholder="*.csv", help="Optional glob such as *.csv."),
        Param("recursive", "Include Subfolders", ParamType.BOOLEAN,
              required=False, default=False),
        save_to("Save list into variable name", default="folder_items"),
        Param("count_to", "Save Count into Variable (optional)",
              ParamType.VARIABLE, required=False, default="",
              ref_prefix="@"),
    ),
)

INFO_SPEC = ActionSpec(
    "File_Info", "Variables & Data Handling",
    "Describe a file or folder in the run",
    (
        Param("path", "Path", ParamType.PATH,
              help="A run path, or a read-only project asset."),
        save_to("Save details into variable name", default="file_info"),
    ),
)

PATH_SPEC = ActionSpec(
    "Path_Operation", "Variables & Data Handling",
    "Combine or take apart a path without touching the disk",
    (
        Param("operation", "Operation", ParamType.SELECT,
              options=PATH_OPERATIONS, default="Join"),
        Param("path", "Path", ParamType.TEXT,
              placeholder="reports/2026", help="The path to inspect."),
        Param("join_name", "Name to Join", ParamType.TEXT,
              required=False, default="",
              placeholder="summary.csv", help="Only used by Join."),
        save_to("Save result into variable name", default="path_result"),
    ),
)


def _path(ctx, key, default=""):
    raw = resolve_path(
        ctx.action.get(key, default), ctx.runtime_vars, ctx.pw)
    if not str(raw or "").strip():
        raise ValueError("A path is required.")
    return str(raw)


def _virtual_path(ctx, key, default="", copy=False):
    return ctx.vfs.runtime_path(_path(ctx, key, default), copy=copy)


def _text(ctx, key, default=""):
    value = resolve_val(
        ctx.action.get(key, default), ctx.runtime_vars, ctx.pw)
    return "" if value is None else str(value)


def _write_text(ctx):
    ctx.vfs.write_text(
        _virtual_path(ctx, "path", "file.txt"),
        _text(ctx, "content"),
        _text(ctx, "encoding", "utf-8") or "utf-8")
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
    ctx.vfs.write_bytes(_virtual_path(ctx, "path", "file.bin"), data)
    ctx.notify()


def _append_text(ctx):
    ctx.vfs.append_text(
        _virtual_path(ctx, "path", "file.txt", copy=True),
        _text(ctx, "content"),
        _text(ctx, "encoding", "utf-8") or "utf-8")
    ctx.notify()


def _copy(ctx):
    source = ctx.vfs.runtime_read_path(_path(ctx, "source"))
    destination = _virtual_path(ctx, "destination", "copy")
    if ctx.vfs.isdir(destination):
        destination = virtual_join(destination, virtual_basename(
            virtual_path(source)))
    ctx.vfs.copy(source, destination)
    ctx.notify()


def _move(ctx):
    source = _virtual_path(ctx, "source", copy=True)
    destination = _virtual_path(ctx, "destination")
    if ctx.vfs.isdir(destination):
        destination = virtual_join(destination, virtual_basename(source))
    ctx.vfs.move(source, destination)
    ctx.notify()


def _delete(ctx):
    recursive = str(ctx.action.get("recursive", "false")).strip().lower() \
        in ("true", "1", "yes", "on")
    ctx.vfs.delete(
        _virtual_path(ctx, "path", copy=True), recursive=recursive)
    ctx.notify()


def _mkdir(ctx):
    ctx.vfs.mkdir(_virtual_path(ctx, "path", "folder"))
    ctx.notify()


def _list_folder(ctx):
    folder = ctx.vfs.runtime_read_path(_path(ctx, "folder"))
    recursive = str(ctx.action.get("recursive", "false")).strip().lower() \
        in ("true", "1", "yes", "on")
    items = ctx.vfs.entries(
        folder, _text(ctx, "pattern"), recursive=recursive)
    destination = ctx.dest("save_to", "folder_items")
    ctx.runtime_vars[destination] = items
    count_to = ctx.dest("count_to", "")
    if count_to:
        ctx.runtime_vars[count_to] = len(items)
    ctx.notify()


def _info(ctx):
    value = ctx.vfs.runtime_read_path(_path(ctx, "path"))
    destination = ctx.dest("save_to", "file_info")
    ctx.runtime_vars[destination] = ctx.vfs.info(value)
    ctx.notify()


def _path_operation(ctx):
    operation = str(ctx.action.get("operation") or "Join")
    path = ctx.vfs.source_or_virtual(_text(ctx, "path"))
    name = _text(ctx, "join_name")
    if operation == "Join":
        if is_virtual(path):
            result = virtual_join(path, name)
        else:
            result = os.path.join(path, name)
    elif is_virtual(path):
        funcs = {
            "Basename": virtual_basename,
            "Dirname": virtual_dirname,
            "Extension": virtual_extension,
            "Stem": virtual_stem,
        }
        result = funcs[operation](path)
    else:
        funcs = {
            "Basename": os.path.basename,
            "Dirname": os.path.dirname,
            "Extension": lambda value: os.path.splitext(value)[1],
            "Stem": lambda value: os.path.splitext(os.path.basename(value))[0],
        }
        result = funcs[operation](path)
    destination = ctx.dest("save_to", "path_result")
    ctx.runtime_vars[destination] = result
    ctx.notify()


WRITE_TEXT_ACTION = action(WRITE_TEXT_SPEC, run=_write_text)
WRITE_BINARY_ACTION = action(WRITE_BINARY_SPEC, run=_write_binary)
APPEND_TEXT_ACTION = action(APPEND_TEXT_SPEC, run=_append_text)
COPY_ACTION = action(COPY_SPEC, run=_copy)
MOVE_ACTION = action(MOVE_SPEC, run=_move)
DELETE_ACTION = action(DELETE_SPEC, run=_delete)
FOLDER_ACTION = action(FOLDER_SPEC, run=_mkdir)
LIST_FOLDER_ACTION = action(LIST_FOLDER_SPEC, run=_list_folder)
INFO_ACTION = action(INFO_SPEC, run=_info)
PATH_ACTION = action(PATH_SPEC, run=_path_operation)
