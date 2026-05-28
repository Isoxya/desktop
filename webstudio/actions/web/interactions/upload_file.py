# -*- coding: utf-8 -*-
"""The Upload_File action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR, Param, ParamType,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Upload_File", "Browser - Page Interactions",
        "Send local file path to file input",
        (*LOCATOR,
         Param("file", "File Variable", ParamType.VARIABLE, accepts=(str,),
               ref_prefix="@")),
    )

from webstudio.actions.runtime.browser import EC, wait_for
from webstudio.actions.runtime.values import resolve_path

def run(ctx):
    wait_for(ctx, EC.presence_of_element_located).send_keys(
        str(resolve_path(
            ctx.action.get("file", ""), ctx.runtime_vars, ctx.pw)))

ACTION = action(SPEC, run=run)
