# -*- coding: utf-8 -*-
"""The Get_Element_Text action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR, save_to,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Get_Element_Text", "Browser - Data Extraction & Waits",
        "Extract element text into variable",
        (*LOCATOR, save_to("Save into variable name", accepts=(str,),
                            default="scraped_text")),
    )

from webstudio.actions.runtime.browser import EC, wait_for

def run(ctx):
    destination = ctx.dest("save_to", "scraped_text")
    ctx.runtime_vars[destination] = wait_for(
        ctx, EC.presence_of_element_located).text
    ctx.notify()

ACTION = action(SPEC, run=run)
