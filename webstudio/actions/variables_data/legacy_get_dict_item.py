# -*- coding: utf-8 -*-
"""Legacy runtime-only action: Get_Dictionary_Item.

Kept so old projects run; it is not offered in the catalog.
"""

from webstudio.actions.registry import action
from webstudio.actions.spec import ActionSpec, Param, ParamType

SPEC = ActionSpec(
    "Get_Dictionary_Item", "", "Read one key from a dictionary (legacy)", params=(
        Param("name", "Legacy action", ParamType.TEXT, required=False, default="Get_Dictionary_Item", advanced=True),
        Param("dictionary", "Variable", ParamType.VARIABLE, required=True),
        Param("key", "Key", ParamType.TEXT, default=""),
        Param("save_to", "Save into variable name", ParamType.VARIABLE, required=False),
    ), notes="Runtime-only compatibility action.",
)



def run(ctx):
    action = ctx.action
    values = ctx.get_container("dictionary", dict, "dictionary")
    key = str(ctx.res(action.get("key", "")))
    if key not in values:
        raise KeyError(
            f"Key '{key}' not found in {action.get('dictionary')}")
    destination = ctx.dest("save_to", "dict_val")
    ctx.runtime_vars[destination] = ctx.detach(values[key])
    ctx.notify()

ACTION = action(SPEC, run=run, legacy=True)
