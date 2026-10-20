# -*- coding: utf-8 -*-
"""The left panel: the Project Library, split into Library and Subflows.

The panel has a switcher like the centre of the window (Edit, Graph, Prompt):
*Library* is the project's variables and files, *Subflows* is the list of the
project's own subflows with the ways to open, make, rename and remove them.
"""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, GObject, GLib, Gtk

from webstudio.app.session import command_target
from webstudio.command_engine.engine import carry_out
from webstudio.actions.tree import OUT_OF_TREE, is_out_of_tree, walk_actions
from webstudio.ui.dnd import attach_drag_handle, attach_row_drop_target
from webstudio.ui.editor.actions import populate_action_level
from webstudio.graph import subflow_ops
from webstudio.graph.edit import GraphEditError
from webstudio.project.subflows import input_names

from webstudio.ui.icons import Icon

PAGES = (
    ("library", Icon.VARIABLES, "Variables and Files"),
    ("subflows", Icon.SUBFLOWS, "Subflows"),
    ("detached", Icon.DETACHED, "Actions Outside the Flow"),
)


class WindowLibraryPanelMixin:
    # -- the switcher and the stack it drives ------------------------------------- #
    def build_library_stack(self, variables_widget):
        """The panel's content: the variables, and the subflows beside them.

        Also builds ``library_switcher``, which goes in the panel's header.
        """
        self.library_stack = Gtk.Stack()
        self.library_stack.set_transition_type(
            Gtk.StackTransitionType.CROSSFADE)
        self.library_stack.set_transition_duration(160)
        self.library_stack.set_vexpand(True)

        drop = Gtk.DropTarget.new(GObject.TYPE_PYOBJECT, Gdk.DragAction.MOVE)
        drop.connect("drop", self._on_library_action_drop)
        variables_widget.add_controller(drop)
        self.library_stack.add_named(variables_widget, "library")
        self.library_stack.add_named(self.build_subflow_panel(), "subflows")
        self.library_stack.add_named(self.build_detached_panel(), "detached")
        self.refresh_detached_actions()

        switcher = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        switcher.add_css_class("view-switcher")
        switcher.set_halign(Gtk.Align.CENTER)
        switcher.set_valign(Gtk.Align.CENTER)
        self.library_buttons = {}
        group = None
        for name, icon, tooltip in PAGES:
            button = Gtk.ToggleButton()
            button.set_child(Gtk.Image.new_from_icon_name(icon))
            button.set_tooltip_text(tooltip)
            button.add_css_class("flat")
            if group is None:
                group = button
            else:
                button.set_group(group)
            button.connect(
                "toggled", lambda b, page=name: self._on_library_toggled(
                    b, page))
            switcher.append(button)
            self.library_buttons[name] = button
        self.library_buttons["library"].set_active(True)
        self.library_switcher = switcher
        return self.library_stack

    def build_detached_panel(self):
        """The tab that holds actions taken out of the execution order."""
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for side in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{side}")(10)

        # A ListBox, exactly like the action list, so the shared
        # ``boxed-list`` row CSS (radius, hover, first/last corners) applies.
        self.detached_box = Gtk.ListBox()
        self.detached_box.add_css_class("boxed-list")
        self.detached_box.add_css_class("library-list")
        self.detached_box.set_selection_mode(Gtk.SelectionMode.NONE)
        self.detached_box.set_show_separators(False)
        self.detached_box.set_margin_top(12)
        self.detached_box.set_margin_bottom(12)
        self.detached_box.set_margin_start(8)
        self.detached_box.set_margin_end(8)

        # Keep the card only as tall as its rows, exactly like the action
        # list's wrapper.  Without this the scrolled window stretches the
        # boxed list into one tall white card.
        wrapper = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        wrapper.set_valign(Gtk.Align.START)
        wrapper.append(self.detached_box)

        self.detached_add_btn = Gtk.Button(icon_name=Icon.ADD)
        self.detached_add_btn.set_tooltip_text(
            "Add an Action Outside the Flow")
        self.detached_add_btn.add_css_class("suggested-action")
        self.detached_add_btn.add_css_class("large-pill-btn")
        self.detached_add_btn.set_halign(Gtk.Align.CENTER)
        self.detached_add_btn.set_margin_top(16)
        self.detached_add_btn.set_margin_bottom(16)
        self.detached_add_btn.connect(
            "clicked", self.on_add_detached_action)
        wrapper.append(self.detached_add_btn)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_child(wrapper)
        scrolled.set_vexpand(True)
        self.detached_scrolled = scrolled

        self.detached_empty_page = Adw.StatusPage(
            icon_name=Icon.DETACHED,
            title="No Actions Outside the Flow",
            description=("Pop an action out of the execution order to keep "
                         "it here, or add one below."),
        )
        self.detached_empty_page.set_margin_top(12)
        self.detached_empty_page.set_margin_bottom(12)
        self.detached_empty_page.set_margin_start(8)
        self.detached_empty_page.set_margin_end(8)

        empty_add_content = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        empty_add_content.set_halign(Gtk.Align.CENTER)
        empty_add_content.append(
            Gtk.Image.new_from_icon_name(Icon.ADD))
        empty_add_content.append(Gtk.Label(label="Add Action"))
        self.detached_empty_add_btn = Gtk.Button()
        self.detached_empty_add_btn.set_child(empty_add_content)
        self.detached_empty_add_btn.set_tooltip_text(
            "Add an Action Outside the Flow")
        self.detached_empty_add_btn.add_css_class("suggested-action")
        self.detached_empty_add_btn.add_css_class("large-pill-btn")
        self.detached_empty_add_btn.set_halign(Gtk.Align.CENTER)
        self.detached_empty_add_btn.connect(
            "clicked", self.on_add_detached_action)

        empty_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
        empty_box.set_valign(Gtk.Align.CENTER)
        empty_box.set_margin_top(40)
        empty_box.set_margin_bottom(40)
        empty_box.append(self.detached_empty_page)
        empty_box.append(self.detached_empty_add_btn)

        self.detached_stack = Gtk.Stack()
        self.detached_stack.set_transition_type(
            Gtk.StackTransitionType.CROSSFADE)
        self.detached_stack.set_transition_duration(160)
        self.detached_stack.set_vexpand(True)
        self.detached_stack.add_named(empty_box, "empty")
        self.detached_stack.add_named(scrolled, "list")
        box.append(self.detached_stack)

        drop = Gtk.DropTarget.new(GObject.TYPE_PYOBJECT, Gdk.DragAction.MOVE)
        drop.connect("drop", self._on_library_action_drop)
        self.detached_stack.add_controller(drop)
        return box

    def _on_library_action_drop(self, _target, value, _x, _y):
        """Dropping an action here pops it out of the execution order."""
        action = value if isinstance(value, dict) else None
        action_id = str(action.get("id") or "") if action else ""
        if not action_id:
            return False
        try:
            freeze = getattr(
                getattr(self, "graph_view", None), "freeze_layout", None)
            if callable(freeze):
                freeze()
            carry_out(command_target(self), f"actions\\pop\\{action_id}")
        except Exception:
            return False
        self.refresh_detached_actions()
        button = getattr(self, "library_buttons", {}).get("detached")
        if button is not None:
            button.set_active(True)
        return True

    def on_add_detached_action(self, _button=None):
        """Add an action that starts outside the execution order."""
        if getattr(self, "is_running", False):
            return
        refuse = getattr(self, "refuse_edit", None)
        if callable(refuse) and refuse():
            return
        from webstudio.actions.ui.action_dialogs import AddActionDialog

        self.active_parent_list = self.actions
        self.active_insert_index = None
        self._pending_add_scroll_anchor = None
        dialog = AddActionDialog(
            parent=self, on_action_selected=lambda: None,
            context={OUT_OF_TREE: True})
        dialog.present()

    def refresh_detached_actions(self):
        """Show popped-out actions with their normal card UI in the library."""
        box = getattr(self, "detached_box", None)
        if box is None:
            return
        if not hasattr(self, "is_running"):
            # The panel is built before the window has finished starting;
            # the first project change fills it.
            stack = getattr(self, "detached_stack", None)
            if stack is not None:
                stack.set_visible_child_name("empty")
            return
        while box.get_first_child() is not None:
            box.remove(box.get_first_child())
        detached = [action for action, _parent, _level in walk_actions(
            getattr(self, "actions", None) or []) if is_out_of_tree(action)]
        for action in detached:
            # Build into the ListBox itself: the item wrapper is then a real
            # list row and gets the same CSS as every other action card.
            # The row's drag handle already sets dragged_item, so the action
            # can be dropped back into the edit list to rejoin the flow.
            populate_action_level(self, [action], box, 0,
                                  include_out_of_tree=True,
                                  register_rows=False, allow_drop=False)
        running = bool(getattr(self, "is_running", False))
        for name in ("detached_add_btn", "detached_empty_add_btn"):
            button = getattr(self, name, None)
            if button is not None:
                button.set_sensitive(not running)
        stack = getattr(self, "detached_stack", None)
        if stack is not None:
            stack.set_visible_child_name("list" if detached else "empty")

    def _on_library_toggled(self, button, page):
        if button.get_active():
            self.library_stack.set_visible_child_name(page)
            if page == "subflows":
                self.refresh_subflow_panel()
            elif page == "detached":
                self.refresh_detached_actions()

    def show_library_view(self, page, reveal=True):
        """Show the Library or the Subflows view, opening the panel if asked."""
        if page not in self.library_buttons:
            return False
        self.library_buttons[page].set_active(True)
        if reveal and not getattr(self, "_vars_shown", False) \
                and getattr(self, "detached_var_window", None) is None:
            self.on_toggle_var_sidebar(None)
        elif getattr(self, "detached_var_window", None) is not None:
            self.detached_var_window.present()
        return True

    # -- the Subflows view ------------------------------------------------------------- #
    def build_subflow_panel(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.add_css_class("variables-sidebar")
        for side in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{side}")(10)

        self.subflow_back_btn = Gtk.Button(label="\u2039  Back to Project")
        self.subflow_back_btn.add_css_class("suggested-action")
        self.subflow_back_btn.add_css_class("pill")
        self.subflow_back_btn.connect(
            "clicked", lambda _b: self.back_from_subflow())
        box.append(self.subflow_back_btn)

        self.subflow_search = Gtk.SearchEntry()
        self.subflow_search.set_placeholder_text("Search subflows...")
        self.subflow_search.connect(
            "search-changed", lambda _e: self.subflow_list.invalidate_filter())
        box.append(self.subflow_search)

        self.subflow_list = Gtk.ListBox()
        self.subflow_list.add_css_class("boxed-list")
        self.subflow_list.add_css_class("library-list")
        self.subflow_list.set_selection_mode(Gtk.SelectionMode.NONE)
        self.subflow_list.set_margin_top(6)
        self.subflow_list.set_margin_bottom(6)
        self.subflow_list.set_margin_start(4)
        self.subflow_list.set_margin_end(4)
        self.subflow_list.set_filter_func(self._subflow_row_visible)
        self.subflow_list.connect("row-activated", self._on_subflow_activated)

        self.subflow_empty = Adw.StatusPage(
            icon_name=Icon.SUBFLOWS,
            title="No Subflows Yet",
            description=("Select an action and choose Extract to Subflow, "
                         "or make an empty one below."),
        )
        self.subflow_empty.set_margin_top(12)
        self.subflow_empty.set_margin_bottom(12)
        self.subflow_empty.set_margin_start(8)
        self.subflow_empty.set_margin_end(8)

        empty_add_content = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        empty_add_content.set_halign(Gtk.Align.CENTER)
        empty_add_content.append(
            Gtk.Image.new_from_icon_name(Icon.ADD))
        empty_add_content.append(Gtk.Label(label="New Subflow"))
        self.subflow_empty_add_btn = Gtk.Button()
        self.subflow_empty_add_btn.set_child(empty_add_content)
        self.subflow_empty_add_btn.set_tooltip_text("New Subflow")
        self.subflow_empty_add_btn.add_css_class("suggested-action")
        self.subflow_empty_add_btn.add_css_class("large-pill-btn")
        self.subflow_empty_add_btn.set_halign(Gtk.Align.CENTER)
        self.subflow_empty_add_btn.connect(
            "clicked", lambda _b: self.new_subflow())

        empty_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
        empty_box.set_valign(Gtk.Align.CENTER)
        empty_box.set_margin_top(40)
        empty_box.set_margin_bottom(40)
        empty_box.append(self.subflow_empty)
        empty_box.append(self.subflow_empty_add_btn)

        wrapper = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        wrapper.set_valign(Gtk.Align.START)
        wrapper.append(self.subflow_list)

        self.subflow_add_btn = Gtk.Button(icon_name=Icon.ADD)
        self.subflow_add_btn.set_tooltip_text("New Subflow")
        self.subflow_add_btn.add_css_class("suggested-action")
        self.subflow_add_btn.add_css_class("large-pill-btn")
        self.subflow_add_btn.set_halign(Gtk.Align.CENTER)
        self.subflow_add_btn.set_margin_top(16)
        self.subflow_add_btn.set_margin_bottom(16)
        self.subflow_add_btn.connect("clicked", lambda _b: self.new_subflow())
        wrapper.append(self.subflow_add_btn)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_child(wrapper)
        scrolled.set_vexpand(True)

        self.subflow_stack = Gtk.Stack()
        self.subflow_stack.set_transition_type(
            Gtk.StackTransitionType.CROSSFADE)
        self.subflow_stack.set_transition_duration(160)
        self.subflow_stack.set_vexpand(True)
        self.subflow_stack.add_named(empty_box, "empty")
        self.subflow_stack.add_named(scrolled, "list")
        box.append(self.subflow_stack)

        self._subflow_rows = {}
        self._subflow_dirty = True
        box.connect("map", lambda *_a: self._rebuild_if_dirty())
        self.subflow_panel = box
        return box

    def _subflow_row_visible(self, row):
        needle = self.subflow_search.get_text().strip().lower()
        return not needle or needle in str(
            getattr(row, "subflow_name", "")).lower()

    def invalidate_subflow_panel(self):
        """The project's subflows (or where they are called) changed."""
        panel = getattr(self, "subflow_panel", None)
        if panel is None:
            return
        self._subflow_dirty = True
        if panel.get_mapped() and not getattr(self, "_subflow_idle", None):
            self._subflow_idle = GLib.idle_add(self._rebuild_idle)

    def _rebuild_idle(self):
        self._subflow_idle = None
        self._rebuild_if_dirty()
        return False

    def _rebuild_if_dirty(self):
        if getattr(self, "_subflow_dirty", False):
            self.refresh_subflow_panel()

    def refresh_subflow_panel(self):
        """Draw the list of this project's subflows."""
        if getattr(self, "subflow_panel", None) is None:
            return
        self._subflow_dirty = False
        child = self.subflow_list.get_first_child()
        while child is not None:
            following = child.get_next_sibling()
            self.subflow_list.remove(child)
            child = following
        self._subflow_rows = {}
        target = command_target(self)
        running = bool(getattr(self, "is_running", False))
        records = list(getattr(self, "local_subflows", None) or [])
        active = self.active_local_subflow
        for record in records:
            row = self._subflow_row(target, record, running,
                                    record["name"] == active)
            self.subflow_list.append(row)
            self._subflow_rows[record["name"]] = row
        self.subflow_empty.set_visible(not records)
        self.subflow_search.set_visible(bool(records))
        self.subflow_back_btn.set_visible(bool(active))
        self.subflow_add_btn.set_sensitive(not running)
        self.subflow_empty_add_btn.set_sensitive(not running)
        stack = getattr(self, "subflow_stack", None)
        if stack is not None:
            stack.set_visible_child_name("list" if records else "empty")

    def _subflow_row(self, target, record, running, active):
        name = record["name"]
        calls = len(subflow_ops.calls_of(target, name))
        inputs = input_names(record)
        count = sum(1 for _ in _walk(record.get("actions") or []))
        parts = [str(record.get("subflow_description") or "").strip()]
        parts.append(f"{count} action{'s' if count != 1 else ''}")
        if inputs:
            parts.append("Inputs: " + ", ".join(inputs))
        parts.append(f"Called {calls}\u00d7" if calls else "Not called")
        row = Adw.ActionRow(title=GLib.markup_escape_text(name),
                            subtitle=GLib.markup_escape_text(
                                " \u00b7 ".join(part for part in parts
                                                if part)))
        row.set_subtitle_lines(3)
        row.set_activatable(not running and not active)
        row.add_css_class("action-row")
        row.add_css_class("subflow-row")
        row.add_css_class("library-card")
        row.subflow_name = name

        def prepare_subflow_drag(subflow_name=name):
            if self.edits_locked():
                return None
            value = GObject.Value(
                GObject.TYPE_STRING, f"subflow:{subflow_name}")
            return Gdk.ContentProvider.new_for_value(value)

        if not running:
            drag_handle = attach_drag_handle(
                row, prepare_subflow_drag, "Drag to reorder subflow")
            row.add_prefix(drag_handle)

        def make_subflow_drop_handler(target_name):
            return lambda value, place: self._move_subflow_beside(
                value, target_name, place)

        if not running and not self.edits_locked():
            attach_row_drop_target(
                row, GObject.TYPE_STRING, False,
                make_subflow_drop_handler(name))
        if active:
            tag = Gtk.Label(label="Open")
            tag.add_css_class("accent")
            tag.add_css_class("caption-heading")
            tag.set_valign(Gtk.Align.CENTER)
            row.add_suffix(tag)
        else:
            open_hint = Gtk.Image.new_from_icon_name(Icon.FORWARD)
            open_hint.add_css_class("dim-label")
            row.add_suffix(open_hint)
        # Keep the row compact at rest: rename and delete slide in on hover,
        # exactly like the variable and action rows.  A Revealer collapses to
        # zero width while hidden, so the buttons reserve no space.
        row_buttons = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        row_buttons.set_valign(Gtk.Align.CENTER)
        for icon, tip, handler in (
                (Icon.EDIT, "Rename Subflow",
                 lambda n=name: self.rename_subflow(n)),
                (Icon.DELETE, "Delete Subflow",
                 lambda n=name: self.delete_subflow_dialog(n))):
            button = Gtk.Button(icon_name=icon)
            button.add_css_class("flat")
            button.set_valign(Gtk.Align.CENTER)
            button.set_tooltip_text(tip)
            button.set_sensitive(not running)
            button.connect("clicked", lambda _b, h=handler: h())
            if icon.startswith("user-trash"):
                button.add_css_class("error")
            row_buttons.append(button)

        row_revealer = Gtk.Revealer()
        row_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_LEFT)
        row_revealer.set_transition_duration(160)
        row_revealer.set_reveal_child(False)
        row_revealer.set_valign(Gtk.Align.CENTER)
        row_revealer.set_child(row_buttons)
        row.add_suffix(row_revealer)

        hover = Gtk.EventControllerMotion()
        hover.connect(
            "enter", lambda *_, r=row_revealer: r.set_reveal_child(True))
        hover.connect(
            "leave", lambda *_, r=row_revealer: r.set_reveal_child(False))
        row.add_controller(hover)
        return row

    def _move_subflow_beside(self, value, target_name, place):
        """Reorder a subflow card when another one is dropped on it."""
        source = str(value or "")
        if not source.startswith("subflow:"):
            return False
        source = source[len("subflow:"):]
        try:
            moved = subflow_ops.move_local(
                command_target(self), source, target_name, place)
        except GraphEditError as exc:
            self._subflow_toast(exc)
            return False
        if moved:
            self.refresh_subflow_panel()
        return moved

    def _on_subflow_activated(self, _list, row):
        name = getattr(row, "subflow_name", "")
        if name and not getattr(self, "is_running", False):
            self.open_local_subflow(name)

    def delete_subflow_dialog(self, name):
        """Ask before removing a subflow that nothing calls."""
        from webstudio.ui.graph.dialogs import ask_yes

        target = command_target(self)
        callers = subflow_ops.calls_of(target, name)
        if callers:
            self._subflow_toast(
                f"\u201c{name}\u201d is still called by {len(callers)} "
                f"action{'s' if len(callers) != 1 else ''}.")
            return

        def remove():
            try:
                subflow_ops.delete_local(command_target(self), name)
            except GraphEditError as exc:
                self._subflow_toast(exc)

        ask_yes(self, "Delete Subflow?",
                f"\u201c{name}\u201d and its actions will be removed from "
                "the project. You can undo this.", "Delete", remove)


def _walk(actions):
    from webstudio.actions.tree import iter_actions

    return iter_actions(actions)
