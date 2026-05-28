# -*- coding: utf-8 -*-
"""The Wait_for_URL_to_Contain action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Wait_for_URL_to_Contain", "Browser - Data Extraction & Waits",
        "Pause until URL includes expected text",
        (
            Param("url_part", "Expected URL substring", ParamType.TEXT),
        ),
    )

from webstudio.actions.runtime.browser import (
    EC, WebDriverWait, require_driver,
)

def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    WebDriverWait(driver, ctx.timeout).until(
        EC.url_contains(str(ctx.res(ctx.action.get("url_part")))))

ACTION = action(SPEC, run=run)
