# -*- coding: utf-8 -*-
"""The only two actions that may touch the user's real files."""

import base64
import os

from webstudio.actions.registry import action
from webstudio.actions.runtime.files import read_file_content
from webstudio.actions.runtime.values import resolve_path, resolve_val
from webstudio.actions.runtime.vfs import display_home_path, home_path
from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, save_to,
)

SAVE_COLLISIONS = ("Error", "Rename", "Skip")
LOAD_FORMATS = (
    "Auto (text/base64)", "Text", "Base64", "File", "Folder",
)

SAVE_SPEC = ActionSpec(
    "Save_to_Disk", "Variables & Data Handling",
    "Copy a run file or folder to the user's home directory",
    (
        Param("variable", "File or Folder Variable", ParamType.VARIABLE,
              accepts=(str,), ref_prefix="@",
              help="The virtual file or folder created during the run."),
        Param("path", "Destination Path", ParamType.PATH,
              placeholder="/Documents/report.csv",
              help="Paths are rooted at your home directory: / is your home "
                   "folder. Missing folders are created. Existing files are "
                   "never edited or overwritten."),
        Param("on_exists", "If the File Exists", ParamType.SELECT,
              options=SAVE_COLLISIONS, default="Error",
              help="Error stops the action, Rename writes name (2), and "
                   "Skip leaves the existing file alone."),
    ),
    danger=True,
)

LOAD_SPEC = ActionSpec(
    "Load_from_Disk", "Variables & Data Handling",
    "Import a file or folder from the user's home directory into the run",
    (
        Param("path", "Source Path", ParamType.PATH,
              placeholder="/Documents/report.csv",
              help="Paths are rooted at your home directory: / is your home "
                   "folder."),
        Param("load_as", "Load As", ParamType.SELECT,
              options=LOAD_FORMATS, default="Auto (text/base64)",
              help="Auto copies text or base64 into the variable. File and "
                   "Folder import into the run and save a virtual path."),
        save_to("Save into variable name", default="file_content"),
    ),
    danger=True,
)


def _expanded_path(ctx, value):
    raw = resolve_path(value or "", ctx.runtime_vars, ctx.pw)
    if not raw:
        raise ValueError("A path is required.")
    return home_path(raw)


def _load(ctx):
    path = _expanded_path(ctx, ctx.action.get("path"))
    mode = str(ctx.action.get("load_as") or LOAD_FORMATS[0])
    destination = ctx.dest("save_to", "file_content")
    if os.path.isdir(path):
        if mode in ("Text", "Base64"):
            raise NotADirectoryError(
                f"'{display_home_path(path)}' is a folder, not a file.")
        virtual = ctx.vfs.import_from_disk(path)
        ctx.runtime_vars[destination] = virtual
        ctx.notify()
        return
    if not os.path.isfile(path):
        raise FileNotFoundError(
            f"'{display_home_path(path)}' does not exist.")

    if mode == "File":
        value = ctx.vfs.import_from_disk(path)
    elif mode == "Folder":
        raise NotADirectoryError(
            f"'{display_home_path(path)}' is a file, not a folder.")
    elif mode == "Text":
        with open(path, "r", encoding="utf-8-sig") as handle:
            value = handle.read()
    elif mode == "Base64":
        with open(path, "rb") as handle:
            value = base64.b64encode(handle.read()).decode("ascii")
    else:
        value, _is_text = read_file_content(path)
    ctx.runtime_vars[destination] = value
    ctx.notify()


def _save(ctx):
    source = resolve_val(
        ctx.action.get("variable", ""), ctx.runtime_vars, ctx.pw,
        strict=True)
    if not isinstance(source, str) or not source.strip():
        raise ValueError(
            "Save to Disk needs a file or folder variable.")
    source = ctx.vfs.runtime_read_path(source)
    target = _expanded_path(ctx, ctx.action.get("path"))
    ctx.vfs.export_to_disk(
        source, target, ctx.action.get("on_exists", "Error"))


SAVE_ACTION = action(SAVE_SPEC, run=_save)
LOAD_ACTION = action(LOAD_SPEC, run=_load)
