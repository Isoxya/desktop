# -*- coding: utf-8 -*-
"""The Set_Window_Size action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Set_Window_Size", "Browser - Navigation & Sessions",
        "Resize browser window dimensions (Width, Height)",
        (
            Param("size", "Window Width, Height", ParamType.COORDINATES,
                  placeholder="1280, 800"),
        ),
    )

from webstudio.actions.runtime.browser import parse_pair, require_driver

def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    width, height = parse_pair(ctx.res(ctx.action.get("size")))
    driver.set_window_size(int(width), int(height))

ACTION = action(SPEC, run=run)
