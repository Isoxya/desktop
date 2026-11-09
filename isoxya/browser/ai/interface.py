# -*- coding: utf-8 -*-
# ruff: noqa: F401
"""The single surface the agent tool layer uses for the built-in browser."""

from isoxya.browser.ai.actions import key_info, run_action, selector_by
from isoxya.browser.ai.common import BrowserToolError, MAX_PAGE_TEXT
from isoxya.browser.ai.dialog import handle_dialog
from isoxya.browser.ai.downloads import list_downloads, wait_for_download
from isoxya.browser.ai.frame import frame_action
from isoxya.browser.ai.gate import gate, gate_accepted, resolve_gate
from isoxya.browser.ai.page import (
    describe_selector, dom_snapshot, page_url, visible_text,
)
from isoxya.browser.ai.screenshot import screenshot
from isoxya.browser.ai.target import (
    close_visible, list_tabs, open_tab, selected_target, switch_to,
    target_state,
)
from isoxya.browser.ai.urls import clean_url
from isoxya.browser.ai.wait import wait_for
