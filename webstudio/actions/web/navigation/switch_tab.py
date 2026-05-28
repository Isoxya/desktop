# -*- coding: utf-8 -*-
"""The Switch_Tab action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Switch_Tab", "Browser - Navigation & Sessions",
        "Switch focus to target window tab index",
        (
            Param("index", "Target Tab Index", ParamType.INTEGER,
                  default="0"),
        ),
    )

from webstudio.actions.runtime.browser import require_driver

def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    index = ctx.to_int(ctx.res(ctx.action.get("index", "0")))
    handles = driver.window_handles
    if not -len(handles) <= index < len(handles):
        raise IndexError(
            f"Tab index {index} out of range ({len(handles)} tabs open)")
    driver.switch_to.window(handles[index])

ACTION = action(SPEC, run=run)
