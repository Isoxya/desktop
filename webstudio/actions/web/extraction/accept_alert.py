# -*- coding: utf-8 -*-
"""The Accept_Alert action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
    "Accept_Alert", "Browser - Extraction & Waits",
    "Wait for a JavaScript dialog such as alert, confirm, or prompt, then "
    "accept it by pressing OK. Uses the project wait timeout.",
    (),
    catalog_summary="Accept a JavaScript dialog",
    notes="An open dialog blocks page JavaScript, so handle it before other "
          "page actions. Accepting a confirm returns true to the page; "
          "accepting a prompt keeps its current text, and the prompt text is "
          "not stored. It waits up to the project wait timeout and raises "
          "TimeoutException if no dialog opens. Use Dismiss_Alert to press "
          "Cancel instead.",
)

from webstudio.actions.runtime.browser import (
    require_driver, wait_for_alert,
)

def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    wait_for_alert(driver, ctx.timeout).accept()

ACTION = action(SPEC, run=run)
