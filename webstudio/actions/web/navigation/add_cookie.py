# -*- coding: utf-8 -*-
"""The Add_Cookie action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Add_Cookie", "Browser - Navigation & Sessions",
        "Inject session/auth cookie into browser store",
        (
            Param("cookie", "Cookie Name=Value", ParamType.TEXT,
                  placeholder="session=abc123"),
        ),
    )

from webstudio.actions.runtime.browser import require_driver

def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    cookie = ctx.res(ctx.action.get("cookie"))
    if not isinstance(cookie, dict):
        if "=" not in str(cookie):
            raise ValueError(
                f"Cookie must look like Name=Value, got '{cookie}'")
        name, value = str(cookie).split("=", 1)
        cookie = {"name": name.strip(), "value": value.strip()}
    driver.add_cookie(cookie)

ACTION = action(SPEC, run=run)
