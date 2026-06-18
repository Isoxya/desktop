# -*- coding: utf-8 -*-
"""The Execute_JavaScript action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Execute_JavaScript", "Browser - Data Extraction & Waits",
        "Run raw JS code snippet",
        (
            Param("code", "JavaScript Code", ParamType.CODE,
                  placeholder="return document.title;"),
        ),
        notes="The result is logged, not stored in a variable.",
    )

from webstudio.actions.runtime.browser import require_driver

def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    result = driver.execute_script(ctx.action.get("code", ""))
    ctx.log(f"[VERBOSE] JS execution result: {result}")

ACTION = action(SPEC, run=run)
