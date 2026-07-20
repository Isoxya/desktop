# -*- coding: utf-8 -*-
"""The Right_Click_Element action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
    "Right_Click_Element", "Browser - Page Interactions",
    "Right-click the target element to send a context-menu event. The page may "
    "show its own menu, or the browser may show its native menu.",
    LOCATOR,
    catalog_summary="Right-click an element",
    notes="Waits up to the project wait timeout for the element to be "
          "clickable. The page receives a contextmenu event; a native browser "
          "menu is outside the page, and a following click may dismiss a page "
          "menu. Use Press_Element for a normal left click. No result is stored.",
)

from webstudio.actions.runtime.browser import (
    EC, ActionChains, wait_for,
)

def run(ctx):
    driver = ctx.driver
    element = wait_for(ctx, EC.element_to_be_clickable)
    if getattr(driver, "IS_BUILTIN", False):
        driver.context_click(element)
    else:
        ActionChains(driver).context_click(element).perform()

ACTION = action(SPEC, run=run)
