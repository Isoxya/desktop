# -*- coding: utf-8 -*-
"""Compose the system prompt for Build mode or Agent mode.

The editable part is the mode's base prompt.  The current project and browser
state is generated fresh for every request and appended to it, so the model
never has to guess whether the project is locked, whether an automation is
running, or which browser tab is visible.
"""

from isoxya.actions.tree import walk_actions
from isoxya import variables as variable_module
from isoxya.ai.agent.default_prompts import (
    DEFAULT_AGENT_PROMPT, DEFAULT_BUILD_PROMPT,
)
from isoxya.ai.agent.tools.common import _project_locked, _project_name


_PROMPT_KEYS = {
    "build": "system_prompt_build",
    "agent": "system_prompt_agent",
}

# A message the user sends while the model is working is injected into the
# next request.  The marker tells the model that this is new input, not a
# result from the tool it just called, so it does not continue the old step.
MID_RUN_USER_PREFIX = (
    "[The user sent this message while you were working. It is the highest "
    "priority. Read it now, acknowledge it, and apply it before your next "
    "tool call.]"
)

_DEFAULT_PROMPTS = {
    "build": DEFAULT_BUILD_PROMPT,
    "agent": DEFAULT_AGENT_PROMPT,
}


def _mode_name(mode):
    return "agent" if str(mode or "").strip().lower() == "agent" else "build"


def _config(window):
    config = getattr(window, "ai_config", {}) or {}
    return config if isinstance(config, dict) else {}


def _base_prompt(window, mode, base=None):
    """The editable prompt text for one mode.

    An explicit ``base`` is used by the settings preview so it can show an
    unsaved edit.  An empty stored override means the built-in default.
    """
    default = _DEFAULT_PROMPTS[mode]
    if base is not None:
        return str(base).strip() or default
    override = str(_config(window).get(_PROMPT_KEYS[mode]) or "").strip()
    return override or default


def _count_actions(window):
    try:
        return len(list(walk_actions(getattr(window, "actions", []) or [])))
    except Exception:
        return None


def _count_variables(window):
    try:
        return sum(1 for _path in variable_module.walk(
            getattr(window, "variables", {}) or {}))
    except Exception:
        return None


def _variable_type_summary(window):
    """A short count of variable types, not every variable value."""
    try:
        entries = list(variable_module.walk(
            getattr(window, "variables", {}) or {}))
    except Exception:
        return ""
    counts = {}
    for _path, value in entries:
        label = variable_module.type_label(value)
        counts[label] = counts.get(label, 0) + 1
    if not counts:
        return ""
    parts = [
        f"{label} {count}"
        for label, count in sorted(counts.items(), key=lambda item: item[0])
    ]
    return ", ".join(parts)


def _subflow_summary(window):
    """Names, inputs and output counts for the project's subflows."""
    try:
        from isoxya.projects.core.subflows import (
            input_rows, subflow_output_names,
        )

        records = getattr(window, "subflows", None) or []
        parts = []
        for record in records[:8]:
            name = str(record.get("name") or record.get("id") or "?")
            inputs = [
                f"{item.get('name')}:{item.get('type')}"
                for item in input_rows(record)
            ]
            outputs = subflow_output_names(record)
            detail = name
            if inputs:
                detail += "(" + ", ".join(inputs) + ")"
            if outputs:
                detail += f" -> {len(outputs)} outputs"
            parts.append(detail)
        if not parts:
            return ""
        if len(records) > 8:
            parts.append(f"+{len(records) - 8} more")
        return "; ".join(parts)
    except Exception:
        return ""


def _project_context(window, mode):
    lines = [f"- Mode: {mode}"]
    name = _project_name(window)
    path = str(getattr(window, "state_file_path", "") or "")
    if name:
        lines.append(f"- Project: {name}" + (f" ({path})" if path else ""))
    running = bool(getattr(window, "is_running", False))
    locked = _project_locked(window)
    if running:
        state = "an automation is running; commands and browser tools are blocked"
    elif locked:
        state = "locked; read tools work, and settings\\set lock=false can unlock it"
    else:
        state = "editable"
    lines.append(f"- Project state: {state}")
    context = str(getattr(window, "editor_context", "project") or "project")
    active = str(getattr(window, "active_subflow_id", "") or "")
    if active and context != "project":
        lines.append(f"- Editor context: subflow {active}")
    else:
        lines.append("- Editor context: project")
    counts = []
    actions = _count_actions(window)
    variables = _count_variables(window)
    subflows = len(getattr(window, "subflows", None) or [])
    if actions is not None:
        counts.append(f"{actions} actions")
    if variables is not None:
        counts.append(f"{variables} variables")
    counts.append(f"{subflows} subflows")
    lines.append("- Project size: " + ", ".join(counts))
    variable_types = _variable_type_summary(window)
    if variable_types:
        lines.append(f"- Variable types: {variable_types} (paths in project)")
    subflow_summary = _subflow_summary(window)
    if subflow_summary:
        lines.append(f"- Subflows: {subflow_summary}")
    if mode == "build":
        lines.append("- Write path: run_command")
    else:
        lines.append("- Execute path: run_command (no project writes)")
    return lines


def _browser_context(window):
    """A compact description of the visible tab, when the browser is usable."""
    if getattr(window, "is_running", False):
        return ["- Browser: unavailable while an automation is running"]
    try:
        from isoxya.ai.browser.target import list_tabs

        listing = list_tabs(window)
    except Exception as exc:
        detail = str(exc).strip().replace("\n", " ")
        if len(detail) > 160:
            detail = detail[:157] + "…"
        return ["- Browser: unavailable" + (f" ({detail})" if detail else "")]
    tabs = listing.get("tabs") or []
    visible = "visible" if listing.get("panel_visible") else "hidden"
    if not tabs:
        return [f"- Browser: {visible}; no open tabs"]
    selected_id = listing.get("selected")
    selected = next(
        (entry for entry in tabs if entry.get("id") == selected_id), None)
    if selected is None:
        return [f"- Browser: {visible}; {len(tabs)} open tabs; no selected tab"]
    title = str(selected.get("title") or "New Tab")
    url = str(selected.get("url") or "about:blank")
    profile = str(selected.get("profile") or "unknown")
    loading = "yes" if selected.get("loading") else "no"
    index = selected.get("index", "?")
    lines = [
        f"- Browser: {visible}; {len(tabs)} open tabs",
        f'- Selected tab: #{index} "{title}" <{url}> '
        f"(profile: {profile}, loading: {loading})",
    ]
    if visible == "hidden":
        lines.append(
            "- The browser is hidden. Browser tools will ask the user to "
            "open it before they run.")
    return lines


def _current_context(window, mode):
    lines = ["# Current context"]
    lines.extend(_project_context(window, mode))
    lines.extend(_browser_context(window))
    return "\n".join(lines)


def build_system_prompt(window, mode="build", base=None):
    """The effective system prompt for the given mode.

    ``base`` lets the settings preview show an unsaved edit.  Normal callers
    omit it and get the stored override or the built-in default.
    """
    mode = _mode_name(mode)
    prompt = _base_prompt(window, mode, base=base).rstrip()
    context = _current_context(window, mode)
    return prompt + "\n\n" + context
