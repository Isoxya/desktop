# -*- coding: utf-8 -*-
"""The Wait_for_Element_Invisible action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR,
)
from webstudio.actions.registry import action

SPEC = ActionSpec("Wait_for_Element_Invisible", "Browser - Data Extraction & Waits",
               "Pause until element vanishes from viewport", LOCATOR)

from webstudio.actions.runtime.browser import EC, wait_for

def run(ctx):
    wait_for(ctx, EC.invisibility_of_element_located)

ACTION = action(SPEC, run=run)
