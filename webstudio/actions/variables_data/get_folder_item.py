# -*- coding: utf-8 -*-
"""The Get_Folder_Item_by_Index action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, save_to,
)
from webstudio.actions.constants import (
    FOLDER_SORT_FIELDS, FOLDER_SORT_ORDERS, _upgrade_sort_field,
    _upgrade_sort_order,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Get_Folder_Item_by_Index", "Variables & Data Handling",
        "Retrieve a file or folder from a directory by index with custom sorting",
        (
            Param("folder", "Folder Variable", ParamType.VARIABLE,
                  accepts=(str,), ref_prefix="@"),
            Param("sort_by", "Sort by", ParamType.SELECT,
                  options=FOLDER_SORT_FIELDS, default="Name",
                  aliases=("sort",),
                  upgrade=_upgrade_sort_field,
                  help="Name uses natural order, so 2 comes before 10."),
            Param("sort_order", "Sort order", ParamType.SELECT,
                  options=FOLDER_SORT_ORDERS,
                  default="Ascending (Not Reversed)",
                  aliases=("order",),
                  upgrade=_upgrade_sort_order),
            Param("index", "Index", ParamType.INTEGER, default="0",
                  help="Negative indexes count from the end."),
            save_to("Save item into variable name", default="folder_item"),
        ),
    )

import os

from webstudio.actions.runtime.values import resolve_path

def run(ctx):
    action = ctx.action
    folder = resolve_path(action.get("folder", ""), ctx.runtime_vars, ctx.pw)
    if isinstance(folder, str):
        folder = ctx.vfs.runtime_read_path(folder)
    if not isinstance(folder, str) or not ctx.vfs.isdir(folder):
        raise NotADirectoryError(f"'{folder}' is not a valid directory")
    sort_by = action.get("sort_by", "Name")
    reverse = "Descending" in action.get("sort_order", "")
    paths = ctx.vfs.entries(folder, include_folders=True)
    if sort_by == "Size":
        paths.sort(
            key=lambda path: ctx.vfs.info(path).get("size", 0),
            reverse=reverse)
    elif sort_by == "Modification Time":
        paths.sort(
            key=lambda path: os.path.getmtime(ctx.vfs.source(path)),
            reverse=reverse)
    elif reverse:
        paths.reverse()
    index = ctx.to_int(ctx.res(action.get("index", "0")))
    if not -len(paths) <= index < len(paths):
        raise IndexError(
            f"Index {index} out of range (folder has {len(paths)} items)")
    destination = ctx.dest("save_to", "folder_item")
    ctx.runtime_vars[destination] = paths[index]
    ctx.notify()

ACTION = action(SPEC, run=run)
