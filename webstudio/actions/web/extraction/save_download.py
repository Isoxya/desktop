# -*- coding: utf-8 -*-
"""The Save_Download action: copy a staged download to a chosen run path."""

import os
import shutil

from webstudio.actions.registry import action
from webstudio.actions.runtime.values import resolve_path
from webstudio.actions.runtime.vfs import is_virtual, virtual_join
from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, save_to,
)


def _source_path(ctx, value):
    resolved = resolve_path(value, ctx.runtime_vars, ctx.pw)
    if isinstance(resolved, dict):
        resolved = resolved.get("path") or ""
    text = str(resolved or "").strip()
    if not text:
        raise ValueError("Save_Download needs a download path or variable.")
    if is_virtual(text):
        return ctx.vfs.local(text), ctx.vfs.virtualize(text)
    return ctx.vfs.source(text), ctx.vfs.virtualize(text)


SPEC = ActionSpec(
        "Save_Download", "Browser - Extraction & Waits",
        "Copy a staged browser download to another path inside the run.",
        (
            Param("source", "Download Path or Variable", ParamType.TEXT,
                  required=True, default="@downloaded_file",
                  placeholder="@downloaded_file or vfs:///downloads/report.pdf",
                  help="The path saved by Wait_for_Download, or a dictionary "
                       "it returned. The default is @downloaded_file."),
            Param("path", "Save To", ParamType.PATH,
                  required=False, default="",
                  placeholder="reports/report.pdf or @folder",
                  help="Destination run file or folder. Leave empty to keep "
                       "the staged path. A folder keeps the original "
                       "filename, with a numeric suffix if it already exists."),
            save_to("Save Path into Variable Name", default="downloaded_file"),
        ),
        catalog_summary="Save a browser download to a run path",
        notes="Use this after Wait_for_Download when the file needs a chosen "
              "run folder or filename. The source can be the default "
              "@downloaded_file path or the dictionary saved by "
              "save_info_to. The file stays inside the run; use Save_to_Disk "
              "to copy it to the user's home folder.",
    )


def run(ctx):
    source_local, source_virtual = _source_path(
        ctx, ctx.action.get("source", "@downloaded_file"))
    if not os.path.exists(source_local):
        raise FileNotFoundError("Downloaded file does not exist: %s" % source_virtual)

    target = resolve_path(
        ctx.action.get("path", "") or "", ctx.runtime_vars, ctx.pw)
    if not str(target or "").strip():
        destination_virtual = source_virtual
    else:
        folder = ctx.vfs.runtime_path(target)
        name = os.path.basename(source_local)
        folder_hint = str(target).rstrip().endswith(("/", os.sep))
        if folder_hint or ctx.vfs.isdir(folder):
            os.makedirs(ctx.vfs.local(folder), exist_ok=True)
            candidate = virtual_join(folder, name)
            stem, suffix = os.path.splitext(name)
            counter = 2
            while ctx.vfs.exists(candidate) and candidate != source_virtual:
                candidate = virtual_join(
                    folder, "%s (%d)%s" % (stem, counter, suffix))
                counter += 1
            destination_virtual = candidate
        else:
            destination_virtual = folder

    destination_local = ctx.vfs.local(destination_virtual)
    if os.path.realpath(source_local) != os.path.realpath(destination_local):
        os.makedirs(os.path.dirname(destination_local), exist_ok=True)
        shutil.move(source_local, destination_local)
    destination_name = ctx.dest("save_to", "downloaded_file")
    if destination_name:
        ctx.runtime_vars[destination_name] = ctx.vfs.virtualize(
            destination_virtual)
        ctx.notify()


ACTION = action(SPEC, run=run)
