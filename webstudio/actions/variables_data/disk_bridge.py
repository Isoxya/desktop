# -*- coding: utf-8 -*-
"""The only two actions that may touch the user's real files."""

import base64
import json
import os
import shutil

from webstudio.actions.registry import action
from webstudio.actions.runtime.files import read_file_content
from webstudio.actions.runtime.values import resolve_path, resolve_val
from webstudio.actions.runtime.vfs import display_home_path, home_path
from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, save_to,
)
from webstudio.variables import FileValue, file_from_path, folder_from_path

SAVE_COLLISIONS = ("Error", "Rename", "Skip")
LOAD_FORMATS = (
    "Auto (text/base64)", "Text", "Base64", "File", "Folder",
)

SAVE_SPEC = ActionSpec(
    "Save_to_Disk", "Files & Folders",
    "Write a file value or a folder dictionary to the user's home directory, "
    "creating missing folders without overwriting.",
    (
        Param("variable", "File or Folder Variable", ParamType.VARIABLE,
              accepts=(FileValue, dict), ref_prefix="@",
              help="A variable holding a FileValue or a dictionary tree of "
                   "files, dictionaries, lists, and scalar values, written as "
                   "@name. Dictionary keys become paths; nested dictionaries "
                   "become folders, file values become files, text becomes "
                   ".txt, and lists/scalars become .json unless the key "
                   "already has a suffix."),
        Param("path", "Destination Path", ParamType.DISK_PATH,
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
    catalog_summary="Write a file value or folder dictionary to home",
    notes="Variable must hold a FileValue or a dictionary tree. Dictionary "
          "keys become paths: nested dictionaries become folders, file values "
          "become files, text becomes <key>.txt (or the key as-is when it has "
          "a suffix), and lists/scalars become <key>.json (or the key as-is "
          "when it has a suffix). Destination is a real path rooted at home: "
          "/ means the home folder and /Documents/x is ~/Documents/x; missing "
          "folders are created. Existing files are never overwritten: Error "
          "stops, Rename writes name (2), and Skip leaves the existing file "
          "unchanged. An existing folder as Destination receives the source "
          "inside it. This is one of the only actions that writes to the real "
          "disk. In the Flatpak sandbox, the home folder is private; Desktop, "
          "Documents, and Downloads are available.",
)

LOAD_SPEC = ActionSpec(
    "Load_from_Disk", "Files & Folders",
    "Load a file or folder from the user's home directory as a FileValue or "
    "database tree, or as text or base64 content.",
    (
        Param("path", "Source Path", ParamType.DISK_PATH,
              placeholder="/Documents/report.csv",
              help="Real source path rooted at the home directory: / is home "
                   "and /Documents/report.csv means ~/Documents/report.csv. A "
                   "@variable holding a path is accepted. The item must "
                   "exist. In the Flatpak sandbox, use Desktop, Documents, or "
                   "Downloads."),
        Param("load_as", "Load As", ParamType.SELECT,
              options=LOAD_FORMATS, default="Auto (text/base64)",
              help="Auto imports a folder as a dictionary tree and reads a "
                   "file as text or base64 by content; Text always reads "
                   "UTF-8 text with any byte order mark removed; Base64 "
                   "always returns base64 text; File copies the file into a "
                   "blob cache and saves a FileValue; Folder copies the "
                   "folder into a dictionary tree of FileValues. Text and "
                   "Base64 fail on a folder; Folder fails on a file."),
        save_to("Save into variable name", default="file_content"),
    ),
    danger=True,
    catalog_summary="Load a home file or folder into a variable",
    notes="Saves to the output variable, default file_content. Path is a real "
          "path rooted at home: / is home and /Documents/x is ~/Documents/x. "
          "Load As File copies the file into a content-addressed blob cache "
          "and saves a FileValue; Load As Folder copies the folder into a "
          "dictionary tree of FileValues and fails when Path is a file. Auto "
          "imports a folder, and for a file returns text or base64 by "
          "content. Text and Base64 read a file only and fail on a folder, "
          "and a missing path raises an error. In the Flatpak sandbox, the "
          "home folder is private; Desktop, Documents, and Downloads are "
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
        if mode in ("Text", "Base64", "File"):
            raise NotADirectoryError(
                f"'{display_home_path(path)}' is a folder, not a file.")
        ctx.runtime_vars[destination] = folder_from_path(path)
        ctx.notify()
        return
    if not os.path.isfile(path):
        raise FileNotFoundError(
            f"'{display_home_path(path)}' does not exist.")

    if mode == "File":
        value = file_from_path(path)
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


def _safe_name(key):
    text = str(key)
    if not text or text in (".", "..") or "/" in text or "\\" in text:
        raise ValueError(f"'{text}' is not a safe folder key.")
    return text


def _generated_name(key, suffix):
    name = _safe_name(key)
    return name if os.path.splitext(name)[1] else name + suffix


def _json_bytes(value):
    return json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8")


def _plan_export(value, target, operations, on_exists, root, taken=None):
    """Collect file writes before touching the destination."""
    if taken is None:
        taken = set()
    if isinstance(value, FileValue):
        _plan_file(value, target, operations, on_exists, root, taken)
        return
    if isinstance(value, dict):
        os.makedirs(target, exist_ok=True)
        for key, child in value.items():
            _plan_export(child, os.path.join(target, _safe_name(key)),
                         operations, on_exists, root, taken)
        return
    if isinstance(value, list):
        _plan_bytes(
            target + ("" if os.path.splitext(target)[1] else ".json"),
            _json_bytes(value), operations, on_exists, root, taken=taken)
        return
    if isinstance(value, str):
        _plan_bytes(target + ("" if os.path.splitext(target)[1] else ".txt"),
                    value.encode("utf-8"), operations, on_exists, root,
                    taken=taken)
        return
    _plan_bytes(target + ("" if os.path.splitext(target)[1] else ".json"),
                _json_bytes(value), operations, on_exists, root, taken=taken)


def _unique_target(target, taken=None):
    taken = taken or set()
    base, extension = os.path.splitext(target)
    counter = 2
    candidate = f"{base} ({counter}){extension}"
    while os.path.exists(candidate) or candidate in taken:
        counter += 1
        candidate = f"{base} ({counter}){extension}"
    return candidate


def _plan_file(value, target, operations, on_exists, root, taken):
    if os.path.isdir(target):
        name = _safe_name(os.path.basename(value.name) or "file")
        target = os.path.join(target, name)
    _plan_bytes(target, None, operations, on_exists, root, value=value,
                taken=taken)


def _plan_bytes(target, data, operations, on_exists, root, value=None,
                taken=None):
    taken = taken if taken is not None else set()
    directory = os.path.dirname(target)
    if directory and not os.path.isdir(directory):
        os.makedirs(directory, exist_ok=True)
    if os.path.exists(target) or target in taken:
        if on_exists == "Error":
            raise FileExistsError(
                f"'{display_home_path(target)}' already exists.")
        if on_exists == "Skip":
            return
        target = _unique_target(target, taken)
    taken.add(target)
    operations.append((target, data, value))


def _write_operations(operations):
    for target, data, value in operations:
        with open(target, "wb") as handle:
            if value is not None:
                with value.open() as source:
                    shutil.copyfileobj(source, handle)
            else:
                handle.write(data)


def _save(ctx):
    source = resolve_val(
        ctx.action.get("variable", ""), ctx.runtime_vars, ctx.pw,
        strict=True)
    if not isinstance(source, (FileValue, dict)):
        raise ValueError(
            "Save to Disk needs a file value or a folder dictionary.")
    target = _expanded_path(ctx, ctx.action.get("path"))
    if isinstance(source, FileValue):
        if os.path.isdir(target) or str(ctx.action.get("path") or "").endswith("/"):
            name = _safe_name(os.path.basename(source.name) or "file")
            target = os.path.join(target, name)
    else:
        os.makedirs(target, exist_ok=True)
    operations = []
    _plan_export(source, target, operations,
                 str(ctx.action.get("on_exists") or "Error"), target)
    _write_operations(operations)


SAVE_ACTION = action(SAVE_SPEC, run=_save)
LOAD_ACTION = action(LOAD_SPEC, run=_load)
