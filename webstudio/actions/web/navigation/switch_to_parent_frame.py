# -*- coding: utf-8 -*-
"""The Switch_to_Parent_Frame action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec,
)
from webstudio.actions.registry import action

SPEC = ActionSpec("Switch_to_Parent_Frame", "Browser - Navigation & Sessions",
               "Return focus from iframe to parent context", ())

from webstudio.actions.runtime.browser import require_driver

def run(ctx):
    require_driver(ctx.driver, ctx.name).switch_to.parent_frame()

ACTION = action(SPEC, run=run)
