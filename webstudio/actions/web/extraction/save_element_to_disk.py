# -*- coding: utf-8 -*-
"""The Save_Element_to_Disk action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR, Param, ParamType, save_to,
)
from webstudio.actions.constants import (
    DOWNLOAD_ATTRIBUTES,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Save_Element_to_Disk", "Browser - Extraction & Waits",
        "Download the URL held in an element's src or href attribute into the "
        "run's virtual filesystem. Stores the resulting run path in a variable.",
        (*LOCATOR,
         Param("attribute", "Source Attribute", ParamType.SELECT,
               options=DOWNLOAD_ATTRIBUTES, default="src",
               help="Which URL attribute to download: src for images, audio, "
                    "video, and scripts; href for links; data-src or "
                    "data-href for lazy-loaded content."),
         Param("folder", "Destination Path", ParamType.PATH,
               placeholder="downloads/ or downloaded_file.jpg",
               help="A run file or folder path. An existing folder receives "
                    "the URL's file name; a file path sets the exact name. An "
                    "@variable is accepted. This setting is required."),
         save_to("Save path into variable name", default="downloaded_file")),
        catalog_summary="Download an element file into the run",
        notes="Waits up to the project wait timeout for the element to be "
              "present, then reads the chosen attribute and resolves relative "
              "URLs against the current page URL. The download goes into the "
              "run's virtual filesystem, not the user's home folder; use "
              "Save_to_Disk to copy it out. The download uses a plain HTTP "
              "request without the browser's cookies or login headers, so "
              "protected files may fail. The default variable is "
              "downloaded_file and receives the run path.",
    )

import os
import urllib.parse

from webstudio.actions.runtime.browser import EC, wait_for
from webstudio.actions.runtime.files import download
from webstudio.actions.runtime.values import resolve_path
from webstudio.actions.runtime.vfs import virtual_join

def run(ctx):
    action = ctx.action
    element = wait_for(ctx, EC.presence_of_element_located)
    file_url = element.get_attribute(action.get("attribute", "src"))
    if not file_url:
        raise ValueError(
            "Element has no "
            f"'{action.get('attribute', 'src')}' attribute to download.")
    file_url = urllib.parse.urljoin(ctx.driver.current_url, file_url)
    destination = ctx.vfs.runtime_path(resolve_path(
        action.get("folder") or "downloaded_file.jpg",
        ctx.runtime_vars, ctx.pw))
    if ctx.vfs.isdir(destination):
        name = (os.path.basename(
            urllib.parse.urlparse(file_url).path) or "downloaded_file.jpg")
        destination = virtual_join(destination, name)
    download(file_url, ctx.vfs.local(destination), ctx.pw)
    target = ctx.dest("save_to", "downloaded_file")
    if target:
        ctx.runtime_vars[target] = destination
        ctx.notify()

ACTION = action(SPEC, run=run)
