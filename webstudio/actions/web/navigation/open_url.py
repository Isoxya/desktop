# -*- coding: utf-8 -*-
"""The Open_URL action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Open_URL", "Browser - Navigation & Sessions",
        "Navigate browser to target website URL",
        (
            Param("url", "Target URL", ParamType.TEXT,
                  placeholder="https://example.com"),
        ),
    )

from webstudio.actions.runtime.browser import start_driver

def run(ctx):
    url = ctx.res(ctx.action.get("url", ""))
    ctx.driver = start_driver(ctx.pw, ctx.driver)
    ctx.driver.get(str(url))
    ctx.log(f"[VERBOSE] Opened URL: {url}")

ACTION = action(SPEC, run=run)
