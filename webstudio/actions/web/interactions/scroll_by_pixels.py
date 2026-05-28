# -*- coding: utf-8 -*-
"""The Scroll_by_Pixels action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Scroll_by_Pixels", "Browser - Page Interactions",
        "Scroll viewport by X, Y pixel offsets",
        (
            Param("offset", "Scroll Amount X, Y", ParamType.COORDINATES,
                  placeholder="0, 500"),
        ),
    )

from webstudio.actions.runtime.browser import parse_pair, require_driver

def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    x, y = parse_pair(ctx.res(ctx.action.get("offset")))
    driver.execute_script(
        "window.scrollBy(arguments[0], arguments[1]);", x, y)

ACTION = action(SPEC, run=run)
