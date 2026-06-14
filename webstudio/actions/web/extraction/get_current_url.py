# -*- coding: utf-8 -*-
"""The Get_Current_URL action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, save_to,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Get_Current_URL", "Browser - Extraction & Waits",
        "Read the active page's current URL and store it in a variable. Useful "
        "after navigation, redirects, or clicks.",
        (save_to("Save into variable name", accepts=(str,),
                  default="current_url"),),
        catalog_summary="Read the current URL into a variable",
        notes="Runs on the active tab and reads the URL after any pending "
              "redirect has been applied. It does not wait for the page to "
              "finish loading; follow with Wait_for_Page_to_Load or "
              "Wait_for_URL_to_Contain when needed. The default variable is "
              "current_url and an existing variable is replaced.",
    )

from webstudio.actions.runtime.browser import require_driver

def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    destination = ctx.dest("save_to", "current_url")
    ctx.runtime_vars[destination] = driver.current_url
    ctx.notify()

ACTION = action(SPEC, run=run)
