# -*- coding: utf-8 -*-
"""The Open_File action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, save_to,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Open_File", "Variables & Data Handling",
        "Read a file into a variable (text as-is, other data as base64)",
        (
            Param("path", "File Path", ParamType.PATH,
                  placeholder="/home/user/document.txt",
                  help="The file to read. Use @variable for a path stored "
                       "in a variable. Text is copied as-is; other data is "
                       "base64 encoded."),
            save_to("Save file content into variable name",
                     accepts=(str,), default="file_content"),
        ),
    )

import os

from webstudio.actions.runtime.files import read_file_content
from webstudio.actions.runtime.values import resolve_path

def run(ctx):
    action = ctx.action
    file_path = os.path.expanduser(str(resolve_path(
        action.get("path") or "", ctx.runtime_vars, ctx.pw)))
    if not file_path:
        raise ValueError("Open File needs a file path.")
    if os.path.isdir(file_path):
        raise IsADirectoryError(f"'{file_path}' is a directory, not a file")
    if not os.path.isfile(file_path):
        raise FileNotFoundError(f"File '{file_path}' does not exist")
    content, is_text = read_file_content(file_path)
    destination = ctx.dest("save_to", "file_content")
    ctx.runtime_vars[destination] = content
    ctx.notify()
    ctx.log(
        f"[VERBOSE] Read {'text' if is_text else 'base64'} "
        f"file {file_path} -> @{destination} "
        f"({len(content)} characters)")

ACTION = action(SPEC, run=run)
