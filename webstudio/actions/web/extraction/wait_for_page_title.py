# -*- coding: utf-8 -*-
"""The Wait_for_Page_Title action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Wait_for_Page_Title", "Browser - Extraction & Waits",
        "Wait until the active page's title contains the expected text. Uses "
        "the project wait timeout and raises an error on timeout.",
        (
            Param("title", "Expected Page Title", ParamType.TEXT,
                  placeholder="Order confirmation",
                  help="Text that the document title must contain, or an "
                       "@variable holding it. Matching is a case-sensitive "
                       "substring test, not a full-title or pattern match."),
        ),
        catalog_summary="Wait for the page title to contain text",
        notes="Runs on the active tab and polls document.title. Matching is "
              "case-sensitive and only needs the text somewhere in the title. "
              "It waits up to the project wait timeout, then raises an error. "
              "Use Get_Page_Title to read the final title.",
    )

from webstudio.actions.runtime.browser import (
    EC, WebDriverWait, require_driver,
)

def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    WebDriverWait(driver, ctx.timeout).until(
        EC.title_contains(str(ctx.res(ctx.action.get("title")))))

ACTION = action(SPEC, run=run)
