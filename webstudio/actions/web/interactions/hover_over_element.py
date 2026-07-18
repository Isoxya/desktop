# -*- coding: utf-8 -*-
"""The Hover_Over_Element action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
    "Hover_Over_Element", "Browser - Page Interactions",
    "Move the mouse pointer over the target element, triggering hover styles "
    "and mouseenter events. Waits for the element to be visible first.",
    LOCATOR,
    catalog_summary="Hover over an element",
    notes="Waits up to the project wait timeout for visibility, but does not "
          "require the element to be enabled. Hover state lasts only while the "
          "pointer stays there; a later click or scroll moves it away and may "
          "close the menu. Use Press_Element to click a revealed item. "
          "No result is stored.",
)

from webstudio.actions.runtime.browser import (
    EC, ActionChains, wait_for,
)

def run(ctx):
    driver = ctx.driver
    element = wait_for(ctx, EC.visibility_of_element_located)
    if getattr(driver, "IS_BUILTIN", False):
        driver.move_to(element)
    else:
        ActionChains(driver).move_to_element(element).perform()

ACTION = action(SPEC, run=run)
