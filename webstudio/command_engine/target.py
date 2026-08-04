# -*- coding: utf-8 -*-
"""What the command engine needs from the window that owns a project.

The protocol keeps the engine headless: handlers receive this interface, not
the GTK window.  :mod:`webstudio.app.session` adapts the window to it.
"""

from typing import Any, Dict, List, Optional, Protocol, runtime_checkable


@runtime_checkable
class CommandTarget(Protocol):
    """The project data and actions a command can touch."""

    actions: List[dict]
    variables: Dict[str, Any]
    subflows: List[dict]
    project_inputs: List[dict]
    project_outputs: List[str]
    webdriver_config: Dict[str, Any]
    state_file_path: str
    project_locked: bool
    undo_stack: List[dict]
    redo_stack: List[dict]
    clipboard_action: Optional[dict]
    flash_action: Any
    is_running: bool
    has_unsaved_changes: bool
    editor_context: str
    main_project_path: Optional[str]
    subflow_inputs: Optional[List[str]]
    subflow_protected: Optional[bool]
    subflow_description: str
    subflow_input_descriptions: Dict[str, str]

    def project_name(self) -> str: ...
    def edits_locked(self) -> bool: ...
    def push_undo_state(self) -> None: ...
    def command_changed(self, variables: bool = False) -> None: ...
    def save_app_state(self) -> bool: ...
    def switch_to_subflow(self, reference: str) -> bool: ...
    def switch_back_to_project(self) -> bool: ...
    def refresh_subflows(self) -> None: ...
    def record_command_history(self, command, text, message,
                               undo_before) -> None: ...
    def perform_undo(self, announce: bool = True) -> bool: ...
    def perform_redo(self, announce: bool = True) -> bool: ...
    def apply_project_lock(self) -> None: ...
    def rename_current_project(self, new_name: str) -> bool: ...
    def on_project_settings_saved(self, new_config) -> bool: ...
    def refresh_project_settings(self) -> None: ...
