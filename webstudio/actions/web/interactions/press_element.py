# -*- coding: utf-8 -*-
"""The Press_Element action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
    "Press_Element", "Browser - Page Interactions",
    "Click the target element once with the left mouse button. Waits for the "
    "element to be clickable before clicking.",
    LOCATOR,
    catalog_summary="Click an element",
    notes="Waits up to the project wait timeout for the element to be visible "
          "and enabled. A click may navigate, submit a form, or open a menu; "
          "follow it with Wait_for_URL_to_Contain or Wait_for_Element_Visible "
          "as needed. Use Check_Box for checkboxes and Select_Dropdown_Option "
          "for select controls. No result is stored.",
)

from webstudio.actions.runtime.browser import EC, wait_for

def run(ctx):
    wait_for(ctx, EC.element_to_be_clickable).click()

ACTION = action(SPEC, run=run)
