# -*- coding: utf-8 -*-
"""Legacy runtime-only action: Update_List_Item_by_Index.

Kept so old projects run; it is not offered in the catalog.
"""

from webstudio.actions.registry import action
from webstudio.actions.spec import ActionSpec, Param, ParamType

SPEC = ActionSpec(
    "Update_List_Item_by_Index", "", "Replace one item in a list (legacy)", params=(
        Param("name", "Legacy action", ParamType.TEXT, required=False, default="Update_List_Item_by_Index", advanced=True),
        Param("list", "Variable", ParamType.VARIABLE, required=True),
        Param("index", "Index", ParamType.INTEGER, default=0),
        Param("value", "New value", ParamType.TEXT),
    ), notes="Runtime-only compatibility action.",
)



def run(ctx):
    action = ctx.action
    values = ctx.get_container("list", list, "list")
    index = ctx.to_int(ctx.res(action.get("index", "0")))
    if not -len(values) <= index < len(values):
        raise IndexError(
            f"Index {index} out of range (list has {len(values)} items)")
    values[index] = ctx.detach(
        ctx.resolve_typed(action.get("value", "")))
    ctx.notify()

ACTION = action(SPEC, run=run, legacy=True)
