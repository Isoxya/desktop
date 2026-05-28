# -*- coding: utf-8 -*-
"""The browser visibility and changed-tab gates."""

from webstudio.browser.ai.common import (
    ABORT_CHOICE, ANCHORED_TOOLS, BROWSER_TOOLS, OPEN_BROWSER_CHOICE,
    SWITCH_BACK_CHOICE, BrowserToolError, _assert_prepared_target,
)
from webstudio.browser.ai.panel import ensure_visible, panel_visible
from webstudio.browser.ai.target import (
    _entry_for, _find_page, _refuse_running, _tab_label, selected_target,
    switch_to, target_state,
)


def _gate(reason, target=None, anchor=None, anchor_entry=None,
          current_entry=None):
    if reason == "hidden":
        summary = "The built-in browser is hidden"
        detail = ("The browser must be visible before it can be read or "
                  "used.")
        question = ("The built-in browser is hidden. Open it and continue, "
                    "or abort this operation?")
        choices = [OPEN_BROWSER_CHOICE, ABORT_CHOICE]
    elif reason == "tab_gone":
        summary = "The AI's browser tab was closed"
        detail = ("The tab the AI was working on (%s) is no longer open. "
                  "The visible tab is %s."
                  % (anchor, _tab_label(current_entry)))
        question = ("The tab the AI was working on was closed. Abort this "
                    "operation?")
        choices = [ABORT_CHOICE]
    else:
        summary = "The visible browser tab changed"
        detail = ("The AI was working on %s. %s is visible now."
                  % (_tab_label(anchor_entry), _tab_label(current_entry)))
        question = ("The visible browser tab changed from %s to %s. Switch "
                    "back and continue, or abort this operation?"
                    % (_tab_label(anchor_entry), _tab_label(current_entry)))
        choices = [SWITCH_BACK_CHOICE, ABORT_CHOICE]
    payload = {
        "kind": "browser_gate",
        "reason": reason,
        # The question is the useful headline; the detail explains why.
        "summary": question or summary,
        "detail": detail,
        "question": question,
        "choices": choices,
        "anchor": anchor,
        "current": target_state(target) if target is not None else None,
    }
    return payload

def gate(window, name, arguments, anchor=None):
    """Return a gate when the browser or the visible tab is not usable.

    ``None`` means the caller may prepare the real tool call.
    """
    if name not in BROWSER_TOOLS:
        return None
    _refuse_running(window)
    if not panel_visible(window):
        return _gate("hidden")
    if name == "browser_tabs":
        return None

    target = selected_target(window)
    anchored = (name in ANCHORED_TOOLS
                or (name == "browser_tab_action"
                    and str((arguments or {}).get("op") or "") == "close"))
    if not anchored or not anchor:
        return None
    if anchor == target.tab_id:
        return None

    current_entry = _entry_for(window, target.page, target.page)
    page, _view = _find_page(window, anchor)
    if page is None:
        return _gate("tab_gone", target=target, anchor=anchor,
                     current_entry=current_entry)
    anchor_entry = _entry_for(window, page, target.page)
    return _gate("tab_changed", target=target, anchor=anchor,
                 anchor_entry=anchor_entry, current_entry=current_entry)

def gate_accepted(gate_payload, answer):
    """True when the answer means "go ahead" for this gate."""
    text = str(answer or "").strip().lower()
    if not text:
        return False
    if gate_payload.get("reason") == "hidden":
        return text == OPEN_BROWSER_CHOICE.lower()
    if gate_payload.get("reason") == "tab_changed":
        return text == SWITCH_BACK_CHOICE.lower()
    return False

def resolve_gate(window, gate_payload):
    """Carry out the user's choice for a gate."""
    reason = str(gate_payload.get("reason") or "")
    if reason == "hidden":
        ensure_visible(window)
        return
    if reason == "tab_changed":
        switch_to(window, str(gate_payload.get("anchor") or ""))
        return
    raise BrowserToolError(
        "The tab the AI was working on is no longer open. Open it again, or "
        "ask the AI to use the visible tab.")
