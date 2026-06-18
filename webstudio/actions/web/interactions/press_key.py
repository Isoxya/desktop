# -*- coding: utf-8 -*-
"""The Press_Key action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR, Param, ParamType,
)
from webstudio.actions.constants import (
    KEY_NAMES,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Press_Key", "Browser - Page Interactions",
        "Send special keyboard keys (Enter, Tab, Esc)",
        (*LOCATOR,
         Param("key", "Special Key", ParamType.KEY, options=KEY_NAMES,
               placeholder="ENTER")),
    )

from webstudio.actions.runtime.browser import EC, resolve_key, wait_for

def run(ctx):
    wait_for(ctx, EC.element_to_be_clickable).send_keys(
        resolve_key(ctx.res(ctx.action.get("key", "ENTER"))))

ACTION = action(SPEC, run=run)
