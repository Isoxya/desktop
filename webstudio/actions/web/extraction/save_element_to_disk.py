# -*- coding: utf-8 -*-
"""The Save_Element_to_Disk action: its catalog entry and settings."""

import os
import time
import urllib.parse

from webstudio.actions.spec import (
    ActionSpec, LOCATOR, Param, ParamType, save_to,
)
from webstudio.actions.constants import (
    DOWNLOAD_ATTRIBUTES,
)
from webstudio.actions.registry import action
from webstudio.actions.runtime.browser import EC, wait_for
from webstudio.actions.runtime.files import download
from webstudio.actions.runtime.values import resolve_path
from webstudio.actions.runtime.vfs import virtual_join
from webstudio.variables import FileValue

SPEC = ActionSpec(
        "Save_Element_to_Disk", "Browser - Extraction & Waits",
        "Download the URL held in an element's src or href attribute and "
        "store it as a file value.",
        (*LOCATOR,
         Param("attribute", "Source Attribute", ParamType.SELECT,
               options=DOWNLOAD_ATTRIBUTES, default="src",
               help="Which URL attribute to download: src for images, audio, "
                    "video, and scripts; href for links; data-src or "
                    "data-href for lazy-loaded content."),
         Param("folder", "File Name (optional)", ParamType.TEXT,
               required=False, default="",
               placeholder="downloaded_file.jpg",
               help="Optional name for the new file value. Leave empty to use "
                    "the URL's file name. A path is reduced to its final name "
                    "because file values carry no folder path."),
         save_to("Save file into variable name", default="downloaded_file")),
        catalog_summary="Download an element file as a file value",
        notes="Waits up to the project wait timeout for the element to be "
              "present, then reads the chosen attribute and resolves relative "
              "URLs against the current page URL. The bytes are stored as a "
              "FileValue, not a real path; use Save_to_Disk to copy the file "
              "out. The download uses a plain HTTP request without the "
              "browser's cookies or login headers, so protected files may "
              "fail. The default variable is downloaded_file.",
    )


def run(ctx):
    action = ctx.action
    element = wait_for(ctx, EC.presence_of_element_located)
    file_url = element.get_attribute(action.get("attribute", "src"))
    if not file_url:
        raise ValueError(
            "Element has no "
            f"'{action.get('attribute', 'src')}' attribute to download.")
    file_url = urllib.parse.urljoin(ctx.driver.current_url, file_url)
    requested = str(resolve_path(
        action.get("folder") or "", ctx.runtime_vars, ctx.pw) or "").strip()
    name = os.path.basename(requested.replace("\\", "/"))
    if not name:
        name = (os.path.basename(urllib.parse.urlparse(file_url).path)
                or "downloaded_file.jpg")
    virtual = virtual_join(
        "__element_downloads__",
        time.strftime("%Y%m%d_%H%M%S_") + name)
    local = ctx.vfs.local(virtual)
    os.makedirs(os.path.dirname(local), exist_ok=True)
    download(file_url, local, ctx.pw)
    with open(local, "rb") as handle:
        data = handle.read()
    try:
        ctx.vfs.delete(virtual)
    except OSError:
        pass
    target = ctx.dest("save_to", "downloaded_file")
    if target:
        ctx.runtime_vars[target] = FileValue.from_bytes(name, data)
        ctx.notify()

ACTION = action(SPEC, run=run)
