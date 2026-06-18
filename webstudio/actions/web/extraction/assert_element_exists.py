# -*- coding: utf-8 -*-
"""The Assert_Element_Exists action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR,
)
from webstudio.actions.registry import action

SPEC = ActionSpec("Assert_Element_Exists", "Browser - Data Extraction & Waits",
               "Validate element presence condition", LOCATOR)

from webstudio.actions.runtime.browser import (
    EC, TimeoutException, element_target, wait_for,
)

def run(ctx):
    try:
        wait_for(ctx, EC.presence_of_element_located)
    except TimeoutException:
        _driver, strategy, selector, _locator = element_target(ctx)
        raise AssertionError(f"Element not found ({strategy}: {selector})")

ACTION = action(SPEC, run=run)
