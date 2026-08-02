# -*- coding: utf-8 -*-
"""The Upload_File action: its catalog entry and settings."""

import os

from webstudio.actions.spec import (
    ActionSpec, LOCATOR, Param, ParamType,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Upload_File", "Browser - Page Interactions",
        "Set the file of an <input type=file> element from a variable that "
        "holds a run or project asset path.",
        (*LOCATOR,
         Param("file", "Variable with File Path", ParamType.VARIABLE,
               accepts=(str,), ref_prefix="@",
               help="A variable that holds a file path, written as @name. "
                    "Use a vfs:/// run path from Load_from_Disk or a write "
                    "action, or a project asset path. The variable must "
                    "contain a path, not file contents.")),
        catalog_summary="Upload a file to a file input",
        notes="Waits up to the project wait timeout for the file input to be "
              "present. The input can be hidden; WebKit's file-chooser request "
              "is answered for you, so no picker dialog opens. Files must "
              "come from the run's virtual filesystem or the current "
              "project's assets. Use Load_from_Disk first to bring another "
              "file into the run. One file is set at a time; inputs that "
              "require several files are not supported. No result is stored.",
    )

from webstudio.actions.runtime.browser import upload_file, wait_for
from webstudio.actions.runtime.browser import EC
from webstudio.actions.runtime.values import resolve_path
from webstudio.actions.runtime.vfs import is_virtual

def _under(path, root):
    try:
        return os.path.commonpath([path, root]) == root
    except (TypeError, ValueError):
        return False

def _approved_source(ctx, value):
    """Resolve an upload path inside the run or project asset cache."""
    raw = str(resolve_path(value, ctx.runtime_vars, ctx.pw) or "").strip()
    if not raw:
        raise ValueError("Upload File needs a file path variable.")
    vfs = ctx.vfs
    if is_virtual(raw):
        path = vfs.local(raw)
    elif os.path.isabs(os.path.expanduser(raw)):
        path = os.path.realpath(os.path.expanduser(raw))
    else:
        path = vfs.local(raw)
    run_root = os.path.realpath(vfs.root)
    if not _under(path, run_root):
        project_root = None
        project_path = getattr(ctx.pw, "state_file_path", None)
        if project_path:
            try:
                from webstudio.project.archive import asset_root
                project_root = os.path.realpath(asset_root(project_path))
            except Exception:
                project_root = None
        if not project_root or not _under(path, project_root):
            raise ValueError(
                "Upload File can only read files from the run or the current "
                "project's assets. Use Load_from_Disk to bring this file into "
                "the run first.")
    if not os.path.isfile(path):
        raise FileNotFoundError("Upload file '%s' does not exist" % raw)
    return path

def run(ctx):
    source = _approved_source(ctx, ctx.action.get("file", ""))
    element = wait_for(ctx, EC.presence_of_element_located)
    upload_file(ctx.driver, element, source)

ACTION = action(SPEC, run=run)
