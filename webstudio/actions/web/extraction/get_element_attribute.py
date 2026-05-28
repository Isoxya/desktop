# -*- coding: utf-8 -*-
"""The Get_Element_Attribute action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR, Param, ParamType, save_to,
)
from webstudio.actions.constants import (
    ATTRIBUTE_SUGGESTIONS,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Get_Element_Attribute", "Browser - Data Extraction & Waits",
        "Extract HTML attribute into variable",
        (*LOCATOR,
         Param("attribute", "Attribute name", ParamType.TEXT,
               default="href", options=ATTRIBUTE_SUGGESTIONS),
         save_to("Save into variable name", accepts=(str,),
                  default="scraped_attr")),
    )

from webstudio.actions.runtime.browser import EC, wait_for

def run(ctx):
    destination = ctx.dest("save_to", "scraped_attr")
    ctx.runtime_vars[destination] = wait_for(
        ctx, EC.presence_of_element_located).get_attribute(
            ctx.action.get("attribute", "href"))
    ctx.notify()

ACTION = action(SPEC, run=run)
