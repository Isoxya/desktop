# -*- coding: utf-8 -*-
"""The Take_Screenshot action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, save_to,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Take_Screenshot", "Browser - Navigation & Sessions",
        "Capture a page snapshot into the run",
        (
            Param("path", "Destination File Path", ParamType.PATH,
                  required=False, default="screenshot.png",
                  help="A run path. A folder gets a timestamped file name. "
                       "Use Save_to_Disk to copy it to your computer."),
            save_to("Save path into variable name", default="screenshot_path"),
        ),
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
