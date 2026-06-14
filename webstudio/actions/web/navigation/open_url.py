# -*- coding: utf-8 -*-
"""The Open_URL action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Open_URL", "Browser - Navigation & Tabs",
        "Open an absolute URL in the current tab, starting the browser if none is open. "
        "Waits for the page load to finish and leaves the new page in the active tab.",
        (
            Param("url", "Target URL", ParamType.TEXT,
                  placeholder="https://example.com",
                  help="An absolute URL including http:// or https://. A "
                       "literal value or an @variable that holds the URL is "
                       "accepted. The browser starts automatically when needed."),
        ),
        catalog_summary="Open a URL in the active tab",
        notes="This is usually the first browser action; it starts the browser "
              "when no session is open. The page load is waited for, so later "
              "actions see the loaded document, but JavaScript content may "
              "still render afterwards. Use Open_New_Tab when the current page "
              "must stay open. Navigating resets any frame context to the top page.",
    )

from webstudio.actions.runtime.browser import start_driver

def run(ctx):
    url = ctx.res(ctx.action.get("url", ""))
    ctx.driver = start_driver(ctx.pw, ctx.driver)
    ctx.driver.get(str(url))

ACTION = action(SPEC, run=run)
