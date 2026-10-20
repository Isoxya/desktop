# -*- coding: utf-8 -*-
"""Action chooser and schema-driven action editor dialogs."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gdk, Gtk, Adw, GLib

from webstudio.ui.key_handling import close_on_escape
from webstudio.actions.registry import new_action
from webstudio.actions.ui.action_dialog import ActionDialog
from webstudio.actions.ui.rows import _plain_row
from webstudio.actions.ui.titles import action_title, matches
from webstudio.app.scroll_anchor import restore_host_anchor

from webstudio.ui.icons import Icon


class EditActionDialog(ActionDialog):
    """The action editor, built from the schema by :class:`ActionDialog`.

    The form only gathers values; saving writes a command line and hands it
    to the command engine, so this editor and the palette use one path.
    ``on_saved`` is kept for older callers but is no longer needed: the
    command engine performs the change.
    """

    def __init__(self, parent, action_item, on_saved=None, is_new=False,
                 target_list=None, context=None):
        super().__init__(
            parent=parent,
            action_item=action_item,
            is_new=is_new,
            target_list=target_list,
            context=context,
        )

class AddActionDialog(Adw.Window):
    """The catalog of actions, grouped by category, with a search field."""

    def __init__(self, parent, on_action_selected, context=None):
        super().__init__(transient_for=parent, modal=True)
        close_on_escape(self)
        self.on_action_selected = on_action_selected
        self.parent_window = parent
        self.add_context = dict(context or {})

        self.set_default_size(520, 650)
        self.set_title("Add Action")

        toolbar_view = Adw.ToolbarView()
        self.set_content(toolbar_view)

        header_bar = Adw.HeaderBar()
        header_bar.set_show_start_title_buttons(False)
        header_bar.set_show_end_title_buttons(False)
        header_bar.set_title_widget(Adw.WindowTitle(title="Add Action"))
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda _b: self.close())
        header_bar.pack_start(cancel)
        toolbar_view.add_top_bar(header_bar)

        # The search field sits under the header bar, the way GNOME apps put
        # a filter above a list.  Enter takes the first match; Down moves into
        # the list.
        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_placeholder_text("Search actions")
        self.search_entry.set_hexpand(True)
        self.search_entry.connect("search-changed", self.on_search_changed)
        self.search_entry.connect("activate", self._on_search_activated)
        keys = Gtk.EventControllerKey.new()
        keys.connect("key-pressed", self._on_search_key)
        self.search_entry.add_controller(keys)
        search_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        search_box.set_margin_start(24)
        search_box.set_margin_end(24)
        search_box.set_margin_top(6)
        search_box.set_margin_bottom(18)
        search_box.append(self.search_entry)
        toolbar_view.add_top_bar(search_box)

        from webstudio.actions.registry import ACTION_CATALOG
        self.catalog = ACTION_CATALOG
        self._rows = []

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)
        clamp = Adw.Clamp(maximum_size=600, tightening_threshold=460)
        scrolled.set_child(clamp)

        self.list_container = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=24)
        self.list_container.set_margin_start(24)
        self.list_container.set_margin_end(24)
        self.list_container.set_margin_bottom(32)
        self.populate_catalog_list("")
        clamp.set_child(self.list_container)
        toolbar_view.set_content(scrolled)

        self.search_entry.grab_focus()

    def populate_catalog_list(self, filter_text):
        """List the categories; a search shows only what matches, opened up.

        With nothing typed every category is one quiet line that opens to its
        actions, so the first screen is a short list instead of a wall of
        about a hundred rows.
        """
        while child := self.list_container.get_first_child():
            self.list_container.remove(child)
        self._rows = []
        self._filter = filter_text
        self._categories = []
        searching = bool(str(filter_text).strip())

        group = Adw.PreferencesGroup()
        found = False
        for category_name, actions in self.catalog.items():
            matching = [
                (action_name, action_desc)
                for action_name, action_desc in actions
                if matches(filter_text, action_name, action_desc)
            ]
            if not matching:
                continue

            found = True
            expander = Adw.ExpanderRow()
            expander.set_title(GLib.markup_escape_text(category_name))
            expander.set_subtitle(
                f"{len(matching)} action{'s' if len(matching) != 1 else ''}")
            for action_name, action_desc in matching:
                row = _plain_row(
                    title=action_title(action_name), subtitle=action_desc)
                row.set_activatable(True)
                row.connect(
                    "activated",
                    lambda _r, name=action_name: self.on_action_chosen(name))
                expander.add_row(row)
                self._rows.append((action_name, row))
            expander.set_expanded(searching)
            self._categories.append(expander)
            group.add(expander)

        if found:
            self.list_container.append(group)
        else:
            empty = Adw.StatusPage()
            empty.set_icon_name(Icon.SEARCH)
            empty.set_title("No Actions Found")
            empty.set_description("Nothing matches your search.")
            empty.set_vexpand(True)
            self.list_container.append(empty)

    def on_search_changed(self, entry):
        text = entry.get_text()
        self.populate_catalog_list(text)

    def _on_search_activated(self, entry):
        """Enter in the search field chooses the first action that matches.

        The entry reports a change a moment after typing, so the list is
        brought up to date first: Enter right after the last letter must pick
        from what that text matches.
        """
        if entry.get_text() != self._filter:
            self.populate_catalog_list(entry.get_text())
        # With nothing typed there is no "first match" to take.
        if self._rows and entry.get_text().strip():
            self.on_action_chosen(self._rows[0][0])

    def _on_search_key(self, _controller, keyval, _keycode, _state):
        """Down leaves the field for the list: the first action, or the
        first category while nothing is typed."""
        if keyval != Gdk.KEY_Down:
            return False
        if self._filter.strip() and self._rows:
            self._rows[0][1].grab_focus()
            return True
        if self._categories:
            self._categories[0].grab_focus()
            return True
        return False

    def on_action_chosen(self, action_name):
        self.close()

        action_obj = new_action(action_name, self.parent_window)
        edit_dialog = EditActionDialog(
            parent=self.parent_window,
            action_item=action_obj,
            is_new=True,
            context=self.add_context,
        )
        edit_dialog.present()
        # The chooser closing briefly returns focus to the main window; make
        # sure that focus change did not move the action list before the
        # editor takes over.
        restore_host_anchor(
            self.parent_window,
            getattr(self.parent_window, "_pending_add_scroll_anchor", None))
