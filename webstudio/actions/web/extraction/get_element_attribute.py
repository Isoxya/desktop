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
        "Get_Element_Attribute", "Browser - Extraction & Waits",
        "Read one HTML attribute from an element and store it in a variable. "
        "Waits for the element to be present in the DOM.",
        (*LOCATOR,
         Param("attribute", "Attribute Name", ParamType.TEXT,
               default="href", options=ATTRIBUTE_SUGGESTIONS,
               placeholder="href, data-id, aria-label",
               help="The attribute name to read, without a leading @, such as "
                    "href, src, value, or data-id. Suggestions list common "
                    "names. An @variable may hold the name."),
         save_to("Save into variable name", accepts=(str,),
                  default="scraped_attr")),
        catalog_summary="Read an element attribute into a variable",
        notes="Waits up to the project wait timeout for the element to be "
              "present, not necessarily visible. The result is the attribute "
              "string, or null when the attribute is absent; properties such "
              "as value may reflect the live control state. The default "
              "variable is scraped_attr and an existing variable is replaced.",
    )

from webstudio.actions.runtime.browser import EC, wait_for

def run(ctx):
    destination = ctx.dest("save_to", "scraped_attr")
    ctx.runtime_vars[destination] = wait_for(
        ctx, EC.presence_of_element_located).get_attribute(
            ctx.action.get("attribute", "href"))
    ctx.notify()

ACTION = action(SPEC, run=run)
