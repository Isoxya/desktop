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
        "Save_Element_to_Disk", "Browser - Data Extraction & Waits",
        "Download an element's source URL into the run",
        (*LOCATOR,
         Param("attribute", "Source Attribute", ParamType.SELECT,
               options=DOWNLOAD_ATTRIBUTES, default="src"),
         Param("folder", "Destination", ParamType.PATH,
               help="A run file or folder path."),
         save_to("Save path into variable name", default="downloaded_file")),
        notes="Downloads land in the run; Save_to_Disk copies them out.",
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
