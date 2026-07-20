# -*- coding: utf-8 -*-
"""The Delete_Cookie action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Delete_Cookie", "Browser - Windows & Cookies",
        "Delete one cookie by name from the active page's domain. Does "
        "nothing if the cookie is not present.",
        (
            Param("cookie", "Cookie Name", ParamType.TEXT,
                  placeholder="session_id",
                  help="The exact cookie name, or an @variable holding it. "
                       "Only the name is used; do not write name=value."),
        ),
        catalog_summary="Delete one named cookie",
        notes="Runs against the active tab's domain, so switch to the right "
              "site first. HttpOnly cookies may not be removable this way; "
              "use Delete_All_Cookies when deletion fails. No result is stored.",
    )

from webstudio.actions.runtime.browser import require_driver

def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    driver.delete_cookie(str(ctx.res(ctx.action.get("cookie"))))

ACTION = action(SPEC, run=run)
