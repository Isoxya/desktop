# -*- coding: utf-8 -*-
"""The Wait_for_Element_Clickable action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR,
)
from webstudio.actions.registry import action

SPEC = ActionSpec("Wait_for_Element_Clickable", "Browser - Data Extraction & Waits",
               "Pause until element is interactive/clickable", LOCATOR)

from webstudio.actions.runtime.browser import EC, wait_for

def run(ctx):
    wait_for(ctx, EC.element_to_be_clickable)

ACTION = action(SPEC, run=run)
