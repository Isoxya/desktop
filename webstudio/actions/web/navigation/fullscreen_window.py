# -*- coding: utf-8 -*-
"""Legacy runtime-only Fullscreen_Window action.

Kept so projects saved with it still run; it is no longer in the catalog.
"""

from webstudio.actions.spec import (
    ActionSpec,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
    "Fullscreen_Window", "Browser - Windows & Cookies",
    "Put the browser window into fullscreen mode, hiding window decorations "
    "and using the whole display. The page viewport changes to the display size.",
    (),
    catalog_summary="Make the browser fullscreen",
    notes="Unlike Maximize_Window this uses the display's fullscreen state, so "
          "browser chrome may be hidden and the viewport may change more. "
          "Responsive layouts can reflow at the new size. Use Maximize_Window "
          "when window decorations should remain. No result is stored.",
)

from webstudio.actions.runtime.browser import require_driver

def run(ctx):
    require_driver(ctx.driver, ctx.name).fullscreen_window()

ACTION = action(SPEC, run=run, legacy=True)
