# -*- coding: utf-8 -*-
"""The Dismiss_Alert action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
    "Dismiss_Alert", "Browser - Extraction & Waits",
    "Wait for a JavaScript dialog such as alert, confirm, or prompt, then "
    "dismiss it by pressing Cancel. Uses the project wait timeout.",
    (),
    catalog_summary="Dismiss a JavaScript dialog",
    notes="An open dialog blocks page JavaScript, so handle it before other "
          "page actions. Dismissing a confirm returns false to the page, and "
          "cancelling a prompt returns null. It waits up to the project wait "
          "timeout and raises TimeoutException if no dialog opens. Use "
          "Accept_Alert to press OK instead.",
)

from webstudio.actions.runtime.browser import (
    require_driver, wait_for_alert,
)

def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    wait_for_alert(driver, ctx.timeout).dismiss()

ACTION = action(SPEC, run=run)
