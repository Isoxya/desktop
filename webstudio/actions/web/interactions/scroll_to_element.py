# -*- coding: utf-8 -*-
"""The Scroll_to_Element action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
    "Scroll_to_Element", "Browser - Page Interactions",
    "Smoothly scroll the page until the target element is centered in the "
    "viewport. Waits for the element to be present before scrolling.",
    LOCATOR,
    catalog_summary="Scroll an element into view",
    notes="Waits up to the project wait timeout for the element to be "
          "present, not necessarily visible. The scroll uses smooth behavior, "
          "so it animates and may still be moving when the next action starts; "
          "add a short Wait before clicking or taking a screenshot. Use "
          "Scroll_by_Pixels for exact offsets. No result is stored.",
)

from webstudio.actions.runtime.browser import EC, wait_for

def run(ctx):
    element = wait_for(ctx, EC.presence_of_element_located)
    ctx.driver.execute_script(
        "arguments[0].scrollIntoView({behavior: 'smooth', block: 'center'});",
        element)

ACTION = action(SPEC, run=run)
