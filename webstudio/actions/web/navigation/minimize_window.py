# -*- coding: utf-8 -*-
"""Legacy runtime-only Minimize_Window action.

Kept so projects saved with it still run; it is no longer in the catalog.
"""

from webstudio.actions.spec import (
    ActionSpec,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
    "Minimize_Window", "Browser - Windows & Cookies",
    "Minimize the browser window, hiding it from the desktop while keeping "
    "the session and its tabs open.",
    (),
    catalog_summary="Minimize the browser window",
    notes="Does not close the browser or any tab. Some window managers ignore "
          "minimize requests. Screenshots taken while the window is minimized "
          "may fail or miss the page; restore it with Maximize_Window or "
          "Set_Window_Size first. No result is stored.",
)

from webstudio.actions.runtime.browser import require_driver

def run(ctx):
    require_driver(ctx.driver, ctx.name).minimize_window()

ACTION = action(SPEC, run=run, legacy=True)
