# -*- coding: utf-8 -*-
"""The variables panel, its rows and its add/edit/delete dialogs."""

import os

from gi.repository import Gtk, Adw, GLib

from webstudio import variables as variable_module
from webstudio.actions.ui.variable_dialog import AddOrEditVariableDialog
from webstudio.app.scroll_anchor import capture_anchor, restored_value
from webstudio.app.session import command_target
from webstudio.command_engine.builders import (
    variable_add_command, variable_delete_command, variable_edit_command,
    variable_promote_command,
)
from webstudio.command_engine.engine import carry_out
from webstudio.command_engine.language import CommandError
from webstudio.ui.animation import flash
from webstudio.ui import file_dialogs
from webstudio.ui.shell.errors import show_error_toast
from webstudio.variables.ui.child_type_picker import ChildTypePickerDialog
from webstudio.ui.dnd import attach_file_drop_target, attach_edge_autoscroll
from webstudio.ui.editor.variables import (
    handle_external_drop, populate_var_children, populate_var_level,
)

from webstudio.ui.icons import Icon


class VariablePanelMixin:
    def _sync_var_empty_state(self, source_vars):
        """Show the list, or the friendly placeholder when it has no rows."""
        # Once the project has variables, the empty-state text button becomes
        # a compact plus.  The list itself always uses the icon-only button.
        self.empty_add_label.set_visible(not bool(source_vars))
        if self.var_list_box.get_first_child() is not None:
            self.var_stack.set_visible_child_name("list")
            return

        filter_text = str(getattr(self, "var_filter_text", "") or "").strip()
        if source_vars and filter_text:
            icon_name = Icon.SEARCH
            title = "No Variables Found"
            description = "Nothing matches your search."
        else:
            icon_name = Icon.VARIABLES
            title = "No Variables Yet"
            if getattr(self, "variable_drop_enabled", True):
                description = ("Use Add Variable below, or drop files and "
                               "folders here.")
            else:
                description = "Use Add Variable below."
        self.var_empty_page.set_icon_name(icon_name)
        self.var_empty_page.set_title(title)
        self.var_empty_page.set_description(description)
        self.var_stack.set_visible_child_name("empty")

    def _var_source(self):
        source = (self.runtime_snapshot
                  if (self.is_running and self.runtime_snapshot is not None)
                  else self.variables)
        if not isinstance(source, dict):
            return {}
        registry = getattr(self, "variable_meta", None) or []
        show_transient = bool(getattr(self, "show_transient_vars", False))
        transient_names = set()
        for entry in registry:
            name = (getattr(entry, "name", None)
                    if not isinstance(entry, dict) else entry.get("name"))
            transient = (getattr(entry, "transient", False)
                         if not isinstance(entry, dict)
                         else entry.get("kind") == "transient"
                         or bool(entry.get("hidden")))
            if name and transient:
                transient_names.add(str(name))
        # The project's own order wins: moving a variable changes the
        # ``variables`` dictionary, and the registry only supplies entries
        # that have no value in it (transient values, or empty project vars).
        # Using the registry order first made drag-to-reorder look broken.
        result = {}
        for name, value in source.items():
            if str(name) in transient_names and not show_transient:
                continue
            result[name] = value
        for entry in registry:
            name = (getattr(entry, "name", None)
                    if not isinstance(entry, dict) else entry.get("name"))
            transient = (getattr(entry, "transient", False)
                         if not isinstance(entry, dict)
                         else entry.get("kind") == "transient"
                         or bool(entry.get("hidden")))
            if not name or (transient and not show_transient):
                continue
            if name not in result:
                result[name] = ""
        return result

    def _var_row_bounds(self):
        """Visible variable rows relative to the variable list box."""
        rows = getattr(self, "var_row_widgets", None) or {}
        bounds = []

        def measure(path):
            row = rows.get(path)
            if row is None:
                return
            try:
                ok, rect = row.compute_bounds(self.var_list_box)
            except Exception:
                ok, rect = False, None
            if ok and rect is not None:
                top = float(rect.origin.y)
                bounds.append((path, top, top + float(rect.size.height)))

        def walk(container, segments):
            if isinstance(container, dict):
                items = container.items()
            elif isinstance(container, list):
                items = enumerate(container)
            else:
                return
            for key, value in items:
                child_segments = segments + [key]
                path = variable_module.format_path(child_segments)
                measure(path)
                if isinstance(value, (dict, list)):
                    walk(value, child_segments)

        walk(self._var_source(), [])
        return bounds

    def _capture_var_scroll_anchor(self):
        scrolled = getattr(self, "var_scrolled", None)
        if scrolled is None:
            return None
        adjustment = scrolled.get_vadjustment()
        if adjustment is None:
            return None
        return capture_anchor(
            self._var_row_bounds(), adjustment.get_value())

    def _restore_var_scroll_anchor(self, anchor):
        scrolled = getattr(self, "var_scrolled", None)
        if scrolled is None:
            return

        def restore():
            adjustment = scrolled.get_vadjustment()
            if adjustment is not None:
                adjustment.set_value(restored_value(
                    self._var_row_bounds(), anchor,
                    adjustment.get_lower(), adjustment.get_upper(),
                    adjustment.get_page_size()))
            return False

        GLib.idle_add(restore)

    def rebuild_var_list(self, animate=False):
        pending = getattr(self, "_var_search_source", None)
        if pending is not None:
            GLib.source_remove(pending)
            self._var_search_source = None
        anchor = self._capture_var_scroll_anchor()
        while child := self.var_list_box.get_first_child():
            self.var_list_box.remove(child)

        # While running, show the worker's private snapshot (never the dict the worker is mutating).
        source_vars = self._var_source()
        self.var_row_widgets = {}
        populate_var_level(self, source_vars, self.var_list_box, level=0, path_prefix="")
        self._sync_var_empty_state(source_vars)
        if anchor is not None:
            self._restore_var_scroll_anchor(anchor)

        if animate:
            flash(self.var_list_box, "ws-soft-flash")

    def toggle_var_collapse(self, path, holder=None):
        """Flip a container's collapsed flag.

        The first expansion builds only the container's first page, so a large
        dictionary or list cannot freeze the window.
        """
        if path in self.collapsed_vars:
            self.collapsed_vars.remove(path)
        else:
            self.collapsed_vars.add(path)
        collapsed = path in self.collapsed_vars

        revealer = (holder or {}).get("revealer")
        if revealer is not None:
            if not collapsed:
                populate_var_children(self, holder)
            revealer.set_transition_duration(220)
            revealer.set_reveal_child(not collapsed)
            btn = (holder or {}).get("btn")
            if btn is not None:
                btn.set_icon_name(Icon.COLLAPSED if collapsed else Icon.EXPANDED)
        else:
            self.rebuild_var_list(animate=True)

    def run_variable_command(self, line):
        """Carry out a variable change through the command engine."""
        try:
            carry_out(command_target(self), line)
        except CommandError as exc:
            show_error_toast(self, str(exc))
            return False
        return True

    def run_variable_insert(self, name, type_name, value, parent_ref=None):
        """Insert a value built by a picker or drop target."""
        from webstudio.command_engine.handlers.variables import (
            add_variable_value,
        )
        try:
            add_variable_value(
                command_target(self), name, type_name, value, parent_ref)
        except (CommandError, variable_module.VariableError) as exc:
            show_error_toast(self, str(exc))
            return False
        return True

    def on_add_variable_clicked(self, button):
        if self.is_running or self.refuse_edit():
            return

        def on_var_saved(_old_name, new_name, new_val, type_name):
            if isinstance(new_val, variable_module.FileValue):
                # A FileValue is a blob handle, not a command-line string.
                self.run_variable_insert(new_name, type_name, new_val)
                return
            self.run_variable_command(
                variable_add_command(
                    new_name, type_name, new_val, path=new_name))

        dialog = AddOrEditVariableDialog(
            parent=self,
            var_type_idx=0,
            var_name="",
            var_val=None,
            on_saved_type=on_var_saved,
            name_exists=lambda n: n in self.variables,
            allow_type_change=True,
        )
        dialog.present()

    def open_add_child_variable_dialog(self, container, segments=None):
        if self.is_running or self.refuse_edit():
            return
        if segments is None:
            segments = variable_module.path_to(self.variables, container) or []
        parent_ref = variable_module.format_path(segments)

        def on_type_chosen(t_idx):
            type_name = variable_module.type_from_menu(t_idx)
            if type_name == "file":
                def on_file_picked(path):
                    key_name = "item"
                    if isinstance(container, dict):
                        base_name = os.path.basename(path)
                        key_name = "".join(
                            c if c.isalnum() else "_"
                            for c in base_name).lower()
                        if not key_name or key_name[0].isdigit():
                            key_name = f"item_{key_name}"
                        key_name = self._unique_var_name(key_name, container)
                    if isinstance(container, dict):
                        target_ref = variable_module.format_path(
                            list(segments) + [key_name])
                    else:
                        target_ref = f"{parent_ref}[]"
                    self.run_variable_command(
                        variable_add_command(
                            key_name, "file", path, path=target_ref))

                file_dialogs.open_file(
                    self, "Select File", on_picked=on_file_picked)
                return

            def on_child_saved(_old_key, new_key, val):
                if isinstance(container, list):
                    key_name = "item"
                    target_ref = f"{parent_ref}[]"
                else:
                    key_name = new_key
                    target_ref = variable_module.format_path(
                        list(segments) + [key_name])
                self.run_variable_command(
                    variable_add_command(
                        key_name, type_name, val, path=target_ref))

            kind = variable_module.BY_NAME.get(type_name)
            default_val = kind.empty if kind is not None else ""
            dialog = AddOrEditVariableDialog(
                parent=self,
                var_type_idx=t_idx,
                var_name="",
                var_val=default_val,
                on_saved=on_child_saved,
                is_container_item=True,
                name_exists=(lambda n: n in container) if isinstance(container, dict) else None,
            )
            dialog.present()

        picker = ChildTypePickerDialog(parent=self, container=container, on_type_chosen=on_type_chosen)
        picker.present()

    def open_edit_variable_dialog(self, key, val, parent_container=None,
                                  segments=None):
        if self.is_running or self.refuse_edit():
            return

        target_container = parent_container if parent_container is not None else self.variables
        if segments is None:
            segments = variable_module.path_to(self.variables, target_container)
            if segments is None:
                segments = []
        target_segments = segments + [key]
        t_idx = variable_module.menu_index_for_value(val)

        def on_var_saved(old_k, new_k, new_val):
            reference = variable_module.format_path(target_segments)
            rename = None
            if isinstance(target_container, dict) and str(new_k) != str(old_k):
                rename = new_k
            if isinstance(new_val, variable_module.FileValue):
                from webstudio.command_engine.handlers.variables import (
                    replace_variable_value,
                )
                try:
                    replace_variable_value(
                        command_target(self), reference, new_val, rename)
                except (CommandError, variable_module.VariableError) as exc:
                    show_error_toast(self, str(exc))
                    return
                return
            self.run_variable_command(
                variable_edit_command(reference, new_val, rename))

        is_container_item = parent_container is not None
        dialog = AddOrEditVariableDialog(
            parent=self,
            var_type_idx=t_idx,
            var_name=str(key),
            var_val=val,
            on_saved=on_var_saved,
            is_container_item=is_container_item,
            name_exists=(lambda n: n in target_container and n != key) if isinstance(target_container, dict) else None,
        )
        dialog.present()

    def delete_variable_item(self, container, key, segments=None):
        if self.is_running or self.refuse_edit():
            return
        if segments is None:
            segments = variable_module.path_to(self.variables, container)
        if segments is None:
            return
        reference = variable_module.format_path(list(segments) + [key])
        self.run_variable_command(variable_delete_command(reference))

    def delete_variable(self, name):
        self.delete_variable_item(self.variables, name)

    def _unique_var_name(self, base_name, container=None):
        """Return a name that does not overwrite an existing variable/key."""
        container = self.variables if container is None else container
        if not isinstance(container, dict):
            return base_name
        candidate = base_name
        counter = 1
        while candidate in container:
            candidate = f"{base_name}_{counter}"
            counter += 1
        return candidate

    def create_variables_content_widget(self):
        side_content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        side_content.add_css_class("variables-sidebar")
        side_content.set_margin_top(10)
        side_content.set_margin_bottom(10)
        side_content.set_margin_start(10)
        side_content.set_margin_end(10)

        search_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.var_search_entry = Gtk.SearchEntry()
        self.var_search_entry.set_placeholder_text("Search variables...")
        self.var_search_entry.set_hexpand(True)
        self.var_search_entry.connect("search-changed", self.on_var_search_changed)
        search_row.append(self.var_search_entry)

        # The eye is the usual reveal affordance for values that are normally
        # left out of the list.  It sits beside the search field so both list
        # controls are in one place.
        self.show_transient_icon = Gtk.Image.new_from_icon_name(
            Icon.SHOW)
        self.show_transient_vars_switch = Gtk.ToggleButton()
        self.show_transient_vars_switch.set_child(self.show_transient_icon)
        self.show_transient_vars_switch.add_css_class("flat")
        self.show_transient_vars_switch.set_tooltip_text(
            "Show transient values")
        self.show_transient_vars_switch.set_valign(Gtk.Align.CENTER)
        self.show_transient_vars_switch.connect(
            "toggled", self.on_show_transient_toggled)
        search_row.append(self.show_transient_vars_switch)

        side_content.append(search_row)

        self.var_list_box = Gtk.ListBox()
        self.var_list_box.add_css_class("boxed-list")
        self.var_list_box.add_css_class("library-list")
        self.var_list_box.set_margin_top(6)
        self.var_list_box.set_margin_bottom(6)
        self.var_list_box.set_margin_start(4)
        self.var_list_box.set_margin_end(4)

        var_list_wrapper = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        var_list_wrapper.set_valign(Gtk.Align.START)
        var_list_wrapper.append(self.var_list_box)

        # Keep the add control at the end of the list content, like the
        # actions list, instead of pinning it to the bottom of the sidebar.
        self.add_var_btn = Gtk.Button(icon_name=Icon.ADD)
        self.add_var_btn.set_tooltip_text("Add Variable")
        self.add_var_btn.add_css_class("suggested-action")
        self.add_var_btn.add_css_class("large-pill-btn")
        self.add_var_btn.set_halign(Gtk.Align.CENTER)
        self.add_var_btn.set_margin_top(16)
        self.add_var_btn.set_margin_bottom(16)
        self.add_var_btn.connect("clicked", self.on_add_variable_clicked)
        var_list_wrapper.append(self.add_var_btn)

        var_scrolled = Gtk.ScrolledWindow()
        var_scrolled.set_child(var_list_wrapper)
        var_scrolled.set_vexpand(True)
        self.var_scrolled = var_scrolled
        attach_edge_autoscroll(var_scrolled)

        # The empty state mirrors the actions view: the labelled add button is
        # below the placeholder, while the populated list uses the plus button.
        self.var_empty_page = Adw.StatusPage(
            icon_name=Icon.VARIABLES,
            title="No Variables Yet",
            description=("Use Add Variable below, or drop files and folders "
                         "here."),
        )
        self.var_empty_page.set_margin_top(12)
        self.var_empty_page.set_margin_bottom(12)
        self.var_empty_page.set_margin_start(8)
        self.var_empty_page.set_margin_end(8)

        empty_add_content = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        empty_add_content.set_halign(Gtk.Align.CENTER)
        empty_add_content.append(
            Gtk.Image.new_from_icon_name(Icon.ADD))
        self.empty_add_label = Gtk.Label(label="Add Variable")
        empty_add_content.append(self.empty_add_label)

        self.empty_add_var_btn = Gtk.Button()
        self.empty_add_var_btn.set_child(empty_add_content)
        self.empty_add_var_btn.set_tooltip_text("Add Variable")
        self.empty_add_var_btn.add_css_class("suggested-action")
        self.empty_add_var_btn.add_css_class("large-pill-btn")
        self.empty_add_var_btn.set_halign(Gtk.Align.CENTER)
        self.empty_add_var_btn.connect(
            "clicked", self.on_add_variable_clicked)

        self.var_empty_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=20)
        self.var_empty_box.set_valign(Gtk.Align.CENTER)
        self.var_empty_box.set_margin_top(40)
        self.var_empty_box.set_margin_bottom(40)
        self.var_empty_box.append(self.var_empty_page)
        self.var_empty_box.append(self.empty_add_var_btn)

        self.var_stack = Gtk.Stack()
        self.var_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.var_stack.set_transition_duration(180)
        self.var_stack.set_vexpand(True)
        self.var_stack.add_named(self.var_empty_box, "empty")
        self.var_stack.add_named(var_scrolled, "list")
        self.var_stack.add_css_class("var-drop-area")
        # The target sits on the stack so the empty state and the blank area
        # below the rows accept files too, not just the rows themselves.
        attach_file_drop_target(
            self.var_stack,
            lambda value: handle_external_drop(self, value))
        side_content.append(self.var_stack)

        return side_content

    def on_show_transient_toggled(self, _button=None):
        self.show_transient_vars = bool(
            self.show_transient_vars_switch.get_active())
        self.show_transient_icon.set_from_icon_name(
            Icon.HIDE if self.show_transient_vars
            else Icon.SHOW)
        self.show_transient_vars_switch.set_tooltip_text(
            "Hide transient values" if self.show_transient_vars
            else "Show transient values")
        self.rebuild_var_list()

    def promote_transient(self, name):
        """Name a transient value and make it a normal variable."""
        if self.is_running or self.refuse_edit():
            return
        from webstudio.variables import registry as variable_registry
        root = str(name or "").strip().lstrip("@")
        registry = getattr(self, "variable_meta", None) or []
        entry = variable_registry.find(registry, root)
        if entry is None or not getattr(entry, "transient", False):
            show_error_toast(self, f'"{root}" is not a transient value.')
            return

        def on_saved(old_name, new_name, _value):
            wanted = variable_module.normalize_name(new_name)
            rename = None if wanted == old_name else wanted
            self.run_variable_command(
                variable_promote_command(old_name, rename))

        dialog = AddOrEditVariableDialog(
            self,
            variable_module.menu_index(entry.type),
            var_name=root,
            on_saved=on_saved,
            promote=True,
            name_exists=lambda new_name: (
                new_name != root and (
                    new_name in self.variables
                    or variable_registry.find(registry, new_name) is not None)),
        )
        dialog.present()

    def configure_variable_row(self, row, path, value):
        """Tag rows for transient values shown by the reveal toggle."""
        from webstudio.variables import registry as variable_registry
        root = str(path or "").split(".", 1)[0].split("[", 1)[0]
        entry = variable_registry.find(
            getattr(self, "variable_meta", None) or [], root)
        if entry is None or not getattr(entry, "transient", False):
            return
        tag = Gtk.Label(label="Transient")
        tag.add_css_class("chip-blue")
        tag.set_valign(Gtk.Align.CENTER)
        tag.set_tooltip_text(
            "This value is used but not declared. Promote it to reuse it.")
        row.add_suffix(tag)
        row.set_subtitle("Transient value")

    def on_var_search_changed(self, entry):
        self.var_filter_text = entry.get_text()
        # Rebuilding the whole tree on every keystroke repeats blob preview
        # work and row construction while the user is still typing.
        pending = getattr(self, "_var_search_source", None)
        if pending is not None:
            GLib.source_remove(pending)
        self._var_search_source = GLib.timeout_add(
            180, self._apply_var_search)

    def _apply_var_search(self):
        self._var_search_source = None
        self.rebuild_var_list()
        return GLib.SOURCE_REMOVE

    def setup_variables_sidebar(self):
        self.var_sidebar_toolbar = Adw.ToolbarView()
        self.var_sidebar_header = Adw.HeaderBar()
        self.var_sidebar_header.set_show_title(True)
        # The panel is split in two, like the centre of the window: the
        # variables and files, and the subflows of the project.
        self.var_list_content = self.create_variables_content_widget()
        self.var_content_widget = self.build_library_stack(
            self.var_list_content)
        self.var_sidebar_header.set_title_widget(self.library_switcher)

        # The variables list overlays only part of the editor, but it can still
        # hide the left edge of the actions, so it gets the same panel-exit
        # affordance as the browser panel.  Shown only while overlaying.
        self.var_sidebar_back_btn = Gtk.Button(icon_name=Icon.BACK)
        self.var_sidebar_back_btn.set_tooltip_text("Return to the Actions Editor")
        self.var_sidebar_back_btn.add_css_class("panel-exit")
        self.var_sidebar_back_btn.connect(
            "clicked", lambda *_: self.main_split_view.set_show_sidebar(False)
        )
        self.var_sidebar_back_btn.set_visible(False)
        self.var_sidebar_header.pack_start(self.var_sidebar_back_btn)

        self.var_detach_btn = Gtk.Button(icon_name=Icon.DETACH)
        self.var_detach_btn.set_tooltip_text(
            "Detach Project Library into Separate Window")
        self.var_detach_btn.connect("clicked", self.on_var_detach_toggle_clicked)
        self.var_sidebar_header.pack_end(self.var_detach_btn)

        self.var_sidebar_toolbar.add_top_bar(self.var_sidebar_header)

        self.var_sidebar_toolbar.set_content(self.var_content_widget)
