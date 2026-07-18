# -*- coding: utf-8 -*-
"""The Check_Box action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
    "Check_Box", "Browser - Page Interactions",
    "Check a checkbox or select a radio button unless it is already selected. "
    "The click is skipped when the element already reports selected.",
    LOCATOR,
    catalog_summary="Check a checkbox or radio button",
    notes="Waits up to the project wait timeout for the element to be "
          "clickable. It checks the element's selected state first and clicks "
          "only when it is not selected, so a checked box is left unchanged. "
          "Target the actual input element, not its label. A native <select> "
          "needs Select_Dropdown_Option instead. No result is stored.",
)

from webstudio.actions.runtime.browser import EC, wait_for

def run(ctx):
    element = wait_for(ctx, EC.element_to_be_clickable)
    if not element.is_selected():
        element.click()

ACTION = action(SPEC, run=run)
