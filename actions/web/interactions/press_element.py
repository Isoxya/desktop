# -*- coding: utf-8 -*-
"""The Press_Element action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR,
)
from webstudio.actions.registry import action

SPEC = ActionSpec("Press_Element", "Browser - Page Interactions",
               "Click element matching selector", LOCATOR)

from webstudio.actions.runtime.browser import EC, wait_for

def run(ctx):
    wait_for(ctx, EC.element_to_be_clickable).click()

ACTION = action(SPEC, run=run)
