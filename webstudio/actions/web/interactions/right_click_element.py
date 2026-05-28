# -*- coding: utf-8 -*-
"""The Right_Click_Element action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR,
)
from webstudio.actions.registry import action

SPEC = ActionSpec("Right_Click_Element", "Browser - Page Interactions",
               "Open context menu on element", LOCATOR)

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
