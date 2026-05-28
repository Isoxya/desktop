# -*- coding: utf-8 -*-
"""The Get_Page_Title action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, save_to,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Get_Page_Title", "Browser - Data Extraction & Waits",
        "Capture current page title metadata",
        (save_to("Save into variable name", accepts=(str,),
                  default="page_title"),),
    )

from webstudio.actions.runtime.browser import require_driver

def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    destination = ctx.dest("save_to", "page_title")
    ctx.runtime_vars[destination] = driver.title
    ctx.notify()

ACTION = action(SPEC, run=run)
