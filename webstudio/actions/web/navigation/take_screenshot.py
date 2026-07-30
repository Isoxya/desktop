# -*- coding: utf-8 -*-
"""The Take_Screenshot action: its catalog entry and settings."""

from webstudio.actions.constants import LOCATOR_STRATEGIES
from webstudio.actions.registry import action
from webstudio.actions.runtime.browser import get_locator, require_driver
from webstudio.actions.runtime.values import resolve_path
from webstudio.actions.runtime.vfs import virtual_join
from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, save_to,
)

REGIONS = ("Visible Viewport", "Full Page", "Element")


SPEC = ActionSpec(
        "Take_Screenshot", "Browser - Extraction & Waits",
        "Capture the visible page area, the full scrollable page, or one "
        "element as a PNG in the run. Stores the run path in a variable so "
        "later file actions can use it.",
        (
            Param("region", "Capture Area", ParamType.SELECT,
                  options=REGIONS, default="Visible Viewport",
                  help="Visible Viewport captures what is on screen. Full "
                       "Page captures the whole scrollable document. Element "
                       "scrolls the target into view and crops the page "
                       "snapshot to its visible portion."),
            Param("target_by", "Element Selection Method", ParamType.SELECT,
                  options=LOCATOR_STRATEGIES, default="XPath",
                  required=False,
                  help="Used only when Capture Area is Element. How Target is "
                       "interpreted; XPath uses //button[@id='buy'] and CSS "
                       "Selector uses button.buy."),
            Param("target", "Element Target", ParamType.TEXT,
                  required=False, default="",
                  placeholder="//div[@id='chart'] or .price",
                  help="Used only when Capture Area is Element. The element "
                       "to capture after scrolling it into view."),
            Param("path", "Destination File Path", ParamType.PATH,
                  required=False, default="screenshot.png",
                  placeholder="screenshot.png or @folder",
                  help="A run file or folder path. An existing folder gets a "
                       "timestamped screenshot_YYYYMMDD_HHMMSS.png name. A "
                       "literal path or an @variable is accepted. The file "
                       "stays in the run until Save_to_Disk copies it out."),
            save_to("Save Path into Variable Name", default="screenshot_path"),
        ),
        catalog_summary="Capture a screenshot of the page or an element",
        notes="Visible Viewport is the default and captures only what is on "
              "screen. Full Page captures the whole scrollable document. "
              "Element scrolls the target into view and captures its visible "
              "portion; an element larger than the viewport is cropped. The "
              "file is written inside the run's virtual filesystem, so call "
              "Save_to_Disk to copy it to the user's home folder. When Path "
              "names an existing folder, the file is timestamped. The "
              "variable defaults to screenshot_path and receives the run "
              "path, not a real disk path.",
    )

import os
import time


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

    region = str(ctx.action.get("region") or "Visible Viewport").strip()
    if region == "Element":
        value = str(ctx.res(ctx.action.get("target") or "") or "").strip()
        if not value:
            raise ValueError(
                "Take_Screenshot needs an Element Target when Capture Area is "
                "Element.")
        strategy = str(
            ctx.action.get("target_by") or "XPath").strip()
        locator = get_locator(strategy, value)
        from webstudio.browser.compat import EC, WebDriverWait
        element = WebDriverWait(driver, ctx.timeout).until(
            EC.presence_of_element_located(locator))
        save_element = getattr(driver, "save_element_screenshot", None)
        if callable(save_element):
            saved = save_element(element, local)
        else:
            element.screenshot(local)
            saved = True
    else:
        try:
            saved = driver.save_screenshot(
                local, region="full" if region == "Full Page" else "visible")
        except TypeError:
            # External/legacy drivers only expose save_screenshot(path); they
            # still get the visible viewport default.
            saved = driver.save_screenshot(local)
    if not saved:
        raise RuntimeError(f"Could not save screenshot to {path}")
    destination = ctx.dest("save_to", "screenshot_path")
    if destination:
        ctx.runtime_vars[destination] = path
        ctx.notify()


ACTION = action(SPEC, run=run)
