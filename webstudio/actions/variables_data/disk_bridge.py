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
    "Save_to_Disk", "Files & Folders",
    "Copy a run file or folder to the user's home directory, creating missing "
    "folders without overwriting.",
    (
        Param("variable", "File or Folder Variable", ParamType.VARIABLE,
              accepts=(str,), ref_prefix="@",
              help="A variable holding the run file or folder to copy, "
                   "written as @name. It should come from a run path such as "
                   "a vfs:/// value produced by Load_from_Disk or a write "
                   "action."),
        Param("path", "Destination Path", ParamType.PATH,
              placeholder="/Documents/report.csv",
              help="Real destination path rooted at the home directory: / is "
                   "home, and /Documents/report.csv means "
                   "~/Documents/report.csv. Missing folders are created. An "
                   "existing folder receives the source inside it. In the "
                   "Flatpak sandbox, use Desktop, Documents, or Downloads."),
        Param("on_exists", "If the File Exists", ParamType.SELECT,
              options=SAVE_COLLISIONS, default="Error",
              help="Choose what happens when the destination file or folder "
                   "already exists. Error stops the action; Rename writes a "
                   "numbered name such as name (2).ext; Skip leaves the "
                   "existing item alone."),
    ),
    danger=True,
    catalog_summary="Copy a run file or folder to the home folder",
    notes="Variable must hold a run file or folder, usually a vfs:/// path "
          "from Load_from_Disk or a write action. Destination is a real path "
          "rooted at home: / means the home folder and /Documents/x is "
          "~/Documents/x; missing folders are created. Existing files are "
          "never overwritten: Error stops, Rename writes name (2), and Skip "
          "leaves the existing file unchanged. An existing folder as "
          "Destination receives the source inside it. This is one of the only "
          "actions that writes to the real disk. In the Flatpak sandbox, the "
          "home folder is private; Desktop, Documents, and Downloads are "
          "available.",
)

LOAD_SPEC = ActionSpec(
    "Load_from_Disk", "Files & Folders",
    "Copy a file or folder from the user's home directory into the run, "
    "either as a virtual file or as text or base64 content.",
    (
        Param("path", "Source Path", ParamType.PATH,
              placeholder="/Documents/report.csv",
              help="Real source path rooted at the home directory: / is home "
                   "and /Documents/report.csv means ~/Documents/report.csv. A "
                   "@variable holding a path is accepted. The item must "
                   "exist. In the Flatpak sandbox, use Desktop, Documents, or "
                   "Downloads."),
        Param("load_as", "Load As", ParamType.SELECT,
              options=LOAD_FORMATS, default="Auto (text/base64)",
              help="Auto imports a folder as a run path and reads a file as "
                   "text or base64 by content; Text always reads UTF-8 text "
                   "with any byte order mark removed; Base64 always returns "
                   "base64 text; File copies a file into imports/ and saves "
                   "its run path; Folder imports a folder into imports/ and "
                   "saves its run path. Text and Base64 fail on a folder; "
                   "Folder fails on a file."),
        save_to("Save into variable name", default="file_content"),
    ),
    danger=True,
    catalog_summary="Import a home file or folder into the run",
    notes="Saves to the output variable, default file_content. Path is a real "
          "path rooted at home: / is home and /Documents/x is ~/Documents/x. "
          "Load As File imports into imports/ under the run and saves the "
          "vfs:/// path; Load As Folder does the same but fails when Path is "
          "a file. Auto imports a folder, and for a file returns text or "
          "base64 by content. Text and Base64 read a file only and fail on a "
          "folder, and a missing path raises an error. In the Flatpak sandbox, "
          "the home folder is private; Desktop, Documents, and Downloads are "
          "available.",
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
