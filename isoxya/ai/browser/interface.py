# -*- coding: utf-8 -*-
# ruff: noqa: F401
"""The single surface the agent tool layer uses for the built-in browser."""

from isoxya.ai.browser.actions import key_info, run_action, selector_by
from isoxya.ai.browser.common import BrowserToolError, MAX_PAGE_TEXT
from isoxya.ai.browser.dialog import handle_dialog
from isoxya.ai.browser.downloads import list_downloads, wait_for_download
from isoxya.ai.browser.frame import frame_action
from isoxya.ai.browser.gate import gate, gate_accepted, resolve_gate
from isoxya.ai.browser.page import (
    describe_selector, dom_snapshot, page_url, visible_text,
)
from isoxya.ai.browser.screenshot import screenshot
from isoxya.ai.browser.target import (
    close_visible, list_tabs, open_tab, selected_target, switch_to,
    target_state,
)
from isoxya.ai.browser.urls import clean_url
from isoxya.ai.browser.wait import wait_for
