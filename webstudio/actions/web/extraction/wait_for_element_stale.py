# -*- coding: utf-8 -*-
"""The Wait_for_Element_Stale action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
    "Wait_for_Element_Stale", "Browser - Extraction & Waits",
    "Wait until a previously present element is detached or replaced in the "
    "DOM. If no matching element appears within 2 seconds, the action returns "
    "without error.",
    LOCATOR,
    catalog_summary="Wait for an element to become stale",
    notes="First waits up to 2 seconds for the element to be present; if it "
          "never appears, the action succeeds immediately. Otherwise it waits "
          "up to the project wait timeout for the element to become stale and "
          "raises TimeoutException if it stays attached. Use "
          "Wait_for_Element_Invisible when hidden-but-present also counts. "
          "No result is stored.",
)

from webstudio.actions.runtime.browser import (
    EC, TimeoutException, WebDriverWait, element_target,
)

def run(ctx):
    driver, _strategy, _selector, locator = element_target(ctx)
    try:
        element = WebDriverWait(driver, 2).until(
            EC.presence_of_element_located(locator))
    except TimeoutException:
        return
    WebDriverWait(driver, ctx.timeout).until(EC.staleness_of(element))

ACTION = action(SPEC, run=run)
