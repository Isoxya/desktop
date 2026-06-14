# -*- coding: utf-8 -*-
"""The Assert_Element_Exists action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
    "Assert_Element_Exists", "Browser - Extraction & Waits",
    "Check that the target element exists in the DOM and fail the action when "
    "it does not. Waits up to the project wait timeout.",
    LOCATOR,
    catalog_summary="Assert that an element exists",
    notes="Uses presence only, so a hidden element passes; combine it with "
          "Wait_for_Element_Visible when visibility matters. On timeout it "
          "raises AssertionError naming the selection method and selector, "
          "which stops the workflow unless a Catch block handles it. It stores "
          "no result and does not change the page. Use "
          "Wait_for_Element_Visible when a missing element should only pause "
          "the flow.",
)

from webstudio.actions.runtime.browser import (
    EC, TimeoutException, element_target, wait_for,
)

def run(ctx):
    try:
        wait_for(ctx, EC.presence_of_element_located)
    except TimeoutException:
        _driver, strategy, selector, _locator = element_target(ctx)
        raise AssertionError(f"Element not found ({strategy}: {selector})")

ACTION = action(SPEC, run=run)
