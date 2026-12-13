# -*- coding: utf-8 -*-
"""The open session as the command engine sees it.

During the UI-shell migration the window still owns the project's data.  This
adapter is the one place that connects the window to the command engine, so
handlers never import GTK and the window can later be replaced by a
ProjectState owner without changing the engine.
"""

from isoxya.actions.tree import ensure_action_ids


class WindowCommandTarget:
    """A command target backed by the open window and its project."""

    def __init__(self, window):
        self._window = window

    @property
    def actions(self):
        return self._window.actions

    @actions.setter
    def actions(self, value):
        self._window.actions = value

    @property
    def variables(self):
        return self._window.variables

    @variables.setter
    def variables(self, value):
        self._window.variables = value

    @property
    def variable_meta(self):
        """The live registry: the graph, save and undo all read it here."""
        from isoxya.variables import registry as variable_registry
        registry = getattr(self._window, "variable_meta", None)
        if registry is None:
            registry = variable_registry.from_values(
                getattr(self._window, "variables", None) or {})
            self._window.variable_meta = registry
            # A project opened before transient values were registered can
            # still hold @__value_N references.  Give them their entries now.
            from isoxya.graph.wiring import restore_transient_references
            restore_transient_references(
                getattr(self._window, "actions", None) or [], registry)
        return registry

    @variable_meta.setter
    def variable_meta(self, value):
        self._window.variable_meta = value

    @property
    def view_state(self):
        """The live graph view state, shared with the canvas."""
        from isoxya.graph.view_state import empty_document
        state = getattr(self._window, "view_state", None)
        if state is None:
            state = empty_document()
            self._window.view_state = state
        return state

    @view_state.setter
    def view_state(self, value):
        self._window.view_state = value

    @property
    def subflows(self):
        return getattr(self._window, "subflows", [])

    @subflows.setter
    def subflows(self, value):
        self._window.subflows = value

    @property
    def project_inputs(self):
        return getattr(self._window, "project_inputs", [])

    @project_inputs.setter
    def project_inputs(self, value):
        self._window.project_inputs = value

    @property
    def project_outputs(self):
        return getattr(self._window, "project_outputs", [])

    @project_outputs.setter
    def project_outputs(self, value):
        self._window.project_outputs = value

    @property
    def webdriver_config(self):
        return self._window.webdriver_config

    @webdriver_config.setter
    def webdriver_config(self, value):
        self._window.webdriver_config = value

    @property
    def state_file_path(self):
        return self._window.state_file_path

    @state_file_path.setter
    def state_file_path(self, value):
        self._window.state_file_path = value

    @property
    def project_locked(self):
        return bool(getattr(self._window, "project_locked", False))

    @project_locked.setter
    def project_locked(self, value):
        self._window.project_locked = bool(value)

    @property
    def local_subflows(self):
        """The subflows stored in the project, as the live list."""
        records = getattr(self._window, "local_subflows", None)
        if records is None:
            records = self._window.local_subflows = []
        return records

    @property
    def document_actions(self):
        """The project's own workflow, even while a subflow is open."""
        main = getattr(self._window, "main_document", None)
        if callable(main):
            return [main()["actions"]]
        return [self._window.actions]

    @property
    def active_local_subflow(self):
        return str(getattr(self._window, "active_local_subflow", "") or "")

    @property
    def active_subflow_id(self):
        return getattr(self._window, "active_subflow_id", None)

    @active_subflow_id.setter
    def active_subflow_id(self, value):
        self._window.active_subflow_id = value

    def rename_active_local(self, name):
        self._window._active_local = name

    @property
    def undo_stack(self):
        return self._window.undo_stack

    @property
    def redo_stack(self):
        return self._window.redo_stack

    @property
    def clipboard_action(self):
        return self._window.clipboard_action

    @clipboard_action.setter
    def clipboard_action(self, value):
        self._window.clipboard_action = value

    @property
    def flash_action(self):
        return getattr(self._window, "flash_action", None)

    @flash_action.setter
    def flash_action(self, value):
        self._window.flash_action = value

    @property
    def is_running(self):
        return bool(getattr(self._window, "is_running", False))

    @property
    def webdriver_config(self):
        return getattr(self._window, "webdriver_config", None) or {}

    @property
    def ai_config(self):
        return getattr(self._window, "ai_config", None) or {}

    @property
    def has_unsaved_changes(self):
        return bool(getattr(self._window, "has_unsaved_changes", False))

    @property
    def editor_context(self):
        return str(getattr(self._window, "editor_context", "project"))

    @property
    def main_project_path(self):
        return getattr(self._window, "_main_project_path", None)

    @property
    def subflow_inputs(self):
        return getattr(self._window, "subflow_inputs", None)

    @subflow_inputs.setter
    def subflow_inputs(self, value):
        self._window.subflow_inputs = value

    @property
    def subflow_description(self):
        return getattr(self._window, "subflow_description", "")

    @subflow_description.setter
    def subflow_description(self, value):
        self._window.subflow_description = str(value or "")

    @property
    def subflow_input_descriptions(self):
        return getattr(self._window, "subflow_input_descriptions", {})

    @subflow_input_descriptions.setter
    def subflow_input_descriptions(self, value):
        self._window.subflow_input_descriptions = dict(value or {})

    @property
    def subflow_tab_mode(self):
        return getattr(self._window, "subflow_tab_mode", None)

    @subflow_tab_mode.setter
    def subflow_tab_mode(self, value):
        self._window.subflow_tab_mode = value

    @property
    def subflow_tab_profile(self):
        return getattr(self._window, "subflow_tab_profile", None)

    @subflow_tab_profile.setter
    def subflow_tab_profile(self, value):
        self._window.subflow_tab_profile = value

    @property
    def subflow_resolution(self):
        return getattr(self._window, "subflow_resolution", None)

    @subflow_resolution.setter
    def subflow_resolution(self, value):
        self._window.subflow_resolution = value

    def switch_to_subflow(self, reference):
        return self._window.switch_to_subflow(reference)

    def switch_back_to_project(self):
        return self._window.switch_back_to_project()

    def refresh_subflow_state(self):
        refresh = getattr(self._window, "_refresh_subflow_state", None)
        if callable(refresh):
            refresh()

    def project_name(self):
        getter = getattr(self._window, "project_name", None)
        return str(getter() or "") if callable(getter) else ""

    def edits_locked(self):
        return bool(self._window.edits_locked())

    def push_undo_state(self):
        return self._window.push_undo_state()

    def confirm_transient_reuse(self, names):
        """Ask the window before a transient value gains another reader."""
        confirm = getattr(self._window, "confirm_transient_reuse", None)
        if not callable(confirm):
            return True
        return bool(confirm(list(names or ())))

    def sync_variable_library(self, cleanup=True):
        """Bring the registry in line with the references now in the tree."""
        from isoxya.graph.wiring import (
            cleanup_orphans, restore_transient_references,
        )
        from isoxya.variables import library
        registry = getattr(self._window, "variable_meta", None)
        if registry is None:
            registry = []
            self._window.variable_meta = registry
        actions = getattr(self._window, "actions", None) or []
        restore_transient_references(actions, registry, cleanup=cleanup)
        if cleanup:
            cleanup_orphans(None, registry, actions)
        registry[:] = library.reconcile(
            actions, registry, getattr(self._window, "variables", None) or {})
        return registry

    def command_changed(self, variables=False):
        # Every command is an edit boundary: ids must be stable and unique
        # before a graph is built or a run starts reading the same tree.
        ensure_action_ids(self._window.actions)
        # A batch may briefly create one end of a generated wire before the
        # other.  Do not treat that half-wire as an orphan between commands;
        # the matching end arrives later in the same batch.
        depth = getattr(self._window, "_command_batch_depth", 0)
        self.sync_variable_library(cleanup=depth <= 0)
        return self._window.command_changed(variables=variables)

    def begin_command_batch(self):
        begin = getattr(self._window, "begin_command_batch", None)
        if callable(begin):
            begin()

    def end_command_batch(self):
        end = getattr(self._window, "end_command_batch", None)
        depth = getattr(self._window, "_command_batch_depth", 0)
        if depth <= 1:
            # The batch is complete: both ends of every generated wire exist.
            self.sync_variable_library()
        if callable(end):
            end()

    def start_run_request(self, request, on_finish=None):
        return self._window.start_run_request(
            request, on_finish=on_finish)

    def start_test_run(self, actions, label="", on_finish=None):
        return self._window.start_test_run(
            actions, label=label, on_finish=on_finish)

    def stop_test_run(self):
        return self._window.stop_test_run()

    def stop_run_from_command(self):
        return self._window.stop_run_from_command()

    def save_app_state(self):
        return self._window.save_app_state()

    def record_command_history(self, command, text, message, undo_before):
        return self._window.record_command_history(
            command, text, message, undo_before)

    def perform_undo(self, announce=True):
        return self._window.perform_undo(announce=announce)

    def perform_redo(self, announce=True):
        return self._window.perform_redo(announce=announce)

    def apply_project_lock(self):
        return self._window.apply_project_lock()

    def rename_current_project(self, new_name):
        return self._window.rename_current_project(new_name)

    def on_project_settings_saved(self, new_config):
        return self._window.on_project_settings_saved(new_config)

    def refresh_project_settings(self):
        refresh = getattr(self._window, "refresh_project_settings", None)
        if callable(refresh):
            try:
                refresh()
            except Exception:
                pass


def command_target(window):
    """The command target of a window, cached for its lifetime."""
    target = getattr(window, "_command_target", None)
    if target is None:
        target = WindowCommandTarget(window)
        window._command_target = target
    return target
