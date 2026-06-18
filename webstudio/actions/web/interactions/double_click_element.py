# -*- coding: utf-8 -*-
"""The Double_Click_Element action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR,
)
from webstudio.actions.registry import action

SPEC = ActionSpec("Double_Click_Element", "Browser - Page Interactions",
               "Perform double-click action", LOCATOR)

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
