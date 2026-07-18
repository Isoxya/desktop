# -*- coding: utf-8 -*-
"""The Wait_for_Element_Clickable action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
    "Wait_for_Element_Clickable", "Browser - Extraction & Waits",
    "Wait until the target element is visible, enabled, and ready to receive a "
    "click. Uses the project wait timeout.",
    LOCATOR,
    catalog_summary="Wait for an element to become clickable",
    notes="Checks that the element is displayed and enabled; it does not "
          "test whether another element covers it, so a covered element may "
          "still be reported clickable. It waits up to the project wait "
          "timeout and raises TimeoutException on failure. Use it before "
          "Press_Element or another pointer action when a page loads slowly. "
          "No result is stored.",
)

from webstudio.actions.runtime.browser import EC, wait_for

def run(ctx):
    wait_for(ctx, EC.element_to_be_clickable)

ACTION = action(SPEC, run=run)
