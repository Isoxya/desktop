# -*- coding: utf-8 -*-
"""Legacy runtime-only action: Update_Dictionary_Item.

Kept so old projects run; it is not offered in the catalog.
"""

from webstudio.actions.registry import action
from webstudio.actions.spec import ActionSpec, Param, ParamType

SPEC = ActionSpec(
    "Update_Dictionary_Item", "", "Replace one key in a dictionary (legacy)", params=(
        Param("name", "Legacy action", ParamType.TEXT, required=False, default="Update_Dictionary_Item", advanced=True),
        Param("dictionary", "Variable", ParamType.VARIABLE, required=True),
        Param("key", "Key", ParamType.TEXT, default=""),
        Param("value", "New value", ParamType.TEXT),
    ), notes="Runtime-only compatibility action.",
)



def run(ctx):
    action = ctx.action
    values = ctx.get_container("dictionary", dict, "dictionary")
    key = str(ctx.res(action.get("key", "")))
    values[key] = ctx.detach(ctx.resolve_typed(action.get("value", "")))
    ctx.notify()

ACTION = action(SPEC, run=run, legacy=True)
