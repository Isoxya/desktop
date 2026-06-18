# -*- coding: utf-8 -*-
"""The Wait_for_Page_Title action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Wait_for_Page_Title", "Browser - Data Extraction & Waits",
        "Pause until page title includes expected text",
        (
            Param("title", "Expected Page Title", ParamType.TEXT),
        ),
    )

from webstudio.actions.runtime.browser import (
    EC, WebDriverWait, require_driver,
)

def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    WebDriverWait(driver, ctx.timeout).until(
        EC.title_contains(str(ctx.res(ctx.action.get("title")))))

ACTION = action(SPEC, run=run)
