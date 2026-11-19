# -*- coding: utf-8 -*-
"""Errors, tool names and limits shared by the browser AI tools."""

import itertools


class BrowserToolError(Exception):
    """A browser tool call that the agent can answer and try again."""


class DialogOpen(BrowserToolError):
    """A page dialog is blocking the script that a tool is waiting on."""


PAGE_TOOLS = ("browser_dom", "browser_visible", "browser_url",
              "browser_wait", "browser_action", "browser_frame_action",
              "browser_dialog", "browser_screenshot", "browser_download")

BROWSER_TOOLS = PAGE_TOOLS + ("browser_tabs", "browser_tab_action")

ANCHORED_TOOLS = PAGE_TOOLS

OPEN_BROWSER_CHOICE = "Open the browser"

SWITCH_BACK_CHOICE = "Switch back"

ABORT_CHOICE = "Abort"

MAX_PAGE_TEXT = 10000

_TAB_SEQ = itertools.count(1)


def _assert_prepared_target(target, prepared):
    wanted = str((prepared or {}).get("tab_id") or "")
    if wanted and target.tab_id != wanted:
        raise BrowserToolError(
            "The visible browser tab changed while the tool was waiting, so "
            "nothing was done. Read the tabs again.")
    profile = str((prepared or {}).get("profile") or "")
    if profile and target.profile != profile:
        raise BrowserToolError(
            "The visible tab's browser profile changed while the tool was "
            "waiting, so nothing was done.")
