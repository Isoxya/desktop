# -*- coding: utf-8 -*-
"""The Type_Text action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR, Param, ParamType,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Type_Text", "Browser - Page Interactions",
        "Send keyboard input into input field",
        (*LOCATOR,
         Param("text", "Text to type", ParamType.TEXT,
               placeholder="Hello, or @variable")),
    )

from webstudio.actions.runtime.browser import EC, wait_for

def run(ctx):
    wait_for(ctx, EC.element_to_be_clickable).send_keys(
        str(ctx.res(ctx.action.get("text"))))

ACTION = action(SPEC, run=run)
