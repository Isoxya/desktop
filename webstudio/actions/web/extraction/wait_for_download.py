# -*- coding: utf-8 -*-
"""The Wait_for_Download action: wait for a browser download and stage it."""

import os

from webstudio.actions.registry import action
from webstudio.actions.runtime.browser import require_driver
from webstudio.actions.runtime.vfs import virtual_join
from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, save_to,
)
from webstudio.variables import FileValue


SPEC = ActionSpec(
        "Wait_for_Download", "Browser - Extraction & Waits",
        "Wait for the next browser-triggered download and store it as a file "
        "value.",
        (
            Param("timeout", "Timeout (seconds)", ParamType.NUMBER,
                  required=False, default="",
                  help="How long to wait for a download to finish. Leave empty "
                       "to use the project wait timeout."),
            save_to("Save file into variable name", default="downloaded_file"),
            Param("save_info_to", "Save Download Info into Variable Name",
                  ParamType.VARIABLE, required=False, default="",
                  help="Optional variable that receives a dictionary with "
                       "name, size, url, mime, blob_id, and type for the "
                       "download."),
        ),
        catalog_summary="Wait for a browser download",
        notes="Place this after the click or navigation that starts a "
              "download. Only downloads the built-in browser turns into a "
              "browser download are tracked; a blob or data URL fetched "
              "inside page JavaScript is not. The action waits up to the "
              "timeout and stores the bytes as a FileValue. The default "
              "variable is downloaded_file. Use Save_Download to rename the "
              "value, and Save_to_Disk to copy the file out of the project. "
              "A failed or cancelled download fails the action instead of "
              "leaving a partial file.",
    )


def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    timeout = ctx.res(ctx.action.get("timeout", ""))
    try:
        timeout = float(timeout) if str(timeout or "").strip() else ctx.timeout
    except (TypeError, ValueError):
        timeout = ctx.timeout
    record = driver.wait_for_download(timeout=timeout)
    name = os.path.basename(str(record.get("name") or "download")) or "download"

    virtual = virtual_join(
        "__downloads__", str(record.get("id") or "download"), name)
    local = ctx.vfs.local(virtual)
    os.makedirs(os.path.dirname(local), exist_ok=True)
    driver.save_download(record["id"], local)
    driver.consume_download(record["id"])
    with open(local, "rb") as handle:
        data = handle.read()
    try:
        ctx.vfs.delete(virtual)
    except OSError:
        pass

    value = FileValue.from_bytes(name, data)
    destination_name = ctx.dest("save_to", "downloaded_file")
    if destination_name:
        ctx.runtime_vars[destination_name] = value
    info_name = ctx.dest("save_info_to", "")
    if info_name:
        ctx.runtime_vars[info_name] = {
            "name": name,
            "size": len(data),
            "url": record.get("url", ""),
            "mime": record.get("mime", ""),
            "blob_id": value.blob_id,
            "type": "file",
        }
    if destination_name or info_name:
        ctx.notify()


ACTION = action(SPEC, run=run)
