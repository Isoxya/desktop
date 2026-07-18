# -*- coding: utf-8 -*-
"""The Wait_for_Element_Visible action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
    "Wait_for_Element_Visible", "Browser - Extraction & Waits",
    "Wait until the target element exists in the DOM and is visible. Uses the "
    "project wait timeout and raises an error on timeout.",
    LOCATOR,
    catalog_summary="Wait for an element to become visible",
    notes="Visibility means the element is present, displayed, and has a "
          "non-zero size; it does not need to be enabled or in the viewport. "
          "Waits up to the project wait timeout, then raises TimeoutException. "
          "Use Wait_for_Element_Clickable before clicking a control that may "
          "still be disabled, or Assert_Element_Exists when only presence "
          "matters. No result is stored.",
)

from webstudio.actions.runtime.browser import EC, wait_for

def run(ctx):
    wait_for(ctx, EC.visibility_of_element_located)

ACTION = action(SPEC, run=run)
