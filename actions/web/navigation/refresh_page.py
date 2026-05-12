# -*- coding: utf-8 -*-
"""The Refresh_Page action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec,
)
from webstudio.actions.registry import action

SPEC = ActionSpec("Refresh_Page", "Browser - Navigation & Sessions",
               "Reload current webpage", ())

from webstudio.actions.runtime.browser import require_driver

def run(ctx):
    require_driver(ctx.driver, ctx.name).refresh()

ACTION = action(SPEC, run=run)
