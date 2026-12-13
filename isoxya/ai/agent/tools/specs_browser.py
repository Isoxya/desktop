# -*- coding: utf-8 -*-
"""The read-only browser tool definition sent to the model."""

from isoxya.ai.agent.tools.common import (
    _BROWSER_SELECTOR_TYPES, _BROWSER_WAIT_CONDITIONS,
    _BROWSER_WAIT_STATES,
)


def browser_tool_specs():
    """Return the ``browser_read`` definition."""
    return [
        {
            "type": "function",
            "function": {
                "name": "browser_read",
                "description": (
                    "Observe the built-in browser. It never changes the page. "
                    "Ops: dom (page tree or one selector), text (visible "
                    "text), url (URL, title, loading state), wait, tabs, "
                    "frames, dialog, downloads, screenshot. Before a dom or "
                    "text element probe, call thought and say what element "
                    "you are looking for, the candidate selector or visible "
                    "text, and the match you expect. Use run_command with "
                    "actions\\execute to click, type, navigate, switch tabs "
                    "or frames, or answer a dialog."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "op": {
                            "type": "string",
                            "enum": [
                                "dom", "text", "url", "wait", "tabs",
                                "frames", "dialog", "downloads",
                                "screenshot",
                            ],
                            "description": (
                                "The observation to make. Before a dom or "
                                "text element probe, call thought with the "
                                "element name and candidate."
                            ),
                        },
                        "selector": {
                            "type": "string",
                            "description": (
                                "Optional CSS, XPath, shadow, or other "
                                "selector for dom, screenshot, or wait. A "
                                "dom probe selector is a candidate; the "
                                "thought must say what element it targets."
                            ),
                        },
                        "selector_type": {
                            "type": "string",
                            "enum": list(_BROWSER_SELECTOR_TYPES),
                            "description": "Selector strategy. Defaults to css.",
                        },
                        "max_nodes": {
                            "type": "integer",
                            "description": "DOM node budget. Defaults to 160.",
                        },
                        "max_depth": {
                            "type": "integer",
                            "description": "DOM depth budget. Defaults to 8.",
                        },
                        "visible_only": {
                            "type": "boolean",
                            "description": "Only include visible DOM nodes.",
                        },
                        "limit": {
                            "type": "integer",
                            "description": (
                                "Maximum characters for text. Defaults to "
                                "10000."
                            ),
                        },
                        "condition": {
                            "type": "string",
                            "enum": list(_BROWSER_WAIT_CONDITIONS),
                            "description": "The wait condition.",
                        },
                        "state": {
                            "type": "string",
                            "enum": list(_BROWSER_WAIT_STATES),
                            "description": "Selector wait state.",
                        },
                        "text": {
                            "type": "string",
                            "description": "Text for a text, URL, or title wait.",
                        },
                        "value": {
                            "type": "string",
                            "description": "Ready-state value for a wait.",
                        },
                        "timeout": {
                            "type": "number",
                            "description": "Wait timeout in seconds.",
                        },
                        "seconds": {
                            "type": "number",
                            "description": "Fixed time wait in seconds.",
                        },
                        "region": {
                            "type": "string",
                            "enum": ["visible", "full"],
                            "description": "Screenshot region.",
                        },
                        "wait": {
                            "type": "boolean",
                            "description": (
                                "For dialog or downloads, wait for the next "
                                "one instead of reading the current list."
                            ),
                        },
                    },
                    "required": ["op"],
                },
            },
        },
    ]
