# -*- coding: utf-8 -*-
"""The Delete_All_Cookies action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
    "Delete_All_Cookies", "Browser - Windows & Cookies",
    "Delete all cookies visible to the current browser session. Site data "
    "such as localStorage, IndexedDB, and cached files is left unchanged.",
    (),
    catalog_summary="Delete all browser cookies",
    notes="Clears cookies for the browser session, so logged-in sessions end. "
          "It does not clear localStorage, IndexedDB, cached files, or HTTP "
          "authentication state. Use Delete_Cookie to remove one named "
          "cookie. No result is stored.",
)

from webstudio.actions.runtime.browser import require_driver

def run(ctx):
    require_driver(ctx.driver, ctx.name).delete_all_cookies()

ACTION = action(SPEC, run=run)
