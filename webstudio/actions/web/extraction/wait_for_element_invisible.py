# -*- coding: utf-8 -*-
"""The Wait_for_Element_Invisible action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
    "Wait_for_Element_Invisible", "Browser - Extraction & Waits",
    "Wait until no matching element is visible. Succeeds immediately when the "
    "element is absent, hidden, or has zero size.",
    LOCATOR,
    catalog_summary="Wait for an element to disappear",
    notes="This is not a strict was-present-then-vanished check: an element "
          "that never existed also satisfies it. It waits up to the project "
          "wait timeout and raises TimeoutException if a matching element stays "
          "visible. Use Wait_for_Element_Stale when the element must be "
          "detached from the DOM specifically. No result is stored.",
)

from webstudio.actions.runtime.browser import EC, wait_for

def run(ctx):
    wait_for(ctx, EC.invisibility_of_element_located)

ACTION = action(SPEC, run=run)
