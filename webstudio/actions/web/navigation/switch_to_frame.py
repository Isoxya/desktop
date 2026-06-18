# -*- coding: utf-8 -*-
"""The Switch_to_Frame action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Switch_to_Frame", "Browser - Navigation & Sessions",
        "Target embedded iframe context",
        (
            Param("frame", "Frame Name / ID / Index", ParamType.TEXT,
                  placeholder="0, checkout-frame, or @variable"),
        ),
    )

import re

from webstudio.actions.runtime.browser import require_driver

def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    target = ctx.res(ctx.action.get("frame"))
    if isinstance(target, str) and re.fullmatch(r"-?\d+", target.strip()):
        target = int(target.strip())
    driver.switch_to.frame(target)

ACTION = action(SPEC, run=run)
