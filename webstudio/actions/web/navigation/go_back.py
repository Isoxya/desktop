# -*- coding: utf-8 -*-
"""The Go_Back action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
    "Go_Back", "Browser - Navigation & Tabs",
    "Go back one entry in the active tab's browser history. Does nothing when "
    "there is no earlier entry.",
    (),
    catalog_summary="Go back in browser history",
    notes="Runs only in the active tab; switch tabs first with Switch_Tab if "
          "needed. The previous page is loaded from the browser cache when "
          "possible, and returning resets any frame context and may restore "
          "old form values. Follow with Wait_for_URL_to_Contain or "
          "Wait_for_Page_to_Load when the page changes asynchronously. "
          "No result is stored.",
)

from webstudio.actions.runtime.browser import require_driver

def run(ctx):
    require_driver(ctx.driver, ctx.name).back()

ACTION = action(SPEC, run=run)
