# -*- coding: utf-8 -*-
"""Action chooser and schema-driven action editor dialogs."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw, GLib

from webstudio.actions.registry import new_action
from webstudio.actions.ui.action_dialog import ActionDialog
from webstudio.actions.ui.rows import _plain_row
from webstudio.app.scroll_anchor import restore_host_anchor


class EditActionDialog(ActionDialog):
    """The action editor, built from the schema by :class:`ActionDialog`.

    The form only gathers values; saving writes a command line and hands it
    to the command engine, so this editor and the palette use one path.
    ``on_saved`` is kept for older callers but is no longer needed: the
    command engine performs the change.
    """

    def __init__(self, parent, action_item, on_saved=None, is_new=False,
                 target_list=None):
        super().__init__(
            parent=parent,
            action_item=action_item,
            is_new=is_new,
            target_list=target_list,
        )

class AddActionDialog(Adw.Window):
    def __init__(self, parent, on_action_selected):
        super().__init__(transient_for=parent, modal=True)
        self.on_action_selected = on_action_selected
        self.parent_window = parent

        self.set_default_size(520, 650)
        self.set_title("Select Action to Add")

        toolbar_view = Adw.ToolbarView()
        self.set_content(toolbar_view)

        header_bar = Adw.HeaderBar()
        toolbar_view.add_top_bar(header_bar)

        content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        content_box.set_margin_top(24)
        content_box.set_margin_bottom(24)
        content_box.set_margin_start(24)
        content_box.set_margin_end(24)

        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_placeholder_text("Search actions...")
        self.search_entry.connect("search-changed", self.on_search_changed)
        content_box.append(self.search_entry)

        from webstudio.actions.registry import ACTION_CATALOG
        self.catalog = ACTION_CATALOG

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)

        self.list_container = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=18)
        self.populate_catalog_list("")

        scrolled.set_child(self.list_container)
        content_box.append(scrolled)
        toolbar_view.set_content(content_box)

    def populate_catalog_list(self, filter_text):
        while child := self.list_container.get_first_child():
            self.list_container.remove(child)

        filter_lower = filter_text.lower().strip()
        found = False

        for category_name, actions in self.catalog.items():
            filtered_actions = []
            for action_name, action_desc in actions:
                if not filter_lower or filter_lower in action_name.lower() or filter_lower in action_desc.lower():
                    filtered_actions.append((action_name, action_desc))

            if not filtered_actions:
                continue

            found = True
            group = Adw.PreferencesGroup()
            group.set_title(GLib.markup_escape_text(category_name))

            for action_name, action_desc in filtered_actions:
                row = _plain_row(title=action_name, subtitle=action_desc)
                row.set_activatable(True)
                row.connect("activated", lambda r, name=action_name: self.on_action_chosen(name))
                group.add(row)

            self.list_container.append(group)

        if not found:
            empty = Adw.StatusPage()
            empty.set_icon_name("system-search-symbolic")
            empty.set_title("No Actions Found")
            empty.set_description("Nothing matches your search.")
            empty.set_vexpand(True)
            self.list_container.append(empty)

    def on_search_changed(self, entry):
        text = entry.get_text()
        self.populate_catalog_list(text)

    def on_action_chosen(self, action_name):
        self.close()

        action_obj = new_action(action_name, self.parent_window)
        edit_dialog = EditActionDialog(
            parent=self.parent_window,
            action_item=action_obj,
            is_new=True,
        )
        edit_dialog.present()
        # The chooser closing briefly returns focus to the main window; make
        # sure that focus change did not move the action list before the
        # editor takes over.
        restore_host_anchor(
            self.parent_window,
            getattr(self.parent_window, "_pending_add_scroll_anchor", None))
