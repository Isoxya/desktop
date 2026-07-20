# -*- coding: utf-8 -*-
"""The Select_Dropdown_Option action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR, Param, ParamType,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Select_Dropdown_Option", "Browser - Page Interactions",
        "Select an option in a native HTML select control. Tries the visible "
        "option text first, then the option's value attribute.",
        (*LOCATOR,
         Param("option", "Option Text or Value", ParamType.TEXT,
               placeholder="United States or US",
               help="The exact visible option text, or if no option matches "
                    "that text, the option's value attribute. An @variable may "
                    "hold the value. Matching is exact, not partial.")),
        catalog_summary="Select an option in a dropdown",
        notes="Waits up to the project wait timeout for the select element to "
              "be present. Only native <select> controls are supported; for "
              "custom div-based menus, click the control and then the option "
              "with Press_Element. The first matching visible text wins, and "
              "the value is tried only when no visible text matches. "
              "No result is stored.",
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
