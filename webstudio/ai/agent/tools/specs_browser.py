# -*- coding: utf-8 -*-
"""The browser tool definitions sent to the model."""

from webstudio.ai.agent.tools.common import (
    _BROWSER_ACTIONS, _BROWSER_SELECTOR_TYPES, _BROWSER_WAIT_CONDITIONS,
    _BROWSER_WAIT_STATES,
)


def browser_tool_specs():
    """Return the browser tool definitions."""
    return [
        {
            "type": "function",
            "function": {
                "name": "browser_tabs",
                "description": (
                    "List the open tabs in the built-in browser: each tab's "
                    "id, index, title, URL, profile, and whether it is "
                    "selected, plus the tab id you are anchored to. The "
                    "selected tab is the only tab the browser tools read or "
                    "act on. Call this before switching or closing a tab."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {},
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "browser_dom",
                "description": (
                    "Read the accessibility-flavoured DOM of the visible "
                    "browser tab. Without a selector it returns a compact "
                    "tree with tag, role, accessible name, a stable CSS "
                    "selector, visibility, viewport state, control state, "
                    "and a shadow flag for open shadow roots. A shadow "
                    "element's selector is relative to its shadow root; "
                    "read it with selector_type=shadow_css. Open shadow "
                    "roots are included in the tree. "
                    "With a selector it returns match_count, visible_count "
                    "and up to ten matches with visibility, rectangle, "
                    "selected state, and select options, so it doubles as a "
                    "selector tester. A browser_action selector must match "
                    "exactly one "
                    "element. A very large tree or match list is returned in "
                    "part, with truncated and returned counts set; use a "
                    "more specific selector or fewer nodes for the rest."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "selector": {
                            "type": "string",
                            "description": (
                                "Optional selector to inspect. Omit it to "
                                "read the page tree."
                            ),
                        },
                        "selector_type": {
                            "type": "string",
                            "enum": list(_BROWSER_SELECTOR_TYPES),
                            "description": (
                                "How to read selector. Defaults to css. Use "
                                "shadow_css or shadow_text for open shadow "
                                "roots, and link_text or partial_link_text "
                                "for links."
                            ),
                        },
                        "max_nodes": {
                            "type": "integer",
                            "description": (
                                "Maximum nodes in the tree. Defaults to 250; "
                                "at most 800."
                            ),
                        },
                        "max_depth": {
                            "type": "integer",
                            "description": (
                                "Maximum tree depth. Defaults to 10; at most "
                                "30."
                            ),
                        },
                        "visible_only": {
                            "type": "boolean",
                            "description": (
                                "When true, hidden elements are omitted from "
                                "the tree. Defaults to false, which marks "
                                "them instead."
                            ),
                        },
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "browser_visible",
                "description": (
                    "Read the visible text of the page in the visible browser "
                    "tab. Use this to understand the page without a "
                    "screenshot."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "limit": {
                            "type": "integer",
                            "description": (
                                "Maximum characters to return. Defaults to "
                                "10000."
                            ),
                        },
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "browser_url",
                "description": (
                    "Read the visible browser tab's URL, title, loading and "
                    "ready state, back/forward availability, viewport size, "
                    "and scroll position."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {},
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "browser_wait",
                "description": (
                    "Wait for the visible browser tab to reach a state "
                    "before the next step. Use it after navigation and "
                    "before clicking or reading something that appears "
                    "later. It waits for a selector to be present, visible, "
                    "clickable, or invisible; for visible text, URL, or "
                    "title to contain a value; for the page to stop loading; "
                    "or for a fixed time. A timeout is returned as a normal "
                    "result with timed_out=true and the last observed state."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "condition": {
                            "type": "string",
                            "enum": list(_BROWSER_WAIT_CONDITIONS),
                            "description": (
                                "What to wait for. Defaults to selector."
                            ),
                        },
                        "selector": {
                            "type": "string",
                            "description": (
                                "Selector for condition=selector."
                            ),
                        },
                        "selector_type": {
                            "type": "string",
                            "enum": list(_BROWSER_SELECTOR_TYPES),
                            "description": "Defaults to css.",
                        },
                        "state": {
                            "type": "string",
                            "enum": list(_BROWSER_WAIT_STATES),
                            "description": (
                                "For condition=selector: present, visible, "
                                "clickable, or invisible. Defaults to "
                                "visible."
                            ),
                        },
                        "text": {
                            "type": "string",
                            "description": (
                                "Text for condition=text, url_contains, or "
                                "title_contains."
                            ),
                        },
                        "value": {
                            "type": "string",
                            "description": (
                                "Expected document.readyState for "
                                "condition=ready_state. Defaults to "
                                "complete."
                            ),
                        },
                        "timeout": {
                            "type": "number",
                            "description": (
                                "Maximum seconds to wait. Defaults to 10; "
                                "at most 60."
                            ),
                        },
                        "seconds": {
                            "type": "number",
                            "description": (
                                "Seconds for condition=time. Defaults to 1; "
                                "at most 60."
                            ),
                        },
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "browser_action",
                "description": (
                    "Act on the page in the visible browser tab. Every call "
                    "is shown for approval unless the user already chose "
                    "Always allow. click, type, select, hover, double_click, "
                    "right_click and drag need a selector that matches "
                    "exactly one visible element; use browser_dom to test it "
                    "first. drag also needs target_selector. open_url "
                    "navigates the visible tab. evaluate runs a JavaScript "
                    "function body in the current frame and returns its "
                    "value. After an action that changes the page, re-read "
                    "it or use browser_wait."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "op": {
                            "type": "string",
                            "enum": list(_BROWSER_ACTIONS),
                            "description": "The action to perform.",
                        },
                        "selector": {
                            "type": "string",
                            "description": (
                                "Selector for click, type, select, hover, "
                                "double_click, and right_click; optional for "
                                "press_key and scroll."
                            ),
                        },
                        "selector_type": {
                            "type": "string",
                            "enum": list(_BROWSER_SELECTOR_TYPES),
                            "description": (
                                "How to read the selector. Defaults to css. "
                                "Use shadow_css or shadow_text for open "
                                "shadow roots."
                            ),
                        },
                        "text": {
                            "type": "string",
                            "description": (
                                "Text to insert for op=type."
                            ),
                        },
                        "value": {
                            "type": "string",
                            "description": (
                                "Option value or visible label for "
                                "op=select."
                            ),
                        },
                        "key": {
                            "type": "string",
                            "description": (
                                "Key name for op=press_key, for example "
                                "Enter, Tab, Escape, ArrowDown, or a single "
                                "character."
                            ),
                        },
                        "amount": {
                            "type": "integer",
                            "description": (
                                "Pixels to scroll for op=scroll. Positive is "
                                "down. Defaults to 600."
                            ),
                        },
                        "clear": {
                            "type": "boolean",
                            "description": (
                                "For op=type: clear the field first. Defaults "
                                "to false."
                            ),
                        },
                        "modifiers": {
                            "type": "array",
                            "items": {
                                "type": "string",
                                "enum": ["ctrl", "shift", "alt", "meta"],
                            },
                            "description": (
                                "Optional modifier keys held for press_key, "
                                "click, double_click, right_click, or hover. "
                                "A key such as Ctrl+A can also include them."
                            ),
                        },
                        "target_selector": {
                            "type": "string",
                            "description": (
                                "Selector for the drop target when op=drag."
                            ),
                        },
                        "target_selector_type": {
                            "type": "string",
                            "enum": list(_BROWSER_SELECTOR_TYPES),
                            "description": (
                                "How to read target_selector for op=drag. "
                                "Defaults to css."
                            ),
                        },
                        "script": {
                            "type": "string",
                            "description": (
                                "JavaScript function body for op=evaluate. "
                                "Use return to send back a JSON-serializable "
                                "value. The page action tools run it in the "
                                "current frame."
                            ),
                        },
                        "timeout": {
                            "type": "number",
                            "description": (
                                "Maximum seconds for op=evaluate. Defaults "
                                "to 12; at most 60."
                            ),
                        },
                        "url": {
                            "type": "string",
                            "description": (
                                "The http or https URL for op=open_url."
                            ),
                        },
                    },
                    "required": ["op"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "browser_tab_action",
                "description": (
                    "Manage the built-in browser's tabs. switch selects an "
                    "open tab by id and needs no approval; open creates a "
                    "tab in the visible tab's profile, selects it, and needs "
                    "no approval; close closes only the visible tab and "
                    "needs approval. The AI always works on the tab that is "
                    "selected in the browser."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "op": {
                            "type": "string",
                            "enum": ["switch", "open", "close"],
                            "description": "The tab operation.",
                        },
                        "tab": {
                            "type": "string",
                            "description": (
                                "Tab id from browser_tabs, for op=switch."
                            ),
                        },
                        "url": {
                            "type": "string",
                            "description": (
                                "Optional http or https URL for op=open."
                            ),
                        },
                    },
                    "required": ["op"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "browser_frame_action",
                "description": (
                    "Work with iframes. switch enters a frame by selector, "
                    "index, or name; parent leaves one frame; main returns to "
                    "the top page; list shows the frames in the current "
                    "frame. The AI remembers its frame per tab, and every "
                    "later DOM, wait, action, and evaluate call runs in that "
                    "frame. Cross-origin frames cannot be entered."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "op": {
                            "type": "string",
                            "enum": ["switch", "parent", "main", "list"],
                            "description": "The frame operation.",
                        },
                        "selector": {
                            "type": "string",
                            "description": (
                                "Optional iframe selector for op=switch."
                            ),
                        },
                        "selector_type": {
                            "type": "string",
                            "enum": list(_BROWSER_SELECTOR_TYPES),
                            "description": "Defaults to css.",
                        },
                        "index": {
                            "type": "integer",
                            "description": (
                                "Zero-based frame index for op=switch."
                            ),
                        },
                        "name": {
                            "type": "string",
                            "description": (
                                "Frame name or id for op=switch."
                            ),
                        },
                    },
                    "required": ["op"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "browser_dialog",
                "description": (
                    "Read or answer the page's JavaScript alert, confirm, or "
                    "prompt. A dialog blocks the page, so a browser_action "
                    "may return blocked=true with its details. Use op=read to "
                    "see it, accept or dismiss to answer it, or wait to catch "
                    "a dialog that opens later. accept may include text for a "
                    "prompt. Accept and dismiss need approval."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "op": {
                            "type": "string",
                            "enum": ["read", "wait", "accept", "dismiss"],
                            "description": "The dialog operation.",
                        },
                        "text": {
                            "type": "string",
                            "description": (
                                "Text to enter when accepting a prompt."
                            ),
                        },
                        "timeout": {
                            "type": "number",
                            "description": (
                                "Seconds for op=wait. Defaults to 10; at "
                                "most 60."
                            ),
                        },
                    },
                    "required": ["op"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "browser_screenshot",
                "description": (
                    "Capture the visible viewport or the full page to a PNG "
                    "file and return its path, size, and region. Use "
                    "selector to scroll one element into view first; the "
                    "element rectangle is included."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "region": {
                            "type": "string",
                            "enum": ["visible", "full"],
                            "description": (
                                "Capture the viewport or the whole document. "
                                "Defaults to visible."
                            ),
                        },
                        "selector": {
                            "type": "string",
                            "description": (
                                "Optional element to scroll into view."
                            ),
                        },
                        "selector_type": {
                            "type": "string",
                            "enum": list(_BROWSER_SELECTOR_TYPES),
                            "description": "Defaults to css.",
                        },
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "browser_download",
                "description": (
                    "List downloads started by the AI browser or wait for "
                    "the next finished one. Files are staged in a private "
                    "temporary folder. A click that starts a download may "
                    "return before the transfer finishes; call wait next."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "op": {
                            "type": "string",
                            "enum": ["list", "wait"],
                            "description": "Defaults to list.",
                        },
                        "timeout": {
                            "type": "number",
                            "description": (
                                "Seconds for op=wait. Defaults to 30; at "
                                "most 120."
                            ),
                        },
                    },
                },
            },
        },
    ]
