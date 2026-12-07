# -*- coding: utf-8 -*-
"""The editor and the subflows stored inside the open project.

A project's local subflows are part of its document.  This mixin makes them
visible to everything that reads ``window.subflows`` (runs, dialogs, the AI
tools), lets one be opened in the editor in place of the workflow, and keeps
the two apart while it is open: the workflow waits in a stash, together with
its undo history, until the user goes back.
"""

import copy

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw

from isoxya.app.session import command_target
from isoxya.graph import extract, subflow_ops
from isoxya.graph.edit import GraphEditError
from isoxya.projects.core.local_subflows import (
    find_local, is_local, unique_name, visible_subflows,
)
from isoxya.projects.core.subflows import find_subflow


class WindowLocalSubflowsMixin:
    # -- what a call can name ---------------------------------------------------- #
    @property
    def subflows(self):
        """This project's own subflows."""
        return visible_subflows(getattr(self, "local_subflows", None))

    @subflows.setter
    def subflows(self, value):
        self.local_subflows = [
            item for item in (value or []) if is_local(item)]

    @property
    def active_local_subflow(self):
        """The name of the local subflow being edited, or ``""``."""
        return str(getattr(self, "_active_local", "") or "")

    def editing_subflow(self):
        """Whether the editor shows one of the project's subflows."""
        return bool(self.active_local_subflow)

    def subflow_title(self):
        """The name shown for what is being edited."""
        return self.active_local_subflow or self.project_name()

    # -- the document being saved ---------------------------------------------- #
    def _active_local_record(self):
        return find_local(getattr(self, "local_subflows", None),
                          self.active_local_subflow)

    def sync_active_local(self):
        """Copy what the editor holds back into the subflow being edited."""
        record = self._active_local_record()
        if record is None:
            return
        record["actions"] = self.actions
        record["variables"] = self.variables
        record["subflow_inputs"] = (
            list(self.subflow_inputs)
            if self.subflow_inputs is not None else None)
        record["subflow_description"] = str(
            getattr(self, "subflow_description", "") or "")
        record["subflow_input_descriptions"] = dict(
            getattr(self, "subflow_input_descriptions", {}) or {})
        record["subflow_tab_mode"] = getattr(self, "subflow_tab_mode", None)
        record["subflow_tab_profile"] = getattr(
            self, "subflow_tab_profile", None)
        record["subflow_resolution"] = getattr(
            self, "subflow_resolution", None)

    def main_document(self):
        """The workflow of the project itself, even while a subflow is open."""
        stash = getattr(self, "_local_stash", None)
        if stash is not None:
            return stash
        return {
            "actions": self.actions,
            "variables": self.variables,
            "subflow_inputs": getattr(self, "subflow_inputs", None),
            "subflow_description": getattr(self, "subflow_description", ""),
            "subflow_input_descriptions": getattr(
                self, "subflow_input_descriptions", {}),
            "subflow_tab_mode": getattr(self, "subflow_tab_mode", None),
            "subflow_tab_profile": getattr(self, "subflow_tab_profile", None),
            "subflow_resolution": getattr(self, "subflow_resolution", None),
        }

    def local_subflow_snapshot(self):
        """A copy of the local subflows that a worker can write safely."""
        from isoxya.app.clone import clone_data

        self.sync_active_local()
        return [dict(record,
                     actions=clone_data(record.get("actions") or []),
                     variables=copy.deepcopy(record.get("variables") or {}))
                for record in getattr(self, "local_subflows", None) or []]

    def restore_local_subflows(self, records):
        """Put back the subflows an undo or redo step remembered.

        While a subflow is open, what the editor holds is the subflow's
        workflow, so the restored record is pointed at it.
        """
        if records is None:
            return
        self.local_subflows = records
        record = self._active_local_record()
        if record is not None:
            record["actions"] = self.actions
            record["variables"] = self.variables

    def reset_local_context(self):
        """Forget any open subflow, for when a different project replaces
        the document."""
        self._local_stash = None
        self._active_local = ""

    # -- opening and leaving one ----------------------------------------------- #
    def open_local_subflow(self, name):
        """Show a local subflow in the editor.  Returns whether it opened."""
        if getattr(self, "is_running", False):
            return False
        record = find_local(getattr(self, "local_subflows", None), name)
        if record is None:
            return False
        if self.active_local_subflow:
            self.sync_active_local()
        else:
            self._local_stash = {
                "actions": self.actions,
                "variables": self.variables,
                "subflow_inputs": getattr(self, "subflow_inputs", None),
                "subflow_description": getattr(
                    self, "subflow_description", ""),
                "subflow_input_descriptions": getattr(
                    self, "subflow_input_descriptions", {}),
                "subflow_tab_mode": getattr(self, "subflow_tab_mode", None),
                "subflow_tab_profile": getattr(
                    self, "subflow_tab_profile", None),
                "subflow_resolution": getattr(
                    self, "subflow_resolution", None),
                "undo": self.undo_stack,
                "redo": self.redo_stack,
                "context": self.editor_context,
                "subflow_id": getattr(self, "active_subflow_id", None),
            }
        self._active_local = record["name"]
        self.editor_context = "subflow"
        self.active_subflow_id = record["name"]
        self.actions = record["actions"]
        self.variables = record["variables"]
        self.subflow_inputs = record.get("subflow_inputs")
        self.subflow_description = record.get("subflow_description") or ""
        self.subflow_input_descriptions = dict(
            record.get("subflow_input_descriptions") or {})
        self.subflow_tab_mode = record.get("subflow_tab_mode")
        self.subflow_tab_profile = record.get("subflow_tab_profile")
        self.subflow_resolution = record.get("subflow_resolution")
        self.undo_stack = []
        self.redo_stack = []
        self._after_document_swap()
        return True

    def leave_local_subflow(self):
        """Go back from a local subflow to the project's workflow."""
        stash = getattr(self, "_local_stash", None)
        if stash is None or not self.active_local_subflow:
            return False
        if getattr(self, "is_running", False):
            return False
        self.sync_active_local()
        self.actions = stash["actions"]
        self.variables = stash["variables"]
        self.subflow_inputs = stash["subflow_inputs"]
        self.subflow_description = stash["subflow_description"]
        self.subflow_input_descriptions = stash["subflow_input_descriptions"]
        self.subflow_tab_mode = stash["subflow_tab_mode"]
        self.subflow_tab_profile = stash["subflow_tab_profile"]
        self.subflow_resolution = stash["subflow_resolution"]
        self.undo_stack = stash["undo"]
        self.redo_stack = stash["redo"]
        self.editor_context = stash["context"]
        self.active_subflow_id = stash["subflow_id"]
        self._local_stash = None
        self._active_local = ""
        self._after_document_swap()
        return True

    def _after_document_swap(self):
        """Redraw everything that shows the workflow or its variables."""
        self.runtime_variables = copy.deepcopy(self.variables)
        self.flash_action = None
        self.last_focused_action = None
        self.active_parent_list = None
        self.clipboard_action = None
        graph = getattr(self, "graph_view", None)
        if graph is not None:
            graph.reset_view()
        self.rebuild_var_list()
        try:
            self.rebuild_list_box(preserve_scroll=False)
        except TypeError:
            self.rebuild_list_box()
        stack = getattr(self, "main_stack", None)
        if stack is not None:
            stack.set_visible_child_name("list" if self.actions else "empty")
        self.refresh_project_settings()
        self.refresh_subflow_banner()
        self.invalidate_subflow_panel()
        apply_viewport_resolution = getattr(
            self, "_apply_browser_viewport_resolution", None)
        if callable(apply_viewport_resolution):
            apply_viewport_resolution()

    # -- from a call to its subflow --------------------------------------------- #
    def open_subflow(self, reference):
        """Open the subflow a call names.  Returns whether it opened."""
        if getattr(self, "is_running", False):
            return False
        subflow = find_subflow(self.subflows, reference)
        if subflow is None or not is_local(subflow):
            return False
        return self.open_local_subflow(subflow["name"])

    def back_from_subflow(self):
        """Return to the project from whichever subflow is open."""
        if self.active_local_subflow:
            return self.leave_local_subflow()
        return self.switch_back_to_project()

    # -- what the user sees: a banner, a menu and three questions ------------------- #
    def _subflow_toast(self, message):
        overlay = getattr(self, "toast_overlay", None)
        if overlay is not None:
            overlay.add_toast(Adw.Toast.new(str(message)))

    def build_subflow_banner(self):
        """The bar that says a subflow is open instead of the workflow."""
        banner = Adw.Banner()
        banner.set_button_label("Back to Project")
        banner.connect("button-clicked", lambda _b: self.back_from_subflow())
        self.subflow_banner = banner
        self.refresh_subflow_banner()
        return banner

    def refresh_subflow_banner(self):
        banner = getattr(self, "subflow_banner", None)
        if banner is None:
            return
        name = self.active_local_subflow
        banner.set_title(f"Editing the subflow \u201c{name}\u201d" if name
                         else "")
        banner.set_revealed(bool(name))

    # -- making, renaming, extracting ------------------------------------------------- #
    def new_subflow(self):
        """Ask for a name, then make an empty subflow and open it."""
        from isoxya.ui.graph.dialogs import ask_text

        suggestion = unique_name(
            getattr(self, "local_subflows", None) or [], "Subflow")

        def make(name):
            try:
                record = subflow_ops.create_local(command_target(self), name)
            except GraphEditError as exc:
                self._subflow_toast(exc)
                return
            self.open_local_subflow(record["name"])

        ask_text(self, "New Subflow",
                 "A subflow is a set of actions you can call from anywhere "
                 "in this project. You can add its actions next.",
                 suggestion, "Create", make)

    def extract_to_subflow(self, ids, on_done=None):
        """Ask for a name, then move the actions into a new subflow.

        ``on_done(call)`` runs with the ``Call_Subflow`` that took their place.
        """
        from isoxya.ui.graph.dialogs import ask_text

        target = command_target(self)
        suggestion = unique_name(target.local_subflows, "Subflow")
        try:
            result, _pieces = extract.plan(target, ids, suggestion)
        except GraphEditError as exc:
            self._subflow_toast(exc)
            return
        count = len(ids)
        body = (
            f"{count} action{'s' if count != 1 else ''} will move into a "
            "new subflow of this project and a call will take their "
            "place.\n\n"
            f"Passed in: {', '.join(result.inputs) or 'nothing'}\n"
            f"Handed back: {', '.join(result.outputs) or 'nothing'}")
        if result.warnings:
            body += "\n\n" + " ".join(result.warnings)

        def run(name):
            try:
                done, call = extract.extract_to_local(
                    command_target(self), ids, name)
            except GraphEditError as exc:
                self._subflow_toast(exc)
                return
            self._subflow_toast(f'Moved into the subflow \u201c{done.name}\u201d.')
            if on_done is not None:
                on_done(call)

        ask_text(self, "Extract to Subflow", body, suggestion, "Extract", run)

    def rename_subflow(self, name):
        from isoxya.ui.graph.dialogs import ask_text

        def run(new):
            try:
                count = subflow_ops.rename_local(command_target(self), name,
                                                 new)
            except GraphEditError as exc:
                self._subflow_toast(exc)
                return
            self.refresh_subflow_banner()
            self._subflow_toast(
                f"Renamed. {count} call{'s' if count != 1 else ''} updated."
                if count else "Renamed.")

        ask_text(self, "Rename Subflow",
                 "Every action that calls it will use the new name.",
                 name, "Rename", run)

    def delete_unused_subflows(self):
        try:
            count = subflow_ops.delete_unused(command_target(self))
        except GraphEditError as exc:
            self._subflow_toast(exc)
            return
        self._subflow_toast(f"Removed {count} unused subflow"
                            f"{'s' if count != 1 else ''}.")
