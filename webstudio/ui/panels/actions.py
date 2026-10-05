# -*- coding: utf-8 -*-
"""The actions panel, its rows, drag and drop, and action dialogs."""

from gi.repository import Gtk, Adw, GLib, Gdk, GObject

from webstudio.actions.render_state import diff_render_state, render_state
from webstudio.actions.ui.action_dialogs import AddActionDialog, EditActionDialog
from webstudio.actions.tree import ensure_action_ids, holds, walk_actions
from webstudio.app.command_history import trim_undo_stack
from webstudio.app.scroll_anchor import (
    capture_anchor, capture_host_anchor, restore_host_anchor, restored_value,
)
from webstudio.app.session import command_target
from webstudio.command_engine.engine import carry_out
from webstudio.command_engine.language import (
    SEPARATOR, CommandError, escape_piece,
)
from webstudio.ui.editor.actions import populate_action_level
from webstudio.ui.animation import scroll_child_into_view
from webstudio.ui.shell.errors import show_error_toast


def _detach_widget(widget):
    """Remove a widget from a list box row or a plain container."""
    parent = widget.get_parent()
    if parent is None:
        return False
    if isinstance(parent, Gtk.ListBoxRow):
        list_box = parent.get_parent()
        if isinstance(list_box, Gtk.ListBox):
            list_box.remove(parent)
            return True
        if hasattr(parent, "set_child"):
            parent.set_child(None)
            return True
        return False
    remover = getattr(parent, "remove", None)
    if callable(remover):
        remover(widget)
        return True
    return False


class ActionPanelMixin:
    def on_open_add_dialog(self, button):
        if self.is_running or self.refuse_edit():
            return
        self._pending_add_scroll_anchor = None
        self.active_parent_list = self.actions
        self.active_insert_index = None
        dialog = AddActionDialog(parent=self, on_action_selected=lambda: None)
        dialog.present()

    def add_child_to_block(self, block_obj):
        if self.is_running or self.refuse_edit():
            return
        # Make sure the block is open so the child being added (and its highlight
        # animation) is actually visible.
        block_obj["collapsed"] = False
        self._pending_add_scroll_anchor = None
        self.active_parent_list = block_obj.setdefault("children", [])
        self.active_insert_index = None
        dialog = AddActionDialog(parent=self, on_action_selected=lambda: None)
        dialog.present()

    def add_action_above(self, target_list, action_obj):
        """Insert a new action before ``action_obj`` in its own list."""
        try:
            index = target_list.index(action_obj)
        except ValueError:
            index = 0
        self._add_action_at(target_list, index)

    def add_action_below(self, target_list, action_obj):
        """Insert a new action after ``action_obj`` in its own list."""
        try:
            index = target_list.index(action_obj) + 1
        except ValueError:
            index = len(target_list)
        self._add_action_at(target_list, index)

    def _add_action_at(self, target_list, index):
        if self.is_running or self.refuse_edit():
            return
        self.active_parent_list = target_list
        self.active_insert_index = max(0, min(int(index), len(target_list)))
        # Opening the chooser can move focus, which in turn makes the list
        # scroll to the focused row.  Remember the viewport now and put it
        # back once the chooser is on screen; the action dialog restores the
        # same anchor after it inserts the new row.
        self._pending_add_scroll_anchor = capture_host_anchor(self)
        dialog = AddActionDialog(parent=self, on_action_selected=lambda: None)
        dialog.present()
        restore_host_anchor(self, self._pending_add_scroll_anchor)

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
        anchor = self._capture_action_scroll_anchor()
        self.push_undo_state()
        trim_undo_stack(self.undo_stack)
        try:
            target_list.remove(action_obj)
        except ValueError:
            pass
        if self._remove_action_row(action_obj):
            # Removing a row above the viewport shifts every later row up.
            # Put the row that owned the top edge back where it was.
            self._restore_action_scroll_anchor(anchor)
        else:
            self.rebuild_list_box()
        self._remember_rendered_state()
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

    def rebuild_list_box(self, preserve_scroll=True):
        ensure_action_ids(self.actions)
        anchor = (self._capture_action_scroll_anchor()
                  if preserve_scroll else None)
        while child := self.list_box.get_first_child():
            self.list_box.remove(child)

        # While running, force the ancestors of the highlighted action open so the
        # pulse animation is actually on screen.  The stored `collapsed` state is
        # left untouched (this is a display-only override).
        self.running_ancestors = self._compute_running_ancestors() if self.is_running else set()
        self.current_running_widget = None
        self.action_row_widgets = {}
        self.action_row_labels = {}
        self.action_children_widgets = {}

        populate_action_level(self, self.actions, self.list_box, level=0)
        self._remember_rendered_state()
        if anchor is not None:
            self._restore_action_scroll_anchor(anchor)

    # -- targeted row updates ------------------------------------------------ #
    def _action_row_bounds(self):
        """Visible-row bounds relative to the list box, in display order."""
        rows = getattr(self, "action_row_widgets", None) or {}
        bounds = []

        def walk(items):
            for action_obj in items or []:
                entry = rows.get(id(action_obj))
                if entry is not None:
                    try:
                        ok, rect = entry[0].compute_bounds(self.list_box)
                    except Exception:
                        ok, rect = False, None
                    if ok and rect is not None:
                        top = float(rect.origin.y)
                        bounds.append((
                            str(action_obj.get("id") or ""),
                            top, top + float(rect.size.height)))
                children = action_obj.get("children")
                if isinstance(children, list):
                    walk(children)

        walk(self.actions)
        return bounds

    def _capture_action_scroll_anchor(self):
        scrolled = getattr(self, "list_scrolled", None)
        if scrolled is None:
            return None
        adjustment = scrolled.get_vadjustment()
        if adjustment is None:
            return None
        return capture_anchor(
            self._action_row_bounds(), adjustment.get_value())

    def _restore_action_scroll_anchor(self, anchor):
        scrolled = getattr(self, "list_scrolled", None)
        if scrolled is None:
            return

        def restore():
            adjustment = scrolled.get_vadjustment()
            if adjustment is not None:
                adjustment.set_value(restored_value(
                    self._action_row_bounds(), anchor,
                    adjustment.get_lower(), adjustment.get_upper(),
                    adjustment.get_page_size()))
            return False

        GLib.idle_add(restore)

    def _remember_rendered_state(self):
        self._rendered_action_state = render_state(self.actions)
        objects = {}
        for action_obj, _parent, _depth in walk_actions(self.actions):
            objects[str(action_obj.get("id") or "")] = action_obj
        self._rendered_action_objects = objects

    def _action_by_id(self, action_id):
        for action_obj, _parent, _depth in walk_actions(self.actions):
            if str(action_obj.get("id") or "") == action_id:
                return action_obj
        return None

    def _find_action_location(self, target):
        """The list, nesting level, parent action and index of ``target``."""
        def walk(items, level, parent):
            for index, action_obj in enumerate(items or []):
                if action_obj is target:
                    return items, level, parent, index
                children = action_obj.get("children")
                if isinstance(children, list):
                    found = walk(children, level + 1, action_obj)
                    if found is not None:
                        return found
            return None

        return walk(self.actions, 0, None)

    def _action_container(self, level, parent_action):
        if level <= 0:
            return self.list_box
        containers = getattr(self, "action_children_widgets", None) or {}
        return containers.get(id(parent_action))

    def _insert_widget_before(self, container, anchor, widget):
        if container is None:
            return False
        if isinstance(container, Gtk.ListBox):
            # Gtk.ListBox wraps plain children in Gtk.ListBoxRow, so the
            # widget stored in action_row_widgets is the row's child rather
            # than the row itself.
            anchor_row = anchor
            parent = anchor.get_parent() if anchor is not None else None
            if (isinstance(parent, Gtk.ListBoxRow)
                    and parent.get_parent() is container):
                anchor_row = parent
            position = 0
            child = container.get_first_child()
            while child is not None and child is not anchor_row:
                position += 1
                child = child.get_next_sibling()
            container.insert(widget, position)
            return True
        previous = anchor.get_prev_sibling() if anchor is not None else None
        if previous is not None:
            container.insert_child_after(widget, previous)
        else:
            container.prepend(widget)
        return True

    def _forget_action_rows(self, action_obj):
        rows = getattr(self, "action_row_widgets", None) or {}
        labels = getattr(self, "action_row_labels", None) or {}
        containers = getattr(self, "action_children_widgets", None) or {}
        rows.pop(id(action_obj), None)
        containers.pop(id(action_obj), None)
        for child in action_obj.get("children") or []:
            self._forget_action_rows(child)
        labels.clear()

    def _remove_action_row(self, action_obj):
        rows = getattr(self, "action_row_widgets", None) or {}
        entry = rows.get(id(action_obj))
        if entry is None:
            return False
        wrapper = entry[0]
        if not _detach_widget(wrapper):
            return False
        self._forget_action_rows(action_obj)
        return True

    def _build_action_row(self, action_obj, action_list, level):
        temp = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        populate_action_level(
            self, action_list, temp, level, only=action_obj)
        wrapper = temp.get_first_child()
        if wrapper is not None:
            temp.remove(wrapper)
        return wrapper

    def _refresh_action_row(self, action_obj):
        rows = getattr(self, "action_row_widgets", None) or {}
        entry = rows.get(id(action_obj))
        if entry is None:
            return False
        old_wrapper = entry[0]
        parent = old_wrapper.get_parent()
        if parent is None:
            return False
        container = parent
        if isinstance(parent, Gtk.ListBoxRow):
            list_box = parent.get_parent()
            if isinstance(list_box, Gtk.ListBox):
                container = list_box
        location = self._find_action_location(action_obj)
        if location is None:
            return False
        action_list, level, _parent_action, _index = location
        self._forget_action_rows(action_obj)
        new_wrapper = self._build_action_row(action_obj, action_list, level)
        if new_wrapper is None:
            return False
        self._insert_widget_before(container, old_wrapper, new_wrapper)
        _detach_widget(old_wrapper)
        return True

    def _insert_action_row(self, action_obj):
        location = self._find_action_location(action_obj)
        if location is None:
            return False
        action_list, level, parent_action, index = location
        container = self._action_container(level, parent_action)
        if container is None:
            return False
        new_wrapper = self._build_action_row(action_obj, action_list, level)
        if new_wrapper is None:
            return False
        next_wrapper = None
        rows = getattr(self, "action_row_widgets", None) or {}
        for later in action_list[index + 1:]:
            entry = rows.get(id(later))
            if entry is not None:
                next_wrapper = entry[0]
                break
        if next_wrapper is None:
            container.append(new_wrapper)
        else:
            self._insert_widget_before(container, next_wrapper, new_wrapper)
        return True

    def refresh_action_row(self, action_obj):
        """Repaint a single row, falling back to a full rebuild."""
        if self._refresh_action_row(action_obj):
            self._remember_rendered_state()
            return True
        self.rebuild_list_box()
        return False

    def refresh_action_tree(self):
        """Apply a command's change to just the affected rows when possible."""
        ensure_action_ids(self.actions)
        before = getattr(self, "_rendered_action_state", None)
        if before is None:
            self.rebuild_list_box()
            return
        after = render_state(self.actions)
        diff = diff_render_state(before, after)
        if not (diff.added or diff.removed or diff.edited
                or diff.structure_changed):
            self._rendered_action_state = after
            return
        if (diff.structure_changed or len(diff.added) > 1
                or len(diff.removed) > 1 or len(diff.edited) > 1):
            self.rebuild_list_box()
            return
        anchor = self._capture_action_scroll_anchor()
        if diff.added and not diff.removed and not diff.edited:
            action_obj = self._action_by_id(diff.added[0])
            if action_obj is not None and self._insert_action_row(action_obj):
                self._remember_rendered_state()
                self._restore_action_scroll_anchor(anchor)
                return
        elif diff.removed and not diff.added and not diff.edited:
            old_objects = getattr(self, "_rendered_action_objects", None) or {}
            action_obj = old_objects.get(diff.removed[0])
            if action_obj is not None and self._remove_action_row(action_obj):
                self._remember_rendered_state()
                self._restore_action_scroll_anchor(anchor)
                return
        elif not diff.added and not diff.removed and len(diff.edited) == 1:
            action_obj = self._action_by_id(diff.edited[0])
            if action_obj is not None and self._refresh_action_row(action_obj):
                self._remember_rendered_state()
                self._restore_action_scroll_anchor(anchor)
                return
        self.rebuild_list_box()

    def clear_running_highlight(self):
        """Remove every ``running-action`` class and restore each row title."""
        rows = getattr(self, "action_row_widgets", None) or {}
        for _wrapper, row_box, title_lbl, base_title in rows.values():
            if row_box.has_css_class("running-action"):
                row_box.remove_css_class("running-action")
            if title_lbl.get_label() != base_title:
                title_lbl.set_label(base_title)
        self.current_running_widget = None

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

        # A row's class lives on ``row_box`` while the map stores the wrapper,
        # so clearing the wrapper alone left the old row highlighted.
        self.clear_running_highlight()
        row_box.add_css_class("running-action")
        title_lbl.set_label("⚡ [RUNNING] " + base_title)
        self.current_running_widget = row_box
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
            carry_out(command_target(self), line)
        except CommandError as exc:
            self.flash_action = None
            show_error_toast(self, str(exc))
            return False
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
