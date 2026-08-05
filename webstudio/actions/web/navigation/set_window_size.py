# -*- coding: utf-8 -*-
"""Legacy runtime-only Set_Window_Size action.

Kept so projects saved with it still run; it is no longer in the catalog.
"""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Set_Window_Size", "Browser - Windows & Cookies",
        "Resize the browser window to a width and height in pixels. The page "
        "viewport changes to fit the new window size.",
        (
            Param("size", "Window Width, Height", ParamType.COORDINATES,
                  placeholder="1280, 800",
                  help="Two positive numbers in pixels, written as width, "
                       "height. A comma, x, or space may separate them "
                       "(1280, 800 or 1280x800). An @variable holding a pair "
                       "is also accepted."),
        ),
        catalog_summary="Set the window width and height",
        notes="Values are pixels for the outer browser window, not the inner "
              "viewport. The browser or window manager may adjust the request "
              "to fit the screen. Use Maximize_Window or Fullscreen_Window "
              "when exact dimensions are not required. No result is stored.",
    )

from webstudio.actions.runtime.browser import parse_pair, require_driver

def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    width, height = parse_pair(ctx.res(ctx.action.get("size")))
    driver.set_window_size(int(width), int(height))

ACTION = action(SPEC, run=run, legacy=True)
