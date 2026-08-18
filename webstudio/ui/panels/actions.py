# -*- coding: utf-8 -*-
"""The actions panel, its rows, drag and drop, and action dialogs."""

from gi.repository import Gtk, Adw, GLib, Gdk, GObject

from webstudio.actions.ui.action_dialogs import AddActionDialog, EditActionDialog
from webstudio.actions.tree import ensure_action_ids, holds
from webstudio.app.command_history import trim_undo_stack
from webstudio.app.session import command_target
from webstudio.command_engine.engine import carry_out
from webstudio.command_engine.language import (
    SEPARATOR, CommandError, escape_piece,
)
from webstudio.ui.editor.actions import populate_action_level
from webstudio.ui.animation import scroll_child_into_view


class ActionPanelMixin:
    def on_open_add_dialog(self, button):
        if self.is_running or self.refuse_edit():
            return
        self.active_parent_list = self.actions
        dialog = AddActionDialog(parent=self, on_action_selected=lambda: None)
        dialog.present()

    def add_child_to_block(self, block_obj):
        if self.is_running or self.refuse_edit():
            return
        # Make sure the block is open so the child being added (and its highlight
        # animation) is actually visible.
        block_obj["collapsed"] = False
        self.active_parent_list = block_obj.setdefault("children", [])
        dialog = AddActionDialog(parent=self, on_action_selected=lambda: None)
        dialog.present()

    def toggle_breakpoint(self, action_obj, action_id=None, button=None):
        """Turn one action's breakpoint on or off.

        Breakpoints are debugging state and deliberately never enter the
        project file.  The controller of a running workflow is updated live,
        so a breakpoint can be added or removed without restarting the run.
        """
        action_id = str(action_id or (action_obj or {}).get("id") or "")
        if not action_id:
            return
        breakpoints = getattr(self, "breakpoints", None)
        if breakpoints is None:
            breakpoints = self.breakpoints = set()
        enabled = action_id not in breakpoints
        if enabled:
            breakpoints.add(action_id)
        else:
            breakpoints.discard(action_id)
        if button is not None:
            button.set_tooltip_text(
                "Remove breakpoint" if enabled else "Pause before this action")
        controller = getattr(self, "debug_controller", None)
        if controller is not None:
            controller.set_breakpoints(breakpoints)

    def delete_action(self, target_list, action_obj):
        if self.is_running or self.refuse_edit():
            return
        self.push_undo_state()
        trim_undo_stack(self.undo_stack)
        try:
            target_list.remove(action_obj)
        except ValueError:
            pass
        self.rebuild_list_box()
        self.save_app_state()
        if not self.actions:
            self.main_stack.set_visible_child_name("empty")

    def open_edit_dialog(self, action_obj):
        if self.is_running or self.refuse_edit():
            return
        # The dialog works on its own copy.  Saving writes a command line
        # for the command engine, which changes the live action in place;
        # cancelling therefore leaves it untouched.
        dialog = EditActionDialog(
            parent=self, action_item=action_obj, is_new=False)
        dialog.present()

    def rebuild_list_box(self):
        ensure_action_ids(self.actions)
        while child := self.list_box.get_first_child():
            self.list_box.remove(child)

        # While running, force the ancestors of the highlighted action open so the
        # pulse animation is actually on screen.  The stored `collapsed` state is
        # left untouched (this is a display-only override).
        self.running_ancestors = self._compute_running_ancestors() if self.is_running else set()
        self.current_running_widget = None
        self.action_row_widgets = {}
        self.action_row_labels = {}

        populate_action_level(self, self.actions, self.list_box, level=0)

    def _highlight_action_row(self, action):
        """Move the running highlight without rebuilding the whole list.

        Returns False when the action has no built, visible row.  The caller
        then rebuilds once so collapsed ancestors can open and build it.
        """
        rows = getattr(self, "action_row_widgets", None) or {}
        entry = rows.get(id(action))
        if entry is None:
            return False
        wrapper, row_box, title_lbl, base_title = entry
        if not wrapper.get_mapped():
            return False

        previous = getattr(self, "current_running_widget", None)
        if previous is not None and previous is not wrapper:
            previous.remove_css_class("running-action")
            old = (getattr(self, "action_row_labels", None) or {}).get(
                id(previous))
            if old is not None:
                old[0].set_label(old[1])
        row_box.add_css_class("running-action")
        title_lbl.set_label("⚡ [RUNNING] " + base_title)
        self.current_running_widget = wrapper
        return True

    def _compute_running_ancestors(self):
        ancestors = set()
        target = self.current_running_action
        if target is None:
            return ancestors

        def walk(lst):
            for obj in lst:
                if obj is target:
                    return True
                children = obj.get("children")
                if children and walk(children):
                    ancestors.add(id(obj))
                    return True
            return False

        walk(self.actions)
        return ancestors

    def scroll_to_running_action(self):
        """Smoothly bring the currently executing action into view."""
        widget = self.current_running_widget
        if widget is None:
            return False
        self._scroll_anim = scroll_child_into_view(self.list_scrolled, widget)
        return False

    def handle_drag_prepare(self, obj, lst):
        if self.edits_locked():
            # No drag may start from a locked project.
            return None
        self.dragged_item = obj
        value = GObject.Value(GObject.TYPE_PYOBJECT, obj)
        return Gdk.ContentProvider.new_for_value(value)

    def _drop_would_cycle(self, target_obj):
        """Whether dropping the dragged action on ``target_obj`` makes a loop.

        A block may not be put inside itself or one of its own descendants:
        the first drop would detach the subtree from the root and then make
        every later walk of the workflow recurse forever.
        """
        item = getattr(self, "dragged_item", None)
        return bool(
            item is not None
            and (item is target_obj or holds(item, target_obj))
        )

    def _drop_by_command(self, target_obj, place):
        """Put the dragged action where it was dropped, through a command.

        A drop and a palette line mean the same thing, so both go through the
        command engine: it validates the move, records one undo step, saves the
        project and repaints the list.
        """
        item = getattr(self, "dragged_item", None)
        if self.edits_locked() or item is None or self._drop_would_cycle(target_obj):
            return False
        item_id = str(item.get("id") or "")
        target_id = str(target_obj.get("id") or "")
        if not item_id or not target_id:
            return False

        if place == "inside":
            pieces = ("actions", "parent", item_id, target_id)
        else:
            pieces = ("actions", f"move_{place}", item_id, target_id)
        line = SEPARATOR.join(
            escape_piece(piece) for piece in pieces)

        self.flash_action = item
        try:
            message = carry_out(command_target(self), line)
        except CommandError as exc:
            self.flash_action = None
            self.toast_overlay.add_toast(Adw.Toast.new(str(exc)))
            return False
        if message:
            self.toast_overlay.add_toast(Adw.Toast.new(message))
        return True

    def handle_drop_above(self, target_list, target_obj, value):
        return self._drop_by_command(target_obj, "above")

    def handle_drop_below(self, target_list, target_obj, value):
        return self._drop_by_command(target_obj, "under")

    def handle_drop_center(self, target_obj, value):
        return self._drop_by_command(target_obj, "inside")

    def toggle_collapse(self, action_obj, holder=None):
        """Flip a block's collapsed flag.

        When the caller passes the per-row ``holder`` (with the ``revealer`` and
        ``btn`` it built) the change animates instead of rebuilding the list.
        """
        collapsed = not action_obj.get("collapsed", False)
        action_obj["collapsed"] = collapsed

        holder = holder or {}
        revealer = holder.get("revealer")
        if revealer is not None:
            if not collapsed and not holder.get("built", True):
                populate_action_level(
                    self, action_obj.get("children") or [],
                    holder["children_container"], holder["level"])
                holder["built"] = True
            revealer.set_transition_duration(220)
            revealer.set_reveal_child(not collapsed)

        btn = holder.get("btn")
        if btn is not None:
            btn.set_icon_name("pan-end-symbolic" if collapsed else "pan-down-symbolic")

        self.save_app_state()
