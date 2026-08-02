# -*- coding: utf-8 -*-
"""The Wait_for_Download action: wait for a browser download and stage it."""

import os

from webstudio.actions.registry import action
from webstudio.actions.runtime.browser import require_driver
from webstudio.actions.runtime.values import resolve_path
from webstudio.actions.runtime.vfs import virtual_join
from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, save_to,
)


def _unique_virtual(vfs, folder, name):
    stem, suffix = os.path.splitext(name)
    candidate = virtual_join(folder, name)
    counter = 2
    while vfs.exists(candidate):
        candidate = virtual_join(folder, "%s (%d)%s" % (stem, counter, suffix))
        counter += 1
    return candidate


SPEC = ActionSpec(
        "Wait_for_Download", "Browser - Extraction & Waits",
        "Wait for the next browser-triggered download, copy it into the run, "
        "and store its run path in a variable.",
        (
            Param("timeout", "Timeout (seconds)", ParamType.NUMBER,
                  required=False, default="",
                  help="How long to wait for a download to finish. Leave empty "
                       "to use the project wait timeout."),
            Param("folder", "Download Folder", ParamType.PATH,
                  required=False, default="downloads/",
                  placeholder="downloads/ or @folder",
                  help="Run folder that receives the file. The suggested "
                       "browser filename is kept, with a numeric suffix if a "
                       "file with that name already exists."),
            save_to("Save Path into Variable Name", default="downloaded_file"),
            Param("save_info_to", "Save Download Info into Variable Name",
                  ParamType.VARIABLE, required=False, default="",
                  help="Optional variable that receives a dictionary with "
                       "name, path, url, size, and mime for the download."),
        ),
        catalog_summary="Wait for a browser download",
        notes="Place this after the click or navigation that starts a "
              "download. Only downloads the built-in browser turns into a "
              "browser download are tracked; a blob or data URL fetched "
              "inside page JavaScript is not. The action waits up to the "
              "timeout, copies the file into the run's virtual filesystem, "
              "and stores its run path. The default variable is "
              "downloaded_file. Use Save_Download to choose another run path "
              "or filename, and Save_to_Disk to copy the file out of the run. "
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

    folder = ctx.vfs.runtime_path(resolve_path(
        ctx.action.get("folder") or "downloads/", ctx.runtime_vars, ctx.pw))
    destination = _unique_virtual(ctx.vfs, folder, record["name"])
    local = ctx.vfs.local(destination)
    os.makedirs(os.path.dirname(local), exist_ok=True)
    driver.save_download(record["id"], local)
    driver.consume_download(record["id"])

    path = ctx.vfs.virtualize(destination)
    info = {
        "name": record["name"],
        "path": path,
        "url": record.get("url", ""),
        "size": int(record.get("size") or 0),
        "mime": record.get("mime", ""),
    }
    destination_name = ctx.dest("save_to", "downloaded_file")
    if destination_name:
        ctx.runtime_vars[destination_name] = path
    info_name = ctx.dest("save_info_to", "")
    if info_name:
        ctx.runtime_vars[info_name] = info
    if destination_name or info_name:
        ctx.notify()


ACTION = action(SPEC, run=run)
