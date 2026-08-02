# -*- coding: utf-8 -*-
"""The Wait_for_Condition action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, save_to,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Wait_for_Condition", "Browser - Extraction & Waits",
        "Poll a JavaScript predicate in the active page or current frame until "
        "it returns a truthy value, or fail on timeout.",
        (
            Param("condition", "JavaScript Condition", ParamType.CODE,
                  placeholder="return document.querySelector('#ready') != null;",
                  help="JavaScript evaluated in the current page or frame. It "
                       "must return a truthy value to finish. Use return "
                       "statements directly; no arguments are passed."),
            Param("interval", "Poll Interval (seconds)", ParamType.NUMBER,
                  required=False, default="0.25", placeholder="0.25",
                  help="Seconds between checks. Must be greater than zero."),
            Param("timeout", "Timeout (seconds)", ParamType.NUMBER,
                  required=False, default="10", placeholder="10",
                  help="Seconds to wait for the condition to become true. This "
                       "value is used instead of the project wait timeout."),
            save_to("Save result into variable name"),
        ),
        catalog_summary="Wait for a JavaScript condition",
        notes="Runs the predicate repeatedly in the current frame. A truthy "
              "result finishes the wait and is stored when Save result is set. "
              "A false result keeps polling until the timeout. JavaScript "
              "errors fail the action immediately. Stop cancels the wait.",
    )

from webstudio.actions.runtime.browser import (
    require_driver, wait_for_condition,
)


def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    timeout = float(ctx.res(ctx.action.get("timeout", ctx.timeout)))
    interval = float(ctx.res(ctx.action.get("interval", 0.25)))
    result = wait_for_condition(
        driver, ctx.action.get("condition", ""), timeout, interval)
    destination = ctx.dest("save_to", "")
    if destination:
        ctx.runtime_vars[destination] = result
        ctx.notify()


ACTION = action(SPEC, run=run)
