# -*- coding: utf-8 -*-
"""The Get_Page_Title action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, save_to,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Get_Page_Title", "Browser - Extraction & Waits",
        "Read the active page's document title and store it in a variable. "
        "This is the browser tab title, not page text or headings.",
        (save_to("Save into variable name", accepts=(str,),
                  default="page_title"),),
        catalog_summary="Read the page title into a variable",
        notes="Runs on the active tab, so switch tabs first if needed. The "
              "value is document.title as reported by the browser; the action "
              "does not wait for the title to change. Use "
              "Wait_for_Page_Title when the title must reach an expected "
              "value. The default variable is page_title and an existing "
              "variable is replaced.",
    )

from webstudio.actions.runtime.browser import require_driver

def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    destination = ctx.dest("save_to", "page_title")
    ctx.runtime_vars[destination] = driver.title
    ctx.notify()

ACTION = action(SPEC, run=run)
