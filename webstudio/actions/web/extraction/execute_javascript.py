# -*- coding: utf-8 -*-
"""The Execute_JavaScript action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Execute_JavaScript", "Browser - Extraction & Waits",
        "Run a JavaScript snippet in the active page or current frame. The "
        "snippet can change the page, but its return value is discarded.",
        (
            Param("code", "JavaScript Code", ParamType.CODE,
                  placeholder="return document.title;",
                  help="JavaScript to run in the current page or frame. Write "
                       "statements directly; use return when the snippet should "
                       "produce a value. No arguments are passed, and the "
                       "return value is discarded. Errors abort the action."),
        ),
        catalog_summary="Run JavaScript in the page",
        notes="Use this for page changes that no built-in action covers, such "
              "as dispatching events or setting up test data. It runs in the "
              "current frame; call Switch_to_Frame first for iframe content. "
              "The return value is not stored, so read data with "
              "Get_Element_Text or Get_Element_Attribute instead. JavaScript "
              "errors fail the action, and the snippet runs synchronously.",
    )

from webstudio.actions.runtime.browser import require_driver

def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    driver.execute_script(ctx.action.get("code", ""))

ACTION = action(SPEC, run=run)
