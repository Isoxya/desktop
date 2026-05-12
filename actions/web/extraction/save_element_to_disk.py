# -*- coding: utf-8 -*-
"""The Save_Element_to_Disk action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR, Param, ParamType,
)
from webstudio.actions.constants import (
    DOWNLOAD_ATTRIBUTES,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Save_Element_to_Disk", "Browser - Data Extraction & Waits",
        "Download element source URL/image into downloads folder",
        (*LOCATOR,
         Param("attribute", "Source Attribute", ParamType.SELECT,
               options=DOWNLOAD_ATTRIBUTES, default="src"),
         Param("folder", "Destination", ParamType.VARIABLE, accepts=(str,),
               ref_prefix="@",
               help="A file path or a folder to download into.")),
        notes="The executor currently ignores this path (reads res('folder')).",
    )

import os
import urllib.parse

from webstudio.actions.runtime.browser import EC, wait_for
from webstudio.actions.runtime.files import download
from webstudio.actions.runtime.values import resolve_path

def run(ctx):
    action = ctx.action
    element = wait_for(ctx, EC.presence_of_element_located)
    file_url = element.get_attribute(action.get("attribute", "src"))
    if not file_url:
        raise ValueError(
            "Element has no "
            f"'{action.get('attribute', 'src')}' attribute to download.")
    file_url = urllib.parse.urljoin(ctx.driver.current_url, file_url)
    destination = os.path.expanduser(str(resolve_path(
        action.get("folder") or "downloaded_file.jpg",
        ctx.runtime_vars, ctx.pw)))
    if os.path.isdir(destination):
        name = (os.path.basename(
            urllib.parse.urlparse(file_url).path) or "downloaded_file.jpg")
        destination = os.path.join(destination, name)
    os.makedirs(os.path.dirname(os.path.abspath(destination)), exist_ok=True)
    download(file_url, destination, ctx.pw)
    ctx.log(
        f"[VERBOSE] Saved element file from {file_url} to {destination}")

ACTION = action(SPEC, run=run)
