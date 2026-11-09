# -*- coding: utf-8 -*-
"""Pure helpers for browser wait conditions.

Kept free of GTK imports so the condition rules can be tested without a
display and reused by the page-side wait implementation.
"""

WAIT_CONDITIONS = (
    "ready_state", "not_loading", "selector", "text", "url_contains",
    "title_contains", "time",
)

WAIT_STATES = ("present", "visible", "clickable", "invisible")


def selector_matches(spec, result):
    """Whether a selector observation satisfies the requested wait state."""
    state = str((spec or {}).get("state") or "visible")
    result = result if isinstance(result, dict) else {}
    total = int(result.get("match_count") or 0)
    visible = int(result.get("visible_count") or 0)
    clickable = int(result.get("clickable_count") or 0)
    if state == "present":
        return total > 0
    if state == "clickable":
        return clickable > 0
    if state == "invisible":
        return visible == 0
    return visible > 0
