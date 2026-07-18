# -*- coding: utf-8 -*-
"""The Wait_for_Page_to_Load action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Wait_for_Page_to_Load", "Browser - Extraction & Waits",
        "Wait until the active page reports document.readyState as complete. "
        "Does not wait for late network requests, images, or JavaScript "
        "rendering after that point.",
        (
            Param("timeout", "Timeout (seconds)", ParamType.NUMBER,
                  required=False, default="10", placeholder="10",
                  help="Seconds to wait for readyState to become complete. New "
                       "actions start at 10. Must be a positive number; this "
                       "value is used instead of the project wait timeout."),
        ),
        catalog_summary="Wait for the page to finish loading",
        notes="Checks document.readyState only, so it can return before images, "
              "fonts, frames, or JavaScript-rendered content finish. Use "
              "Wait_for_Element_Visible or Wait_for_URL_to_Contain for those "
              "conditions. Raises a timeout error if the state does not reach "
              "complete in the given seconds. No result is stored.",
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
