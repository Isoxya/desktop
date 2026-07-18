# -*- coding: utf-8 -*-
"""The Double_Click_Element action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
    "Double_Click_Element", "Browser - Page Interactions",
    "Double-click the target element with the left mouse button, for example "
    "to open a row or select a word. Waits for the element to be clickable first.",
    LOCATOR,
    catalog_summary="Double-click an element",
    notes="Waits up to the project wait timeout for visibility and enabled "
          "state. A double-click also selects text and fires two click events, "
          "so avoid it on controls that need only one. Use Press_Element for a "
          "single click. No result is stored.",
)

from webstudio.actions.runtime.browser import (
    EC, ActionChains, wait_for,
)

def run(ctx):
    driver = ctx.driver
    element = wait_for(ctx, EC.element_to_be_clickable)
    if getattr(driver, "IS_BUILTIN", False):
        driver.double_click(element)
    else:
        ActionChains(driver).double_click(element).perform()

ACTION = action(SPEC, run=run)
