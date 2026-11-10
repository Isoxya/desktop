# -*- coding: utf-8 -*-
"""The Take_Screenshot action: its catalog entry and settings."""

import os
import time

from webstudio.actions.constants import LOCATOR_STRATEGIES
from webstudio.actions.registry import action
from webstudio.actions.runtime.browser import get_locator, require_driver
from webstudio.actions.runtime.values import resolve_path
from webstudio.actions.runtime.vfs import virtual_join
from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, save_to,
)
from webstudio.variables import FileValue

REGIONS = ("Visible Viewport", "Full Page", "Element")


SPEC = ActionSpec(
        "Take_Screenshot", "Browser - Extraction & Waits",
        "Capture the visible page area, the full scrollable page, or one "
        "element as a PNG file value.",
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
                  required=False, default="", locator=True,
                  placeholder="//div[@id='chart'] or .price",
                  help="Used only when Capture Area is Element. The element "
                       "to capture after scrolling it into view."),
            Param("path", "File Name", ParamType.TEXT,
                  required=False, default="screenshot.png",
                  placeholder="screenshot.png",
                  help="Name stored on the new file value. Defaults to "
                       "screenshot.png. A path is reduced to its final name "
                       "because file values carry no folder path."),
            save_to("Save file into variable name", default="screenshot"),
        ),
        catalog_summary="Capture a screenshot as a file value",
        notes="Visible Viewport is the default and captures only what is on "
              "screen. Full Page captures the whole scrollable document. "
              "Element scrolls the target into view and captures its visible "
              "portion; an element larger than the viewport is cropped. The "
              "PNG bytes are stored as a FileValue in Save File Variable, "
              "default screenshot. No real path is written; use Save_to_Disk "
              "to copy the image to the computer.",
    )


def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    name = os.path.basename(str(resolve_path(
        ctx.action.get("path") or "screenshot.png",
        ctx.runtime_vars, ctx.pw)).replace("\\", "/")) or "screenshot.png"
    virtual = virtual_join(
        "__screenshots__", time.strftime("%Y%m%d_%H%M%S_") + name)
    local = ctx.vfs.local(virtual)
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
        raise RuntimeError(f"Could not capture screenshot {name}")
    with open(local, "rb") as handle:
        data = handle.read()
    try:
        ctx.vfs.delete(virtual)
    except OSError:
        pass
    destination = ctx.dest("save_to", "screenshot")
    if destination:
        ctx.runtime_vars[destination] = FileValue.from_bytes(name, data)
        ctx.notify()


ACTION = action(SPEC, run=run)
