# -*- coding: utf-8 -*-
"""The single surface the agent tool layer uses for the built-in browser."""

from webstudio.browser.ai.actions import (
    clean_url, key_info, run_action, selector_by,
)
from webstudio.browser.ai.common import (
    ABORT_CHOICE, ANCHORED_TOOLS, BROWSER_TOOLS, MAX_PAGE_TEXT,
    OPEN_BROWSER_CHOICE, PAGE_TOOLS, SWITCH_BACK_CHOICE, BrowserToolError,
    _assert_prepared_target,
)
from webstudio.browser.ai.gate import gate, gate_accepted, resolve_gate

from webstudio.browser.ai.page import (
    describe_selector, dom_snapshot, page_url, visible_text,
)
from webstudio.browser.ai.panel import ensure_visible, panel_visible, show_panel
from webstudio.browser.ai.target import (
    Target, close_visible, list_tabs, open_tab, selected_target, switch_to,
    target_state,
)


