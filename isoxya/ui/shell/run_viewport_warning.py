# -*- coding: utf-8 -*-
"""Guard editor runs that use coordinate-dependent browser actions.

Coordinate actions are recorded against the project's fixed browser viewport
(1024x720 by default).  Running them while the browser is fitted to an
arbitrary panel size can send clicks and drags to the wrong place, so the
editor asks before starting such a run.
"""

from isoxya.actions.registry import (
    ACTION_SCHEMA, BROWSER_HARD_ACTIONS_GROUP,
)
from isoxya.actions.tree import iter_actions
from isoxya.projects.core.subflows import find_subflow
from isoxya.settings.project_resolution import (
    DEFAULT_PROJECT_HEIGHT, DEFAULT_PROJECT_WIDTH, project_resolution,
    resolution_label,
)


def _collect_hard_actions(actions, subflows, visited, names):
    for action in iter_actions(actions):
        name = str(action.get("name") or "")
        spec = ACTION_SCHEMA.get(name)
        if spec is not None and spec.group == BROWSER_HARD_ACTIONS_GROUP:
            if name not in names:
                names.append(name)
        if name != "Call_Subflow":
            continue
        subflow = find_subflow(subflows, action.get("subflow"))
        if subflow is None:
            continue
        marker = id(subflow)
        if marker in visited:
            continue
        visited.add(marker)
        _collect_hard_actions(
            subflow.get("actions") or [], subflows, visited, names)


def hard_action_names(actions, subflows=None):
    """Unique hard-action names used by a run, including called subflows."""
    names = []
    _collect_hard_actions(actions or [], subflows or [], set(), names)
    return tuple(names)


def all_hard_action_names(action_lists, subflows=None):
    """Unique hard-action names in any of ``action_lists`` or called subflows."""
    names = []
    visited = set()
    for actions in action_lists or ():
        _collect_hard_actions(
            actions or [], subflows or [], visited, names)
    return tuple(names)


def _viewport_resolution(host):
    resolver = getattr(host, "_browser_viewport_resolution", None)
    if callable(resolver):
        try:
            return resolver()
        except Exception:
            pass
    config = getattr(host, "webdriver_config", None)
    return project_resolution(config)


def viewport_warning_actions(host, actions, subflows=None):
    """Hard action names that need a warning for this host's viewport."""
    names = hard_action_names(actions, subflows)
    if not names:
        return ()
    current = getattr(host, "_current_browser_viewport_mode", None)
    if callable(current):
        mode = current()
    else:
        mode = getattr(host, "browser_viewport_mode", "panel")
    if mode == getattr(host, "VIEWPORT_FIXED", "fixed"):
        return ()
    return names


def present_viewport_warning(host, names, on_run):
    """Ask whether to switch viewports or run with the panel viewport."""
    if getattr(host, "_viewport_warning_open", False):
        return False
    host._viewport_warning_open = True
    from gi.repository import Adw

    width, height = _viewport_resolution(host)
    label = resolution_label(width, height)
    default = (width, height) == (
        DEFAULT_PROJECT_WIDTH, DEFAULT_PROJECT_HEIGHT)
    listed = "\n".join(f"• {name}" for name in names)
    if default:
        body = (
            "This automation uses browser actions from the hard actions "
            f"group:\n\n{listed}\n\n"
            "The fixed 1024 × 720 viewport is currently off. Actions that use "
            "coordinates may click, hover, or drag in the wrong place. Switch "
            "the viewport before running, or run anyway.")
    else:
        body = (
            "This automation uses browser actions from the hard actions "
            f"group:\n\n{listed}\n\n"
            f"The fixed {label} viewport is currently off. Actions that use "
            "coordinates may click, hover, or drag in the wrong place. Switch "
            "the viewport before running, or run anyway.")
    run_parent = getattr(host, "run_ui_parent", None)
    parent = run_parent() if callable(run_parent) else host
    dialog = Adw.MessageDialog(
        transient_for=parent,
        modal=True,
        heading="Use the Fixed Browser Viewport?",
        body=body,
    )
    dialog.add_response("cancel", "Cancel")
    dialog.add_response("run", "Run Anyway")
    if default:
        dialog.add_response("fixed", "Use 1024 × 720 and Run")
    else:
        dialog.add_response("fixed", f"Use {label} and Run")
    dialog.set_response_appearance(
        "fixed", Adw.ResponseAppearance.SUGGESTED)
    dialog.set_default_response("fixed")
    dialog.set_close_response("cancel")

    def on_response(dialog, response):
        host._viewport_warning_open = False
        dialog.destroy()
        if response in ("fixed", "run"):
            if response == "fixed":
                force_fixed = getattr(
                    host, "_force_fixed_browser_viewport", None)
                if callable(force_fixed):
                    force_fixed("hard browser actions")
            on_run()
            return
        notify = getattr(host, "_notify_run_ui_observer", None)
        if callable(notify):
            notify()

    dialog.connect("response", on_response)
    dialog.present()
    return True


__all__ = [
    "all_hard_action_names", "hard_action_names", "present_viewport_warning",
    "viewport_warning_actions",
]
