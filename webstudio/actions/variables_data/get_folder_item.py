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
        "Get_Folder_Item_by_Index", "Files & Folders",
        "Pick one file or folder from a folder by its zero-based index after "
        "sorting.",
        (
            Param("folder", "Folder Variable", ParamType.VARIABLE,
                  accepts=(str,), ref_prefix="@",
                  help="A variable holding a run folder or a real project "
                       "asset folder path, written as @name. The folder must "
                       "exist."),
            Param("sort_by", "Sort By", ParamType.SELECT,
                  options=FOLDER_SORT_FIELDS, default="Name",
                  aliases=("sort",),
                  upgrade=_upgrade_sort_field,
                  help="Choose the order before Index is applied: Name uses "
                       "natural name order so item2 comes before item10; Size "
                       "sorts by the reported size; Modification Time sorts "
                       "by the file timestamp."),
            Param("sort_order", "Sort Order", ParamType.SELECT,
                  options=FOLDER_SORT_ORDERS,
                  default="Ascending (Not Reversed)",
                  aliases=("order",),
                  upgrade=_upgrade_sort_order,
                  help="Ascending (Not Reversed) keeps the chosen order; "
                       "Descending (Reversed) reverses it. Name is naturally "
                       "ascending before this choice."),
            Param("index", "Index", ParamType.INTEGER, default="0",
                  placeholder="0",
                  help="Zero-based position after sorting. Negative values "
                       "count from the end; an index outside the folder "
                       "raises an error."),
            save_to("Save item into variable name", default="folder_item"),
        ),
        catalog_summary="Get a folder item by sorted index",
        notes="Saves the selected path to the output variable, default "
              "folder_item. Folder may be a run folder or a read-only project "
              "asset folder, written as a @variable. Entries include both "
              "files and folders. Name uses natural order, while Size and "
              "Modification Time sort by those values; Sort Order reverses "
              "the result. Index is zero-based, negative values count from "
              "the end, and an out-of-range index raises an error.",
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

ACTION = action(SPEC, run=run, legacy=True)
