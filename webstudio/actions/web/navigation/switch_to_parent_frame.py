# -*- coding: utf-8 -*-
"""The Switch_to_Parent_Frame action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
    "Switch_to_Parent_Frame", "Browser - Navigation & Tabs",
    "Move the page context up one frame level, from an iframe back to its "
    "parent document. Does nothing when already at the top-level page.",
    (),
    catalog_summary="Leave the current iframe one level",
    notes="One call moves up exactly one frame; repeat it for nested frames. "
          "Navigating, refreshing, or switching tabs also returns directly to "
          "the top page. After returning, selectors are evaluated against the "
          "parent document. No result is stored.",
)

from webstudio.actions.runtime.browser import require_driver

def run(ctx):
    require_driver(ctx.driver, ctx.name).switch_to.parent_frame()

ACTION = action(SPEC, run=run)
