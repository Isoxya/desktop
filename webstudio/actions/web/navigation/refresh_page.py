# -*- coding: utf-8 -*-
"""The Refresh_Page action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
    "Refresh_Page", "Browser - Navigation & Tabs",
    "Reload the current page in the active tab, discarding in-page JavaScript "
    "state. Re-requests the document and waits for the new load to finish.",
    (),
    catalog_summary="Reload the active page",
    notes="Refreshing resets any frame context and reruns page scripts, so "
          "values stored only in the page are lost. A refresh after a form "
          "submission may make the browser ask to resubmit the form; handle "
          "that dialog with Accept_Alert. Follow with Wait_for_Page_to_Load or "
          "Wait_for_Element_Visible when content loads asynchronously. "
          "No result is stored.",
)

from webstudio.actions.runtime.browser import require_driver

def run(ctx):
    require_driver(ctx.driver, ctx.name).refresh()

ACTION = action(SPEC, run=run)
