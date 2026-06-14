# -*- coding: utf-8 -*-
"""The Execute_JavaScript action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, save_to,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Execute_JavaScript", "Browser - Extraction & Waits",
        "Run a synchronous JavaScript snippet in the active page or current "
        "frame and optionally store its return value in a variable.",
        (
            Param("code", "JavaScript Code", ParamType.CODE,
                  placeholder="return document.title;",
                  help="JavaScript to run in the current page or frame. Write "
                       "statements directly; use return to produce a value. "
                       "No arguments are passed. Element, array, object and "
                       "primitive results can be saved."),
            save_to("Save result into variable name"),
        ),
        catalog_summary="Run JavaScript in the page",
        notes="Use this for page changes that no built-in action covers, such "
              "as dispatching events or setting up test data. It runs in the "
              "current frame; call Switch_to_Frame first for iframe content. "
              "The return value is saved when Save result is set, otherwise it "
              "is discarded. JavaScript errors fail the action, and the "
              "snippet runs synchronously. Use Execute_Async_JavaScript when "
              "the page must await a promise.",
    )

from webstudio.actions.runtime.browser import (
    execute_async_script, require_driver,
)

def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    result = driver.execute_script(ctx.action.get("code", ""))
    destination = ctx.dest("save_to", "")
    if destination:
        ctx.runtime_vars[destination] = result
        ctx.notify()

ACTION = action(SPEC, run=run)

ASYNC_SPEC = ActionSpec(
        "Execute_Async_JavaScript", "Browser - Extraction & Waits",
        "Run asynchronous JavaScript in the active page or current frame, "
        "await its promise or callback, and optionally save the result.",
        (
            Param("code", "Async JavaScript Code", ParamType.CODE,
                  placeholder="return await fetch('/api').then(r => r.json());",
                  help="JavaScript to run in the current page or frame. Return "
                       "a value or promise, or call the callback passed as the "
                       "last argument. The action waits up to the project wait "
                       "timeout; a rejection or JavaScript error fails it."),
            save_to("Save result into variable name"),
        ),
        catalog_summary="Run asynchronous JavaScript in the page",
        notes="The snippet runs in the current frame and may use await. It can "
              "return a promise/value or use the callback supplied as the last "
              "argument as in classic async scripts. The action waits up to "
              "the project wait timeout and stops cleanly when cancelled. "
              "Unhandled rejections and thrown errors fail the action.",
    )


def run_async(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    result = execute_async_script(
        driver, ctx.action.get("code", ""), ctx.timeout)
    destination = ctx.dest("save_to", "")
    if destination:
        ctx.runtime_vars[destination] = result
        ctx.notify()


ASYNC_ACTION = action(ASYNC_SPEC, run=run_async)
