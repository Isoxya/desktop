# -*- coding: utf-8 -*-
"""The Check_Box action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR,
)
from webstudio.actions.registry import action

SPEC = ActionSpec("Check_Box", "Browser - Page Interactions",
               "Check a checkbox or select a radio element (skipped if already selected)",
               LOCATOR,
               notes="A <select> is handled through Select_Dropdown_Option.")

from webstudio.actions.runtime.browser import EC, wait_for

def run(ctx):
    element = wait_for(ctx, EC.element_to_be_clickable)
    if not element.is_selected():
        element.click()

ACTION = action(SPEC, run=run)
