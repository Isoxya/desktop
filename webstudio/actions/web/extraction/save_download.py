# -*- coding: utf-8 -*-
"""The Save_Download action: rename a staged download file value."""

import os

from webstudio.actions.registry import action
from webstudio.actions.runtime.values import resolve_path, resolve_val
from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, save_to,
)
from webstudio.variables import FileValue


SPEC = ActionSpec(
        "Save_Download", "Browser - Extraction & Waits",
        "Rename a browser download file value or save it under another "
        "variable.",
        (
            Param("source", "Download File Variable", ParamType.VARIABLE,
                  required=True, default="@downloaded_file",
                  ref_prefix="@", placeholder="@downloaded_file",
                  accepts=(FileValue,),
                  help="The file value saved by Wait_for_Download. The "
                       "default is @downloaded_file."),
            Param("path", "File Name", ParamType.TEXT,
                  required=False, default="",
                  placeholder="report.pdf",
                  help="Optional name for the new file value. Leave empty to "
                       "keep the download's name. A path is reduced to its "
                       "final name because file values carry no folder path."),
            save_to("Save file into variable name", default="downloaded_file"),
        ),
        catalog_summary="Rename a browser download file value",
        notes="Use this after Wait_for_Download when the file needs a chosen "
              "name. The source is the file value saved by Wait_for_Download, "
              "usually @downloaded_file; the optional save_info_to dictionary "
              "is metadata only. The bytes are not copied or read; only the "
              "immutable file handle and its display name are reused. Use "
              "Save_to_Disk to copy the file to the computer.",
    )


def _source(ctx, value):
    value = resolve_val(value, ctx.runtime_vars, ctx.pw, strict=True)
    if not isinstance(value, FileValue):
        raise TypeError("Save_Download needs a variable holding a file value.")
    return value


def run(ctx):
    source = _source(ctx, ctx.action.get("source", "@downloaded_file"))
    requested = str(resolve_path(
        ctx.action.get("path") or "", ctx.runtime_vars, ctx.pw) or "").strip()
    name = source.name
    if requested:
        name = os.path.basename(requested.replace("\\", "/")) or name
    value = FileValue(name, source.blob, source.size)
    destination_name = ctx.dest("save_to", "downloaded_file")
    if destination_name:
        ctx.runtime_vars[destination_name] = value
        ctx.notify()


ACTION = action(SPEC, run=run)
