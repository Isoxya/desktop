# -*- coding: utf-8 -*-
"""The Accept_Alert action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec,
)
from webstudio.actions.registry import action

SPEC = ActionSpec("Accept_Alert", "Browser - Data Extraction & Waits",
               "Accept browser JavaScript popup alert", ())

from webstudio.actions.runtime.browser import (
    require_driver, wait_for_alert,
)

def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    wait_for_alert(driver, ctx.timeout).accept()

ACTION = action(SPEC, run=run)
