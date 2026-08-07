# -*- coding: utf-8 -*-
"""The Open_File action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, save_to,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Open_File", "Files & Folders",
        "Legacy action that reads a real file below the home folder and saves "
        "its contents.",
        (
            Param("path", "File Path", ParamType.PATH,
                  placeholder="/Documents/document.txt",
                  help="Real path rooted at the home directory, such as "
                       "/Documents/document.txt, or a @variable holding one. "
                       "/ is the home folder. Text is copied as-is; other "
                       "data is base64 encoded. In the Flatpak sandbox, use "
                       "Desktop, Documents, or Downloads."),
            save_to("Save file content into variable name",
                     accepts=(str,), default="file_content"),
        ),
        catalog_summary="Read a file from the home folder into a variable",
        notes="This is a legacy action kept for existing projects; prefer "
              "Load_from_Disk in new workflows. Path is a real path rooted at "
              "home: / means home and /Documents/x is ~/Documents/x. Text is "
              "saved as-is and binary data as base64 text. Missing paths "
              "raise FileNotFoundError and folders raise IsADirectoryError. "
              "It does not import a copy into the run. In the Flatpak sandbox, "
              "the home folder is private; Desktop, Documents, and Downloads "
              "are available.",
    )

import os

from webstudio.actions.runtime.files import read_file_content
from webstudio.actions.runtime.values import resolve_path
from webstudio.actions.runtime.vfs import home_path

def run(ctx):
    action = ctx.action
    file_path = home_path(str(resolve_path(
        action.get("path") or "", ctx.runtime_vars, ctx.pw)))
    file_path = ctx.vfs.source(ctx.vfs.runtime_read_path(file_path))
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

ACTION = action(SPEC, run=run, legacy=True)
