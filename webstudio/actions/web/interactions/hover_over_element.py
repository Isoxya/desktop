# -*- coding: utf-8 -*-
"""The Hover_Over_Element action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR,
)
from webstudio.actions.registry import action

SPEC = ActionSpec("Hover_Over_Element", "Browser - Page Interactions",
               "Simulate mouse hover", LOCATOR)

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
