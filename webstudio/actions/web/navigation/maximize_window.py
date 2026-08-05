# -*- coding: utf-8 -*-
"""Legacy runtime-only Maximize_Window action.

Kept so projects saved with it still run; it is no longer in the catalog.
"""

from webstudio.actions.spec import (
    ActionSpec,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
    "Maximize_Window", "Browser - Windows & Cookies",
    "Maximize the browser window to fill the available screen. The page "
    "viewport grows, which can change responsive layouts.",
    (),
    catalog_summary="Maximize the browser window",
    notes="Affects the whole browser window, not one tab. The larger viewport "
          "may change responsive layout, so take a screenshot or read content "
          "after resizing. Use Set_Window_Size for exact dimensions and "
          "Fullscreen_Window to hide browser chrome. No result is stored.",
)

from webstudio.actions.runtime.browser import require_driver

def run(ctx):
    require_driver(ctx.driver, ctx.name).maximize_window()

ACTION = action(SPEC, run=run, legacy=True)
