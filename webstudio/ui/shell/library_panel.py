# -*- coding: utf-8 -*-
"""The left panel: the Project Library, split into Library and Subflows.

The panel has a switcher like the centre of the window (Edit, Graph, Prompt):
*Library* is the project's variables and files, *Subflows* is the list of the
project's own subflows with the ways to open, make, rename and remove them.
"""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib, Gtk

from webstudio.app.session import command_target
from webstudio.graph import subflow_ops
from webstudio.graph.edit import GraphEditError
from webstudio.project.subflows import input_names

PAGES = (("library", "Library"), ("subflows", "Subflows"))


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
        self.library_stack.add_named(variables_widget, "library")
        self.library_stack.add_named(self.build_subflow_panel(), "subflows")

        switcher = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        switcher.add_css_class("view-switcher")
        switcher.set_halign(Gtk.Align.CENTER)
        switcher.set_valign(Gtk.Align.CENTER)
        self.library_buttons = {}
        group = None
        for name, label in PAGES:
            button = Gtk.ToggleButton(label=label)
            button.set_tooltip_text(
                "The project's variables and files" if name == "library"
                else "The subflows of this project")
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

    def _on_library_toggled(self, button, page):
        if button.get_active():
            self.library_stack.set_visible_child_name(page)
            if page == "subflows":
                self.refresh_subflow_panel()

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
        self.subflow_list.set_selection_mode(Gtk.SelectionMode.NONE)
        self.subflow_list.set_margin_top(6)
        self.subflow_list.set_margin_bottom(6)
        self.subflow_list.set_margin_start(4)
        self.subflow_list.set_margin_end(4)
        self.subflow_list.set_filter_func(self._subflow_row_visible)
        self.subflow_list.connect("row-activated", self._on_subflow_activated)

        self.subflow_empty = Gtk.Label(
            label="No subflows yet.\n\nSelect an action and choose Extract "
                  "to Subflow, or make an empty one below.")
        self.subflow_empty.add_css_class("dim-label")
        self.subflow_empty.set_wrap(True)
        self.subflow_empty.set_justify(Gtk.Justification.CENTER)
        self.subflow_empty.set_margin_top(20)
        self.subflow_empty.set_margin_bottom(10)

        wrapper = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        wrapper.set_valign(Gtk.Align.START)
        wrapper.append(self.subflow_list)
        wrapper.append(self.subflow_empty)

        self.subflow_add_btn = Gtk.Button(icon_name="list-add-symbolic")
        self.subflow_add_btn.set_tooltip_text("New Subflow")
        self.subflow_add_btn.add_css_class("suggested-action")
        self.subflow_add_btn.add_css_class("large-pill-btn")
        self.subflow_add_btn.set_halign(Gtk.Align.CENTER)
        self.subflow_add_btn.set_margin_top(16)
        self.subflow_add_btn.connect("clicked", lambda _b: self.new_subflow())
        wrapper.append(self.subflow_add_btn)

        self.subflow_clean_btn = Gtk.Button(label="Delete Unused Subflows")
        self.subflow_clean_btn.add_css_class("flat")
        self.subflow_clean_btn.add_css_class("dim-label")
        self.subflow_clean_btn.add_css_class("caption")
        self.subflow_clean_btn.set_halign(Gtk.Align.CENTER)
        self.subflow_clean_btn.set_margin_bottom(16)
        self.subflow_clean_btn.connect(
            "clicked", lambda _b: self.delete_unused_subflows())
        wrapper.append(self.subflow_clean_btn)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_child(wrapper)
        scrolled.set_vexpand(True)
        box.append(scrolled)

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
        spare = len(subflow_ops.unused(target))
        self.subflow_clean_btn.set_visible(spare > 0)
        self.subflow_clean_btn.set_label(
            f"Delete Unused Subflows ({spare})")
        self.subflow_add_btn.set_sensitive(not running)
        self.subflow_clean_btn.set_sensitive(not running)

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
        row.subflow_name = name
        if active:
            tag = Gtk.Label(label="Open")
            tag.add_css_class("accent")
            tag.add_css_class("caption-heading")
            tag.set_valign(Gtk.Align.CENTER)
            row.add_suffix(tag)
        else:
            open_hint = Gtk.Image.new_from_icon_name("go-next-symbolic")
            open_hint.add_css_class("dim-label")
            row.add_suffix(open_hint)
        for icon, tip, handler in (
                ("document-edit-symbolic", "Rename Subflow",
                 lambda n=name: self.rename_subflow(n)),
                ("user-trash-symbolic", "Delete Subflow",
                 lambda n=name: self.delete_subflow_dialog(n))):
            button = Gtk.Button(icon_name=icon)
            button.add_css_class("flat")
            button.set_valign(Gtk.Align.CENTER)
            button.set_tooltip_text(tip)
            button.set_sensitive(not running)
            button.connect("clicked", lambda _b, h=handler: h())
            if icon.startswith("user-trash"):
                button.add_css_class("error")
            row.add_suffix(button)
        return row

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
