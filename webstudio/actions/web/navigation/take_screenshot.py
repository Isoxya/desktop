# -*- coding: utf-8 -*-
"""The Take_Screenshot action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, save_to,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Take_Screenshot", "Browser - Extraction & Waits",
        "Capture the visible page area of the active tab as a PNG in the run. "
        "Stores the run path in a variable so later file actions can use it.",
        (
            Param("path", "Destination File Path", ParamType.PATH,
                  required=False, default="screenshot.png",
                  placeholder="screenshot.png or @folder",
                  help="A run file or folder path. An existing folder gets a "
                       "timestamped screenshot_YYYYMMDD_HHMMSS.png name. A "
                       "literal path or an @variable is accepted. The file "
                       "stays in the run until Save_to_Disk copies it out."),
            save_to("Save Path into Variable Name", default="screenshot_path"),
        ),
        catalog_summary="Capture a screenshot of the page",
        notes="Captures only the visible viewport, not the full scrollable "
              "page; scroll or resize first to include other areas. The file "
              "is written inside the run's virtual filesystem, so call "
              "Save_to_Disk to copy it to the user's home folder. When Path "
              "names an existing folder, the file is timestamped. The "
              "variable defaults to screenshot_path and receives the run "
              "path, not a real disk path.",
    )

import os
import time

from webstudio.actions.runtime.browser import require_driver
from webstudio.actions.runtime.values import resolve_path
from webstudio.actions.runtime.vfs import virtual_join

def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    path = ctx.vfs.runtime_path(resolve_path(
        ctx.action.get("path") or "screenshot.png",
        ctx.runtime_vars, ctx.pw))
    local = ctx.vfs.local(path)
    if os.path.isdir(local):
        path = virtual_join(
            path, time.strftime("screenshot_%Y%m%d_%H%M%S.png"))
        local = ctx.vfs.local(path)
    os.makedirs(os.path.dirname(local), exist_ok=True)
    if not driver.save_screenshot(local):
        raise RuntimeError(f"Could not save screenshot to {path}")
    destination = ctx.dest("save_to", "screenshot_path")
    if destination:
        ctx.runtime_vars[destination] = path
        ctx.notify()

ACTION = action(SPEC, run=run)
