# -*- coding: utf-8 -*-
"""What each keyboard shortcut does in the editor window.

Every function takes the window and returns ``False`` when it had nothing to
do, so the key can still reach the widget that has the focus.  The keys that
trigger them come from :mod:`webstudio.app.shortcut_registry`.
"""

import weakref

from webstudio.app import shortcut_registry as registry
from webstudio.command_engine.language import SEPARATOR


def _editing_allowed(window):
    """Editing shortcuts do nothing while a run owns the project."""
    return not getattr(window, "is_running", False)


def _call(window, name, *args):
    method = getattr(window, name, None)
    if not callable(method):
        return False
    method(*args)
    return True


# -- general ---------------------------------------------------------------- #

def command_palette(window):
    return _call(window, "toggle_command_palette")


def open_settings(window):
    """Settings is one window: the shortcut opens it, and closes it again."""
    settings = getattr(window, "_settings_window", None)
    if settings is not None:
        try:
            if settings.get_visible():
                settings.close()
                return True
        except Exception:
            pass
    return _call(window, "open_settings_window")


def show_shortcuts(window):
    return _call(window, "open_settings_window", "shortcuts")


def open_projects(window):
    return _call(window, "open_project_manager_window")


def save(window):
    return _call(window, "run_edit_command", "edit\\save")


# -- editing ---------------------------------------------------------------- #

def undo(window):
    if not _editing_allowed(window):
        return False
    return _call(window, "run_edit_command", "edit\\undo")


def redo(window):
    if not _editing_allowed(window):
        return False
    return _call(window, "run_edit_command", "edit\\redo")


def copy_action(window):
    if not _editing_allowed(window):
        return False
    action = getattr(window, "last_focused_action", None)
    action_id = str(action.get("id") or "") if action else ""
    if action_id:
        line = SEPARATOR.join(("edit", "copy_to_clipboard", action_id))
        window.run_edit_command(line)
    return True


def paste_action(window):
    if not _editing_allowed(window):
        return False
    target = getattr(window, "active_parent_list", None)
    if target is None:
        target = window.actions
    window.run_edit_command("edit\\paste", context={"target_list": target})
    return True


def add_action(window):
    if not _editing_allowed(window):
        return False
    return _call(window, "on_open_add_dialog", None)


def delete_action(window):
    if not _editing_allowed(window):
        return False
    action = getattr(window, "last_focused_action", None)
    finder = getattr(window, "_find_action_location", None)
    if action is None or not callable(finder):
        return False
    location = finder(action)
    if location is None:
        return False
    window.delete_action(location[0], action)
    return True


def toggle_breakpoint(window):
    action = getattr(window, "last_focused_action", None)
    if action is None:
        return False
    window.toggle_breakpoint(action)
    return True


# -- running ---------------------------------------------------------------- #

def _debug_paused(window):
    return (getattr(window, "is_running", False)
            and getattr(window, "debug_paused_path", None) is not None)


def run(window):
    """Start the automation, or continue it when it is paused."""
    if _debug_paused(window):
        window._debug_step("continue")
        return True
    if getattr(window, "is_running", False):
        return False
    if getattr(window, "run_complete", False):
        return _call(window, "on_play_again_clicked", None)
    return _call(window, "on_play_stop_clicked", None)


def stop(window):
    running = (getattr(window, "is_running", False)
               or getattr(window, "run_failed_pending", False))
    if not running:
        return False
    return _call(window, "on_play_stop_clicked", None)


def _debug_step(mode):
    def step(window):
        if not _debug_paused(window):
            return False
        window._debug_step(mode)
        return True
    return step


def record(window):
    button = getattr(window, "record_btn", None)
    if button is None:
        return False
    window.on_record_clicked(button)
    return True


def toggle_journal(window):
    button = getattr(window, "expand_journal_btn", None)
    if button is None:
        return False
    window.on_expand_journal_clicked(button)
    return True


def toggle_history(window):
    button = getattr(window, "history_btn", None)
    if button is None:
        return False
    window.on_command_history_clicked(button)
    return True


# -- view ------------------------------------------------------------------- #

def _show_view(name):
    def show(window):
        return _call(window, "show_center_view", name)
    return show


def _show_library(page):
    def show(window):
        return _call(window, "show_library_view", page)
    return show


def quit_app(window):
    quit_completely = getattr(
        window.get_application(), "quit_completely", None)
    if not callable(quit_completely):
        return False
    quit_completely()
    return True


def focus_prompt(window):
    if not _call(window, "show_center_view", "ai"):
        return False
    field = getattr(window, "ai_input", None)
    if field is not None:
        field.grab_focus()
    return True


def toggle_library(window):
    return _call(window, "on_toggle_var_sidebar", None)


def toggle_browser(window):
    return _call(window, "on_toggle_browser_sidebar", None)


HANDLERS = {
    "command_palette": command_palette,
    "open_settings": open_settings,
    "show_shortcuts": show_shortcuts,
    "open_projects": open_projects,
    "save": save,
    "undo": undo,
    "redo": redo,
    "copy_action": copy_action,
    "paste_action": paste_action,
    "add_action": add_action,
    "delete_action": delete_action,
    "toggle_breakpoint": toggle_breakpoint,
    "run": run,
    "stop": stop,
    "debug_over": _debug_step("over"),
    "debug_into": _debug_step("into"),
    "debug_out": _debug_step("out"),
    "record": record,
    "toggle_journal": toggle_journal,
    "toggle_history": toggle_history,
    "view_configure": _show_view("configure"),
    "view_edit": _show_view("actions"),
    "view_prompt": _show_view("ai"),
    "quit": quit_app,
    "view_graph": _show_view("graph"),
    "view_library": _show_library("library"),
    "view_subflows": _show_library("subflows"),
    "focus_prompt": focus_prompt,
    "toggle_library": toggle_library,
    "toggle_browser": toggle_browser,
}

# The header buttons whose tooltip names their shortcut.
TOOLTIP_BUTTONS = (
    ("search_btn", "Search Commands", "command_palette"),
    ("settings_btn", "Settings", "open_settings"),
    ("projects_btn", "Project Manager", "open_projects"),
    ("var_sidebar_toggle_btn", "Show or Hide the Project Library",
     "toggle_library"),
    ("browser_sidebar_toggle_btn", "Show or Hide the Embedded Browser Sidebar",
     "toggle_browser"),
    ("view_configure_btn", "Configure this project", "view_configure"),
    ("view_edit_btn", "Edit actions", "view_edit"),
    ("view_graph_btn", "Arrange and connect actions", "view_graph"),
    ("view_prompt_btn", "Prompt the AI", "view_prompt"),
)


def apply_tooltips(window):
    """Write each button's shortcut into its tooltip, and keep it current."""
    for attribute, text, shortcut_id in TOOLTIP_BUTTONS:
        button = getattr(window, attribute, None)
        if button is None:
            continue
        accels = registry.accels_for(shortcut_id)
        label = registry.accel_label(accels[0]) if accels else ""
        button.set_tooltip_text(f"{text} ({label})" if label else text)


def watch_tooltips(window):
    """Refresh the tooltips whenever the user changes a shortcut."""
    reference = weakref.ref(window)

    def changed():
        target = reference()
        if target is None:
            return False
        apply_tooltips(target)
        return True

    registry.add_listener(changed)
    apply_tooltips(window)
