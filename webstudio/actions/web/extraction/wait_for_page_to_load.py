# -*- coding: utf-8 -*-
"""The Wait_for_Page_to_Load action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Wait_for_Page_to_Load", "Browser - Data Extraction & Waits",
        "Wait until DOM document ready state is complete",
        (
            Param("timeout", "Timeout (seconds)", ParamType.NUMBER,
                  required=False, default="10",
                  help="Empty uses the project's wait timeout."),
        ),
    )

from webstudio.actions.runtime.browser import (
    WebDriverWait, require_driver,
)

def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    timeout = float(ctx.res(ctx.action.get("timeout", ctx.timeout)))
    WebDriverWait(driver, timeout).until(
        lambda current: current.execute_script(
            "return document.readyState") == "complete")

ACTION = action(SPEC, run=run)
