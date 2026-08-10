# -*- coding: utf-8 -*-
"""The Upload_File action: its catalog entry and settings."""

import os

from webstudio.actions.spec import (
    ActionSpec, LOCATOR, Param, ParamType,
)
from webstudio.actions.registry import action
from webstudio.variables import FileValue


SPEC = ActionSpec(
        "Upload_File", "Browser - Page Interactions",
        "Set the file of an <input type=file> element from a file value.",
        (*LOCATOR,
         Param("file", "File Variable", ParamType.VARIABLE,
               accepts=(FileValue,), ref_prefix="@",
               help="A variable that holds a file value, written as @name. "
                    "Use Load_from_Disk to bring a file into the project, or "
                    "a browser action that produces a file value. The "
                    "variable must hold the file itself, not a path.")),
        catalog_summary="Upload a file value to a file input",
        notes="Waits up to the project wait timeout for the file input to be "
              "present. The input can be hidden; WebKit's file-chooser request "
              "is answered for you, so no picker dialog opens. One file is "
              "set at a time; inputs that require several files are not "
              "supported. The file bytes are staged in the run's private "
              "scratch area only for the duration of the browser call and are "
              "cleaned up with the run. No result is stored.",
    )

from webstudio.actions.runtime.browser import upload_file, wait_for
from webstudio.actions.runtime.browser import EC
from webstudio.actions.runtime.values import resolve_path
from webstudio.actions.runtime.vfs import virtual_join


def _stage_file(ctx, value):
    """Write one file value into the run scratch tree for WebKit."""
    data = value.read_bytes()
    virtual = virtual_join(
        "__uploads__", value.blob_id or "file", value.name)
    ctx.vfs.write_bytes(virtual, data)
    path = ctx.vfs.local(virtual)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Could not stage '{value.name}' for upload.")
    return path


def _source(ctx, value):
    value = resolve_path(value, ctx.runtime_vars, ctx.pw)
    if isinstance(value, FileValue):
        return _stage_file(ctx, value)
    raise TypeError(
        "Upload File needs a variable holding a file value. Use "
        "Load_from_Disk to import the file first.")


def run(ctx):
    source = _source(ctx, ctx.action.get("file", ""))
    element = wait_for(ctx, EC.presence_of_element_located)
    upload_file(ctx.driver, element, source)

ACTION = action(SPEC, run=run)
