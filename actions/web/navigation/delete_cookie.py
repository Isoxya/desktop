# -*- coding: utf-8 -*-
"""The Delete_Cookie action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Delete_Cookie", "Browser - Navigation & Sessions",
        "Remove specific named cookie",
        (
            Param("cookie", "Cookie Name", ParamType.TEXT),
        ),
    )

from webstudio.actions.runtime.browser import require_driver

def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    driver.delete_cookie(str(ctx.res(ctx.action.get("cookie"))))

ACTION = action(SPEC, run=run)
