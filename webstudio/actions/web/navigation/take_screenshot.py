# -*- coding: utf-8 -*-
"""The Take_Screenshot action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Take_Screenshot", "Browser - Navigation & Sessions",
        "Capture visual page snapshot to disk",
        (
            Param("path", "Destination File Path", ParamType.PATH,
                  required=False, default="screenshot.png",
                  help="A folder gets a timestamped file name."),
        ),
    )

import os
import time

from webstudio.actions.runtime.browser import require_driver
from webstudio.actions.runtime.values import resolve_path

def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    path = os.path.expanduser(str(resolve_path(
        ctx.action.get("path") or "screenshot.png",
        ctx.runtime_vars, ctx.pw)))
    if os.path.isdir(path):
        path = os.path.join(
            path, time.strftime("screenshot_%Y%m%d_%H%M%S.png"))
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    if not driver.save_screenshot(path):
        raise RuntimeError(f"Could not save screenshot to {path}")
    ctx.log(f"[VERBOSE] Screenshot saved to {path}")

ACTION = action(SPEC, run=run)
