# -*- coding: utf-8 -*-
"""The Delete_All_Cookies action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec,
)
from webstudio.actions.registry import action

SPEC = ActionSpec("Delete_All_Cookies", "Browser - Navigation & Sessions",
               "Clear browser session cookies entirely", ())

from webstudio.actions.runtime.browser import require_driver

def run(ctx):
    require_driver(ctx.driver, ctx.name).delete_all_cookies()

ACTION = action(SPEC, run=run)
