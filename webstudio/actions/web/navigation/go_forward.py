# -*- coding: utf-8 -*-
"""The Go_Forward action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
    "Go_Forward", "Browser - Navigation & Tabs",
    "Go forward one entry in the active tab's browser history. Does nothing "
    "when there is no later entry.",
    (),
    catalog_summary="Go forward in browser history",
    notes="Runs only in the active tab and only moves to an entry that was "
          "previously visited and left by Go_Back. The page is loaded from the "
          "browser cache when possible, and moving forward resets any frame "
          "context. Follow with Wait_for_URL_to_Contain or "
          "Wait_for_Page_to_Load when the page changes asynchronously. "
          "No result is stored.",
)

from webstudio.actions.runtime.browser import require_driver

def run(ctx):
    require_driver(ctx.driver, ctx.name).forward()

ACTION = action(SPEC, run=run)
