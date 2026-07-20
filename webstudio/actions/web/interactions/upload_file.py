# -*- coding: utf-8 -*-
"""The Upload_File action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR, Param, ParamType,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Upload_File", "Browser - Page Interactions",
        "Set the file of an <input type=file> element from a variable that "
        "holds a file path. Requires an external browser because the built-in "
        "browser rejects file inputs.",
        (*LOCATOR,
         Param("file", "Variable with File Path", ParamType.VARIABLE,
               accepts=(str,), ref_prefix="@",
               help="A variable that holds the file path, written as @name. "
                    "The variable must contain a path, not file contents. A "
                    "run path may need Save_to_Disk first so the browser can "
                    "read it.")),
        catalog_summary="Upload a file to a file input",
        notes="Waits up to the project wait timeout for the file input to be "
              "present. The input can be hidden; the action sets its path "
              "directly instead of opening a file picker. The built-in browser "
              "cannot upload files, so choose an external browser in Settings. "
              "No result is stored.",
    )

from webstudio.actions.runtime.browser import EC, wait_for
from webstudio.actions.runtime.values import resolve_path

def run(ctx):
    wait_for(ctx, EC.presence_of_element_located).send_keys(
        str(resolve_path(
            ctx.action.get("file", ""), ctx.runtime_vars, ctx.pw)))

ACTION = action(SPEC, run=run)
