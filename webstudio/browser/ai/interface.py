# -*- coding: utf-8 -*-
# ruff: noqa: F401
"""The single surface the agent tool layer uses for the built-in browser."""

from webstudio.browser.ai.actions import key_info, run_action, selector_by
from webstudio.browser.ai.common import BrowserToolError, MAX_PAGE_TEXT
from webstudio.browser.ai.dialog import handle_dialog
from webstudio.browser.ai.downloads import list_downloads, wait_for_download
from webstudio.browser.ai.frame import frame_action
from webstudio.browser.ai.gate import gate, gate_accepted, resolve_gate
from webstudio.browser.ai.page import (
    describe_selector, dom_snapshot, page_url, visible_text,
)
from webstudio.browser.ai.screenshot import screenshot
from webstudio.browser.ai.target import (
    close_visible, list_tabs, open_tab, selected_target, switch_to,
    target_state,
)
from webstudio.browser.ai.urls import clean_url
from webstudio.browser.ai.wait import wait_for
