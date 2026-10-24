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
from webstudio.ui.editor.action_pages import (
    build_action_list, covering_limit, drop_pager, ensure_row_built,
    forget_page, insert_before, is_before_pager, page_for, page_of_widget,
    reset_limits, reset_pages, update_pager, load_more,
)
from webstudio.ui.editor.actions import populate_action_level
from webstudio.ui.animation import scroll_child_into_view
from webstudio.ui.shell.errors import show_error_toast

from webstudio.ui.icons import Icon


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
        hidden_page = None
        location = self._find_action_location(action_obj)
        if location is not None:
            page = page_for(self, location[0])
            if page is not None and page.zone(location[3]) == "gap":
                hidden_page = page
        self.push_undo_state()
        trim_undo_stack(self.undo_stack)
        try:
            target_list.remove(action_obj)
        except ValueError:
            pass
        if hidden_page is not None:
            # A hidden action has no row; only the pager's count changes.
            hidden_page.tail_start -= 1
            if hidden_page.hidden <= 0:
                drop_pager(self, hidden_page)
            else:
                update_pager(hidden_page)
        elif self._remove_action_row(action_obj):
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
        if self.current_running_action is not None:
            self.current_running_action = self._live_action(
                self.current_running_action)
        self.running_ancestors = self._compute_running_ancestors() if self.is_running else set()
        self.current_running_widget = None
        self.action_row_widgets = {}
        self.action_row_labels = {}
        self.action_children_widgets = {}
        reset_pages(self)
        if not preserve_scroll:
            # A different project: nothing was revealed in it yet.
            reset_limits(self)
        if self.is_running and self.current_running_action is not None:
            covering_limit(self, self.current_running_action)

        build_action_list(self, self.actions, self.list_box, 0)
        self._sync_graph_running(
            self.current_running_action if self.is_running else None)
        self._watch_page_scroll()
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

    def _remember_rendered_state(self, state=None):
        self._rendered_action_state = (
            state if state is not None else render_state(self.actions))
        # Every change to the list ends here, so the graph follows it.
        graph = getattr(self, "graph_view", None)
        if graph is not None:
            graph.invalidate()
        invalidate = getattr(self, "invalidate_subflow_panel", None)
        if callable(invalidate):
            invalidate()
        objects = {}
        for action_obj, _parent, _depth in walk_actions(self.actions):
            objects[str(action_obj.get("id") or "")] = action_obj
        self._rendered_action_objects = objects

    def _action_by_id(self, action_id):
        for action_obj, _parent, _depth in walk_actions(self.actions):
            if str(action_obj.get("id") or "") == action_id:
                return action_obj
        return None

    def _live_action(self, action):
        """Return the editor's object for an action sent by the worker.

        Runs execute a deep copy of the workflow, so highlighting cannot use
        object identity: the action in an ActionStarted event is a different
        dict even though it has the same stable id.  Resolve it back to the
        row's live action before storing or highlighting it.
        """
        action_id = str((action or {}).get("id") or "")
        if action_id:
            live = self._action_by_id(action_id)
            if live is not None:
                return live
        return action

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
        insert_before(container, anchor, widget)
        return True

    def _forget_action_rows(self, action_obj):
        rows = getattr(self, "action_row_widgets", None) or {}
        labels = getattr(self, "action_row_labels", None) or {}
        containers = getattr(self, "action_children_widgets", None) or {}
        rows.pop(id(action_obj), None)
        containers.pop(id(action_obj), None)
        children = action_obj.get("children")
        if isinstance(children, list):
            forget_page(self, children)
        for child in children or []:
            self._forget_action_rows(child)
        labels.clear()

    def _remove_action_row(self, action_obj):
        rows = getattr(self, "action_row_widgets", None) or {}
        entry = rows.get(id(action_obj))
        if entry is None:
            return False
        wrapper = entry[0]
        page = page_of_widget(self, wrapper)
        in_prefix = page is not None and is_before_pager(page, wrapper)
        if not _detach_widget(wrapper):
            return False
        self._forget_action_rows(action_obj)
        if page is not None:
            if in_prefix:
                page.prefix -= 1
                page.tail_start -= 1
            if page.hidden <= 0:
                drop_pager(self, page)
            else:
                update_pager(page)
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
        page = page_for(self, action_list)
        zone = page.insert_zone(index) if page is not None else None
        if zone == "gap":
            # The new action lands in the hidden part of a long list.
            page.tail_start += 1
            update_pager(page)
            return True
        new_wrapper = self._build_action_row(action_obj, action_list, level)
        if new_wrapper is None:
            return False
        rows = getattr(self, "action_row_widgets", None) or {}
        if zone == "prefix":
            later_items = action_list[index + 1:page.prefix + 1]
        else:
            later_items = action_list[index + 1:]
        next_wrapper = None
        for later in later_items:
            entry = rows.get(id(later))
            if entry is not None:
                next_wrapper = entry[0]
                break
        if zone == "prefix":
            insert_before(
                container, next_wrapper or page.pager, new_wrapper)
            page.prefix += 1
            page.tail_start += 1
            update_pager(page)
        elif next_wrapper is None:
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

    def _row_is_hidden(self, action_obj):
        """Whether ``action_obj`` is in the hidden part of a long list."""
        location = self._find_action_location(action_obj)
        if location is None:
            return False
        action_list, _level, _parent, index = location
        page = page_for(self, action_list)
        return page is not None and page.zone(index) == "gap"

    def _hide_removed_row(self, before, action_id):
        """Account for a removed action that never had a row (it was hidden)."""
        node = (before.get("nodes") or {}).get(action_id) or {}
        owner = str(node.get("parent") or "")
        for page in list((getattr(self, "action_pages", None) or {}).values()):
            if page.owner_id == owner and page.hidden > 0:
                page.tail_start -= 1
                if page.hidden <= 0:
                    drop_pager(self, page)
                else:
                    update_pager(page)
                return True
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
                self._remember_rendered_state(after)
                self._restore_action_scroll_anchor(anchor)
                return
        elif diff.removed and not diff.added and not diff.edited:
            old_objects = getattr(self, "_rendered_action_objects", None) or {}
            action_obj = old_objects.get(diff.removed[0])
            rows = getattr(self, "action_row_widgets", None) or {}
            if action_obj is not None and id(action_obj) not in rows:
                if self._hide_removed_row(before, diff.removed[0]):
                    self._remember_rendered_state(after)
                    return
            elif action_obj is not None and self._remove_action_row(action_obj):
                self._remember_rendered_state(after)
                self._restore_action_scroll_anchor(anchor)
                return
        elif not diff.added and not diff.removed and len(diff.edited) == 1:
            action_obj = self._action_by_id(diff.edited[0])
            if action_obj is not None and self._row_is_hidden(action_obj):
                # Nothing is on screen for it; the data already changed.
                self._remember_rendered_state(after)
                return
            if action_obj is not None and self._refresh_action_row(action_obj):
                self._remember_rendered_state(after)
                self._restore_action_scroll_anchor(anchor)
                return
        self.rebuild_list_box()

    def clear_running_highlight(self):
        """Remove every ``running-action`` class and restore each row title."""
        rows = getattr(self, "action_row_widgets", None) or {}
        for _wrapper, row_box, title_lbl, base_title in rows.values():
            if row_box.has_css_class("running-action"):
                row_box.remove_css_class("running-action")
            icon = getattr(row_box, "_ws_running_icon", None)
            if icon is not None:
                icon.set_visible(False)
            if title_lbl.get_label() != base_title:
                title_lbl.set_label(base_title)
        self.current_running_widget = None
        self._sync_graph_running(None)

    def _sync_graph_running(self, action):
        """Mark the running action on the graph, if there is one."""
        graph = getattr(self, "graph_view", None)
        if graph is not None:
            graph.set_running((action or {}).get("id") if action else "")

    def _highlight_action_row(self, action):
        """Move the running highlight without rebuilding the whole list.

        Returns False when the action has no built, visible row.  The caller
        then rebuilds once so collapsed ancestors can open and build it.
        """
        action = self._live_action(action)
        rows = getattr(self, "action_row_widgets", None) or {}
        entry = rows.get(id(action))
        if entry is None:
            # A long list builds its hidden rows as the run reaches them.
            self._build_hidden_row(action)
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
        icon = getattr(row_box, "_ws_running_icon", None)
        if icon is not None:
            icon.set_visible(True)
        title_lbl.set_label("⚡ [RUNNING] " + base_title)
        self.current_running_widget = row_box
        self._sync_graph_running(action)
        return True

    def _build_hidden_row(self, action_obj):
        """Build the rows of a long list up to ``action_obj`` if it is hidden."""
        location = self._find_action_location(action_obj)
        if location is None:
            return False
        action_list, _level, _parent, index = location
        return ensure_row_built(self, action_list, index)

    def _watch_page_scroll(self):
        """Load more of a long top-level list as the user nears its pager."""
        if getattr(self, "_page_scroll_watched", False):
            return
        scrolled = getattr(self, "list_scrolled", None)
        adjustment = scrolled.get_vadjustment() if scrolled else None
        if adjustment is None:
            return
        self._page_scroll_watched = True
        adjustment.connect("value-changed", self._on_page_scroll)

    def _on_page_scroll(self, _adjustment=None):
        page = page_for(self, self.actions)
        if (page is None or page.pager is None
                or getattr(self, "_page_load_pending", False)):
            return
        scrolled = self.list_scrolled
        try:
            ok, rect = page.pager.compute_bounds(scrolled)
        except Exception:
            return
        if not ok or rect.origin.y > scrolled.get_height() + 1500:
            return
        self._page_load_pending = True
        GLib.idle_add(self._load_more_for_scroll)

    def _load_more_for_scroll(self):
        self._page_load_pending = False
        page = page_for(self, self.actions)
        if page is not None and page.pager is not None:
            load_more(self, page)
            # Keep going while the pager is still close to the viewport.
            self._on_page_scroll()
        return False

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
                build_action_list(
                    self, action_obj.get("children") or [],
                    holder["children_container"], holder["level"],
                    owner_id=str(action_obj.get("id") or ""))
                holder["built"] = True
            revealer.set_transition_duration(220)
            revealer.set_reveal_child(not collapsed)

        btn = holder.get("btn")
        if btn is not None:
            btn.set_icon_name(Icon.COLLAPSED if collapsed else Icon.EXPANDED)

        self.save_app_state()
