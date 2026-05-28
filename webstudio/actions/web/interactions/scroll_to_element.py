# -*- coding: utf-8 -*-
"""The Scroll_to_Element action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR,
)
from webstudio.actions.registry import action

SPEC = ActionSpec("Scroll_to_Element", "Browser - Page Interactions",
               "Smoothly scroll element into view", LOCATOR)

from webstudio.actions.runtime.browser import EC, wait_for

def run(ctx):
    element = wait_for(ctx, EC.presence_of_element_located)
    ctx.driver.execute_script(
        "arguments[0].scrollIntoView({behavior: 'smooth', block: 'center'});",
        element)

ACTION = action(SPEC, run=run)
