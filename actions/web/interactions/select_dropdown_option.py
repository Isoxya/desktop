# -*- coding: utf-8 -*-
"""The Select_Dropdown_Option action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR, Param, ParamType,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Select_Dropdown_Option", "Browser - Page Interactions",
        "Pick dropdown choice",
        (*LOCATOR,
         Param("option", "Option text/value", ParamType.TEXT)),
    )

from webstudio.actions.runtime.browser import (
    EC, NoSuchElementException, Select, wait_for,
)

def run(ctx):
    dropdown = Select(wait_for(ctx, EC.presence_of_element_located))
    option = str(ctx.res(ctx.action.get("option")))
    try:
        dropdown.select_by_visible_text(option)
    except NoSuchElementException:
        dropdown.select_by_value(option)

ACTION = action(SPEC, run=run)
