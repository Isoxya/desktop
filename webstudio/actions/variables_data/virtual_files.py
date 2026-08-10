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
from webstudio.variables import FileValue

PATH_OPERATIONS = ("Join", "Basename", "Dirname", "Extension", "Stem")

WRITE_TEXT_SPEC = ActionSpec(
    "Write_Text_File", "Files & Folders",
    "Write or replace a text file in the run's virtual filesystem, creating "
    "missing parent folders.",
    (
        Param("path", "File Path", ParamType.PATH, default="file.txt",
              placeholder="reports/report.txt",
              help="Run-scoped virtual path such as reports/report.txt, or a "
                   "@variable holding one. The file lives in the run; use "
                   "Save_to_Disk to copy it out."),
        Param("content", "Content", ParamType.MULTILINE,
              required=False, default="", placeholder="Hello, world!",
              help="Text or a @variable. The file is replaced with exactly "
                   "this text. Leave empty to create an empty file."),
        Param("encoding", "Encoding", ParamType.TEXT,
              required=False, default="utf-8", placeholder="utf-8",
              help="Text encoding used to write the file, such as utf-8 or "
                   "latin-1. An empty value falls back to utf-8."),
    ),
    catalog_summary="Write text to a file inside the run",
    notes="Writes to a run-scoped virtual path such as reports/out.txt; it "
          "never writes to the real disk. The whole file is replaced, and "
          "missing parent folders are created. Content may be a literal or a "
          "@variable and defaults to empty. Use Append_Text_File to add to an "
          "existing file, or Save_to_Disk to copy it to the computer.",
)

WRITE_BINARY_SPEC = ActionSpec(
    "Write_Binary_File", "Files & Folders",
    "Decode base64 text and write the bytes to a file in the run's virtual "
    "filesystem.",
    (
        Param("path", "File Path", ParamType.PATH, default="file.bin",
              placeholder="data.bin",
              help="Run-scoped virtual path such as data.bin, or a @variable "
                   "holding one. The file is written inside the run; use "
                   "Save_to_Disk to copy it out."),
        Param("content", "Base64 Content", ParamType.MULTILINE,
              placeholder="aGVsbG8=",
              help="Standard base64 text or a @variable holding it, for "
                   "example aGVsbG8= for hello. It must decode successfully; "
                   "empty content is rejected."),
    ),
    catalog_summary="Write base64 content to a file inside the run",
    notes="Writes to a run-scoped virtual path and creates missing parent "
          "folders. Content must be valid standard base64; whitespace is "
          "stripped from the ends, and invalid input or empty content raises "
          "an error. The file is replaced. Use Write_Text_File for plain text "
          "or Save_to_Disk to copy the result out.",
)

APPEND_TEXT_SPEC = ActionSpec(
    "Append_Text_File", "Files & Folders",
    "Append text to a file in the run's virtual filesystem, creating it when "
    "missing.",
    (
        Param("path", "File Path", ParamType.PATH, default="file.txt",
              placeholder="logs/run.log",
              help="Run-scoped virtual path such as logs/run.log, or a "
                   "@variable holding one. A real project asset is copied "
                   "into the run before text is appended."),
        Param("content", "Content", ParamType.MULTILINE,
              required=False, default="", placeholder="more text",
              help="Text or a @variable appended exactly as written. Leave "
                   "empty to create or touch the file without adding text."),
        Param("encoding", "Encoding", ParamType.TEXT,
              required=False, default="utf-8", placeholder="utf-8",
              help="Text encoding used to append, such as utf-8 or latin-1. "
                   "An empty value falls back to utf-8."),
    ),
    catalog_summary="Append text to a file inside the run",
    notes="Writes to a run-scoped virtual path and creates the file and any "
          "missing parent folders when needed. If Path points at a real "
          "project asset, the run gets a copy first and only that copy is "
          "changed; the real file is untouched. Content may be a literal or a "
          "@variable and defaults to empty. Use Write_Text_File to replace "
          "the whole file, or Save_to_Disk to copy it out.",
)

COPY_SPEC = ActionSpec(
    "Copy_File", "Files & Folders",
    "Copy a run file, run folder, or read-only project asset to another path "
    "in the run.",
    (
        Param("source", "Source", ParamType.PATH,
              placeholder="reports/source.csv",
              help="A run-scoped path or a real project asset path. A "
                   "@variable holding a path is accepted. The source is read "
                   "only."),
        Param("destination", "Destination", ParamType.PATH,
              default="copy", placeholder="archive/copy.csv",
              help="Run-scoped destination path or a @variable holding one. "
                   "If it is an existing folder, the source is copied into "
                   "it. Missing parent folders are created."),
    ),
    catalog_summary="Copy a file or folder into the run",
    notes="Source may be a run path or a real project asset; Destination is "
          "always a run-scoped virtual path, so the real disk is never "
          "written. Missing parent folders are created. If Destination is an "
          "existing folder, the copy is placed inside it with the source "
          "name. An existing destination file is replaced.",
)

MOVE_SPEC = ActionSpec(
    "Move_File", "Files & Folders",
    "Move or rename a run file or folder, leaving real project assets "
    "unchanged.",
    (
        Param("source", "Source", ParamType.PATH,
              placeholder="reports/old.csv",
              help="Run-scoped source path or a @variable holding one. A real "
                   "project asset is copied into the run and that copy is "
                   "moved; the real file is not changed."),
        Param("destination", "Destination", ParamType.PATH,
              placeholder="archive/new.csv",
              help="Run-scoped destination path or a @variable holding one. "
                   "If it is an existing folder, the source is moved inside "
                   "with its current name."),
    ),
    catalog_summary="Move or rename a file inside the run",
    notes="Both paths are run-scoped. If Source is a real project asset, it "
          "is copied into the run first and only that copy is moved; the real "
          "file stays in place. If Destination is an existing folder, the "
          "source keeps its name inside it. Missing parent folders are "
          "created. Use Copy_File to keep the original.",
)

DELETE_SPEC = ActionSpec(
    "Delete_File", "Files & Folders",
    "Delete a file or, with recursive enabled, a folder from the run's "
    "virtual filesystem.",
    (
        Param("path", "Path", ParamType.PATH, placeholder="reports/old.csv",
              help="Run-scoped path to a file or folder, or a @variable "
                   "holding one. Real project assets are copied into the run "
                   "first, so the real file is never deleted."),
        Param("recursive", "Delete Folders Recursively",
              ParamType.BOOLEAN, required=False, default=False,
              help="True removes a folder and all of its contents. False "
                   "deletes only files and raises an error when Path is a "
                   "folder."),
    ),
    danger=True,
    catalog_summary="Delete a file or folder inside the run",
    notes="Only run-scoped paths are deleted; if Path names a real project "
          "asset, the run copy is deleted and the real file remains. Deleting "
          "a folder requires Delete Folders Recursively true, otherwise the "
          "action raises an error. A missing path also raises an error. This "
          "action is marked dangerous because deletion cannot be undone.",
)

FOLDER_SPEC = ActionSpec(
    "Create_Folder", "Files & Folders",
    "Create a folder and any missing parents in the run's virtual "
    "filesystem.",
    (
        Param("path", "Folder Path", ParamType.PATH, default="folder",
              placeholder="reports/2026",
              help="Run-scoped folder path such as reports/2026, or a "
                   "@variable holding one. Missing parents are created and an "
                   "existing folder is left as it is."),
    ),
    catalog_summary="Create a folder inside the run",
    notes="Creates the folder inside the run, including missing parent "
          "folders. It succeeds when the folder already exists. No variable "
          "is saved and nothing is written to the real disk; use Save_to_Disk "
          "to copy a folder out later.",
)

LIST_FOLDER_SPEC = ActionSpec(
    "List_Folder", "Files & Folders",
    "List files under a run folder or read-only project asset folder in "
    "natural name order.",
    (
        Param("folder", "Folder", ParamType.PATH, default="vfs:///",
              placeholder="reports",
              help="A run folder path such as reports, a real project asset "
                   "folder, or a @variable holding one. A plain name that "
                   "does not exist on disk is treated as a run path."),
        Param("pattern", "Name Pattern", ParamType.TEXT,
              required=False, default="",
              placeholder="*.csv",
              help="Optional glob applied to each file name, such as *.csv or "
                   "report-?.txt. Leave empty to list every file. It does not "
                   "match the full path."),
        Param("recursive", "Include Subfolders", ParamType.BOOLEAN,
              required=False, default=False,
              help="True walks subfolders and returns matching files at every "
                   "depth. False lists only files directly inside Folder."),
        save_to("Save list into variable name", default="folder_items"),
        Param("count_to", "Save Count into Variable (optional)",
              ParamType.VARIABLE, required=False, default="",
              ref_prefix="@",
              help="Optional variable name, without @, that receives the "
                   "number of listed files. Leave empty to skip the count."),
    ),
    catalog_summary="List files inside a folder in the run",
    notes="Saves a list of file paths to the output variable, default "
          "folder_items, and can also save the count. Folders are not "
          "included. A run folder returns vfs:/// paths and a real project "
          "asset folder returns real paths. Name Pattern is matched against "
          "each file name, not the full path, and Include Subfolders walks "
          "below the folder. A missing or non-folder path raises an error.",
)

INFO_SPEC = ActionSpec(
    "File_Info", "Files & Folders",
    "Return details about a run path or project asset, including existence, "
    "type, size, and modification time.",
    (
        Param("path", "Path", ParamType.PATH, placeholder="reports/report.csv",
              help="Run-scoped path or a real project asset path, or a "
                   "@variable holding one. A missing path is reported with "
                   "exists false instead of failing."),
        save_to("Save details into variable name", default="file_info"),
    ),
    catalog_summary="Describe a file or folder in the run",
    notes="Saves a dictionary to the output variable, default file_info. For "
          "an existing path it has path, exists, name, is_file, is_folder, "
          "size in bytes, and modified as local time text. A missing path "
          "returns a dictionary with path and exists false instead of "
          "raising. Size for a folder is the folder entry size reported by "
          "the operating system, not the total of its files.",
)

PATH_SPEC = ActionSpec(
    "Path_Operation", "Files & Folders",
    "Combine or split a path as text without reading or changing any file.",
    (
        Param("operation", "Operation", ParamType.SELECT,
              options=PATH_OPERATIONS, default="Join",
              help="Choose the result. Join appends Name to Join to Path; "
                   "Basename returns the last name; Dirname returns the "
                   "parent; Extension returns the suffix including the dot; "
                   "Stem returns the last name without the suffix."),
        Param("path", "Path", ParamType.TEXT,
              placeholder="reports/2026/summary.csv",
              help="Path text or a @variable holding it. A plain relative "
                   "name is treated as a run path; an existing absolute path "
                   "is treated as a real path. The path does not need to "
                   "exist."),
        Param("join_name", "Name to Join", ParamType.TEXT,
              required=False, default="",
              placeholder="summary.csv",
              help="Name appended to Path when Operation is Join. It may "
                   "include subfolders. Ignored by the other operations."),
        save_to("Save result into variable name", default="path_result"),
    ),
    catalog_summary="Combine or take apart a path",
    notes="Saves the result to the output variable, default path_result. Join "
          "appends Name to Join to Path; Basename, Dirname, Extension, and "
          "Stem inspect it. Extension includes the leading dot and may be "
          "empty, and Stem is the last name without its extension. The path "
          "does not need to exist. Run paths stay virtual and real paths keep "
          "their form; no file is read or written.",
)


def _path(ctx, key, default=""):
    raw = resolve_path(
        ctx.action.get(key, default), ctx.runtime_vars, ctx.pw)
    if isinstance(raw, (FileValue, dict)):
        return raw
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


# These actions belong to the hidden legacy VFS compatibility layer.  New
# workflows use Copy_Variable, Move_Variable, Delete_Variable, and the actions
# in file_values.py instead.
WRITE_TEXT_ACTION = action(WRITE_TEXT_SPEC, run=_write_text, legacy=True)
WRITE_BINARY_ACTION = action(WRITE_BINARY_SPEC, run=_write_binary, legacy=True)
APPEND_TEXT_ACTION = action(APPEND_TEXT_SPEC, run=_append_text, legacy=True)
COPY_ACTION = action(COPY_SPEC, run=_copy, legacy=True)
MOVE_ACTION = action(MOVE_SPEC, run=_move, legacy=True)
DELETE_ACTION = action(DELETE_SPEC, run=_delete, legacy=True)
FOLDER_ACTION = action(FOLDER_SPEC, run=_mkdir, legacy=True)
LIST_FOLDER_ACTION = action(LIST_FOLDER_SPEC, run=_list_folder, legacy=True)
INFO_ACTION = action(INFO_SPEC, run=_info, legacy=True)
PATH_ACTION = action(PATH_SPEC, run=_path_operation, legacy=True)
