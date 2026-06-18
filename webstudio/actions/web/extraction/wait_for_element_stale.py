# -*- coding: utf-8 -*-
"""The Wait_for_Element_Stale action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR,
)
from webstudio.actions.registry import action

SPEC = ActionSpec("Wait_for_Element_Stale", "Browser - Data Extraction & Waits",
               "Wait until element is detached from DOM", LOCATOR)

from webstudio.actions.runtime.browser import (
    EC, TimeoutException, WebDriverWait, element_target,
)

def run(ctx):
    driver, _strategy, _selector, locator = element_target(ctx)
    try:
        element = WebDriverWait(driver, 2).until(
            EC.presence_of_element_located(locator))
    except TimeoutException:
        ctx.log("[VERBOSE] Element is already gone; nothing to wait for.")
        return
    WebDriverWait(driver, ctx.timeout).until(EC.staleness_of(element))

ACTION = action(SPEC, run=run)
