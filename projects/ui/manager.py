# -*- coding: utf-8 -*-
"""The project manager window."""

import copy
import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw, Gio

from webstudio.project import backup_state_file
from webstudio.projects import library as project_library
from webstudio.ui.a11y import describe_icon_controls
from webstudio.ui.dialog_helpers import (
    _is_safe_project_name, _plain_row, _scroll_boxed_list,
    _strip_project_extension,
)
from webstudio.utils.files import atomic_copy_file


class ProjectsDialog(Adw.Window):
    def __init__(self, parent):
        super().__init__(transient_for=parent, modal=True)
        self.parent_window = parent
        self.set_default_size(520, 560)
        self.set_title("Manage Projects")

        toolbar_view = Adw.ToolbarView()
        self.set_content(toolbar_view)

        header_bar = Adw.HeaderBar()
        toolbar_view.add_top_bar(header_bar)

        toolbar_view.set_content(self._build_body())

        # Create/Import live in a bottom bar, matching the Profile Manager.
        self.btn_new_project = Gtk.Button(label="Create New Project")
        self.btn_new_project.add_css_class("suggested-action")
        self.btn_new_project.add_css_class("pill")
        self.btn_new_project.add_css_class("large-pill-btn")
        self.btn_new_project.set_tooltip_text("Start a new, empty project")
        self.btn_new_project.connect("clicked", self.on_create_new_project)

        self.btn_import_project = Gtk.Button(label="Import Project…")
        self.btn_import_project.add_css_class("pill")
        self.btn_import_project.add_css_class("large-pill-btn")
        self.btn_import_project.set_tooltip_text("Open an existing project file")
        self.btn_import_project.connect("clicked", self.on_import_project_clicked)

        # One action bar, built once: the Settings window reuses this very bar
        # rather than building a second one (a widget can only have one parent).
        toolbar_view.add_bottom_bar(self.build_bottom_bar())

        self.refresh_projects_list()

    def build_page(self):
        """The dialog's content, reusable by the Settings window.

        The page already exists (``__init__`` built it); reusing it keeps the
        list and its live handlers intact rather than building a second set.
        """
        return getattr(self, "page", None) or self._build_body()

    def build_bottom_bar(self):
        """The Create/Import action bar, reusable by the Settings window.

        Built once and cached: the buttons can only live in one place, so a
        second call hands back the same bar instead of re-parenting them.
        """
        existing = getattr(self, "_bottom_bar", None)
        if existing is not None:
            return existing

        bar = Gtk.ActionBar()
        wrap = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        wrap.set_halign(Gtk.Align.CENTER)
        wrap.set_margin_top(10)
        wrap.set_margin_bottom(10)
        wrap.set_margin_start(12)
        wrap.set_margin_end(12)
        inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        inner.set_halign(Gtk.Align.CENTER)
        inner.append(self.btn_new_project)
        inner.append(self.btn_import_project)
        wrap.append(inner)
        bar.set_center_widget(wrap)
        self._bottom_bar = bar
        return bar

    def _build_body(self):
        page = Adw.PreferencesPage()
        self.page = page

        group = Adw.PreferencesGroup()
        group.set_title("Saved Projects")
        group.set_description("Projects stored on disk in your WebStudio config")
        page.add(group)

        self.list_box = Gtk.ListBox()
        self.list_box.add_css_class("boxed-list")
        self.list_box.set_valign(Gtk.Align.START)
        group.add(_scroll_boxed_list(self.list_box))
        return page

    def refresh_projects_list(self):
        while child := self.list_box.get_first_child():
            self.list_box.remove(child)

        projects_dir = project_library.projects_dir()
        files = project_library.list_projects(projects_dir)

        if not files:
            row = _plain_row(title="No saved projects found", subtitle=projects_dir)
            self.list_box.append(row)
            return

        for filepath in files:
            proj_name = project_library.project_name(filepath)

            row = _plain_row(title=proj_name, subtitle=filepath)
            
            play_btn = Gtk.Button(icon_name="media-playback-start-symbolic")
            play_btn.add_css_class("suggested-action")
            play_btn.add_css_class("flat")
            play_btn.set_valign(Gtk.Align.CENTER)
            play_btn.set_tooltip_text("Run Automation Immediately")
            play_btn.connect("clicked", lambda b, path=filepath: self.on_play_project(path))
            row.add_suffix(play_btn)

            edit_btn = Gtk.Button(label="Edit")
            edit_btn.add_css_class("pill")
            edit_btn.set_valign(Gtk.Align.CENTER)
            edit_btn.set_tooltip_text("Open and Edit Project")
            edit_btn.connect("clicked", lambda b, path=filepath: self.on_edit_project(path))
            row.add_suffix(edit_btn)

            popover = Gtk.Popover()
            popover_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            popover_box.set_margin_top(6)
            popover_box.set_margin_bottom(6)
            popover_box.set_margin_start(6)
            popover_box.set_margin_end(6)

            exp_btn = Gtk.Button(label="Export Project")
            exp_btn.add_css_class("flat")
            exp_btn.set_halign(Gtk.Align.FILL)
            exp_btn.connect("clicked", lambda b, p=filepath, n=proj_name, pop=popover: [pop.popdown(), self.on_export_project(p, n)])
            popover_box.append(exp_btn)

            ren_btn = Gtk.Button(label="Rename Project")
            ren_btn.add_css_class("flat")
            ren_btn.set_halign(Gtk.Align.FILL)
            ren_btn.connect("clicked", lambda b, p=filepath, n=proj_name, pop=popover: [pop.popdown(), self.on_rename_project(p, n)])
            popover_box.append(ren_btn)

            del_btn = Gtk.Button(label="Delete Project")
            del_btn.add_css_class("flat")
            del_btn.add_css_class("error")
            del_btn.set_halign(Gtk.Align.FILL)
            del_btn.connect("clicked", lambda b, p=filepath, n=proj_name, pop=popover: [pop.popdown(), self.on_delete_project(p, n)])
            popover_box.append(del_btn)

            popover.set_child(popover_box)

            menu_btn = Gtk.MenuButton()
            menu_btn.set_icon_name("open-menu-symbolic")
            menu_btn.set_valign(Gtk.Align.CENTER)
            menu_btn.set_tooltip_text("Project Actions")
            menu_btn.set_popover(popover)
            row.add_suffix(menu_btn)

            describe_icon_controls(row)
            self.list_box.append(row)

    def _show_error(self, heading, body, transient_for=None):
        self.parent_window._show_error_dialog(heading, body, transient_for=transient_for or self)

    def _confirm_replace(self, path, on_replace, body, transient_for=None):
        """Ask before replacing an existing file, keeping a backup copy."""
        if not os.path.exists(path):
            on_replace()
            return

        dialog = Adw.MessageDialog(
            transient_for=transient_for or self,
            heading="Replace Existing File?",
            body=body,
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("replace", "Replace")
        dialog.set_response_appearance("replace", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")

        def on_response(dlg, response_id):
            if response_id != "replace":
                return
            backup = None
            try:
                backup = backup_state_file(path, reason="before-replace")
            except Exception as e:
                # Do not destroy a file we could not preserve a copy of.
                self._show_error(
                    "Could Not Back Up Existing File",
                    f"The existing file was not replaced because a backup could not be made:\n\n{e}",
                    transient_for=transient_for,
                )
                return
            if backup:
                self.parent_window.toast_overlay.add_toast(
                    Adw.Toast.new(f"Backup saved: {os.path.basename(backup)}")
                )
            on_replace()

        dialog.connect("response", on_response)
        dialog.present()

    def on_edit_project(self, filepath):
        def loaded():
            toast = Adw.Toast.new(f"Opened project: {project_library.project_name(filepath)}")
            self.parent_window.toast_overlay.add_toast(toast)
            self.close()

        self.parent_window.request_open_project(
            filepath, on_loaded=loaded, transient_for=self
        )

    def on_play_project(self, filepath):
        def loaded():
            self.close()
            if hasattr(self.parent_window, "on_play_stop_clicked"):
                self.parent_window.on_play_stop_clicked(None)
            toast = Adw.Toast.new(f"Running project: {project_library.project_name(filepath)}")
            self.parent_window.toast_overlay.add_toast(toast)

        self.parent_window.request_open_project(
            filepath, on_loaded=loaded, transient_for=self
        )

    def on_export_project(self, filepath, proj_name):
        dialog = Gtk.FileDialog.new()
        dialog.set_title(f"Export Project '{proj_name}'")
        dialog.set_initial_name(f"{proj_name}.webstudio")

        filter_webstudio = Gtk.FileFilter()
        filter_webstudio.set_name("WebStudio Projects (*.webstudio)")
        filter_webstudio.add_pattern("*.webstudio")
        
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(filter_webstudio)
        dialog.set_filters(filters)
        dialog.set_default_filter(filter_webstudio)

        def on_file_selected(dlg, res):
            try:
                file = dlg.save_finish(res)
            except Exception as e:
                print(f"Export cancelled or failed: {e}")
                return
            if not file:
                return

            dest_path = file.get_path()
            if not dest_path.lower().endswith(project_library.PROJECT_EXTENSION):
                dest_path += project_library.PROJECT_EXTENSION

            if os.path.abspath(dest_path) == os.path.abspath(filepath):
                self._show_error(
                    "Export Failed",
                    "Choose a different file name: exporting a project onto itself "
                    "would overwrite it with no benefit.",
                )
                return

            def do_export():
                try:
                    project_library.export_project(filepath, dest_path)
                except Exception as e:
                    self._show_error(
                        "Export Failed", f"Could not write:\n{dest_path}\n\n{e}")
                    return
                toast = Adw.Toast.new(f"Project '{proj_name}' exported successfully!")
                self.parent_window.toast_overlay.add_toast(toast)

            self._confirm_replace(
                dest_path,
                do_export,
                f"'{os.path.basename(dest_path)}' already exists.\n\n"
                "Replacing it will permanently overwrite the exported file.",
            )

        # Export the current edits, not an older copy on disk.
        active = getattr(self.parent_window, "state_file_path", None)
        if active and os.path.abspath(filepath) == os.path.abspath(active):
            if not self.parent_window.save_app_state():
                return

        dialog.save(self, None, on_file_selected)

    def on_import_project_clicked(self, button):
        dialog = Gtk.FileDialog.new()
        dialog.set_title("Import WebStudio Project")
        
        filter_webstudio = Gtk.FileFilter()
        filter_webstudio.set_name("WebStudio Projects (*.webstudio)")
        filter_webstudio.add_pattern("*.webstudio")
        
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(filter_webstudio)
        dialog.set_filters(filters)
        dialog.set_default_filter(filter_webstudio)

        def on_file_selected(dlg, res):
            try:
                file = dlg.open_finish(res)
            except Exception as e:
                print(f"Import cancelled or failed: {e}")
                return
            if not file:
                return

            src_path = file.get_path()
            base_name = os.path.basename(src_path)
            if not base_name.endswith(project_library.PROJECT_EXTENSION):
                base_name += project_library.PROJECT_EXTENSION
            dest_path = project_library.project_path(
                base_name[:-len(project_library.PROJECT_EXTENSION)])
            if os.path.abspath(src_path) == os.path.abspath(dest_path):
                self.refresh_projects_list()
                self.parent_window.toast_overlay.add_toast(
                    Adw.Toast.new(
                        f"'{project_library.project_name(base_name)}' is already "
                        "in your projects folder.")
                )
                return

            active = getattr(self.parent_window, "state_file_path", None)
            if active and os.path.abspath(dest_path) == os.path.abspath(active):
                self._show_error(
                    "Project Is Open",
                    "That project is currently open. Switch to another project before importing over it.",
                )
                return

            def do_import():
                try:
                    project_library.import_project(src_path, dest_path)
                except Exception as e:
                    self._show_error("Import Failed", f"Could not write:\n{dest_path}\n\n{e}")
                    return
                self.refresh_projects_list()
                toast = Adw.Toast.new(
                    f"Imported project '{project_library.project_name(base_name)}'")
                self.parent_window.toast_overlay.add_toast(toast)

            self._confirm_replace(
                dest_path,
                do_import,
                f"A project named '{project_library.project_name(base_name)}' already exists.\n\n"
                "Replacing it will permanently overwrite that project file.",
            )

        dialog.open(self, None, on_file_selected)

    def on_delete_project(self, filepath, proj_name):
        active = getattr(self.parent_window, "state_file_path", None)
        if active and os.path.abspath(filepath) == os.path.abspath(active):
            self._show_error(
                "Project Is Open",
                f"'{proj_name}' is currently open. Switch to another project before deleting it.",
            )
            return

        dialog = Adw.MessageDialog(
            transient_for=self,
            heading=f"Delete Project '{proj_name}'?",
            body="This removes the project from your projects list. "
                 "A timestamped backup copy is kept next to it so it can be recovered."
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("delete", "Delete")
        dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_close_response("cancel")

        def on_response(dlg, response_id):
            if response_id != "delete":
                return
            backup = None
            try:
                backup = backup_state_file(filepath, reason="deleted")
            except Exception as e:
                self._show_error(
                    "Delete Failed",
                    f"The project could not be backed up, so it was not deleted:\n\n{e}",
                )
                return
            try:
                project_library.delete_project(filepath)
            except Exception as e:
                self._show_error(
                    "Delete Failed",
                    f"Could not delete:\n{filepath}\n\n{e}"
                    + (f"\n\nA backup is available at:\n{backup}" if backup else ""),
                )
                return

            self.refresh_projects_list()
            message = f"Project '{proj_name}' deleted."
            if backup:
                message += f" Backup: {os.path.basename(backup)}"
            self.parent_window.toast_overlay.add_toast(Adw.Toast.new(message))

        dialog.connect("response", on_response)
        dialog.present()

    def on_rename_project(self, old_filepath, old_name):
        dialog = Adw.Window(transient_for=self, modal=True)
        dialog.set_default_size(360, 200)
        dialog.set_title("Rename Project")

        tb = Adw.ToolbarView()
        dialog.set_content(tb)
        hb = Adw.HeaderBar()
        tb.add_top_bar(hb)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        box.set_margin_top(20)
        box.set_margin_bottom(20)
        box.set_margin_start(20)
        box.set_margin_end(20)

        lbl = Gtk.Label(label="New Project Name:")
        lbl.set_halign(Gtk.Align.START)
        box.append(lbl)

        entry = Gtk.Entry()
        entry.set_text(old_name)
        entry.set_hexpand(True)
        box.append(entry)

        save_btn = Gtk.Button(label="Save Name")
        save_btn.add_css_class("suggested-action")
        save_btn.add_css_class("pill")
        save_btn.set_margin_top(8)
        box.append(save_btn)

        tb.set_content(box)

        def on_save(btn):
            new_name = _strip_project_extension(entry.get_text().strip())
            if not _is_safe_project_name(new_name):
                self._show_error(
                    "Invalid Project Name",
                    "Use a single file name without '/' or '\\' characters.",
                    transient_for=dialog,
                )
                return
            if new_name == old_name:
                dialog.close()
                return

            new_filepath = project_library.project_path(
                new_name, os.path.dirname(old_filepath))

            def do_rename():
                try:
                    new_filepath = project_library.rename_project(
                        old_filepath, new_name)
                except Exception as e:
                    self._show_error(
                        "Rename Failed",
                        f"Could not rename the project:\n\n{e}",
                        transient_for=dialog,
                    )
                    return
                if os.path.abspath(self.parent_window.state_file_path or "") == os.path.abspath(old_filepath):
                    self.parent_window.state_file_path = new_filepath
                self.refresh_projects_list()
                dialog.close()
                self.parent_window.toast_overlay.add_toast(
                    Adw.Toast.new(f"Project renamed to '{new_name}'.")
                )

            self._confirm_replace(
                new_filepath,
                do_rename,
                f"A project named '{new_name}' already exists.\n\n"
                "Replacing it will permanently overwrite that project file.",
                transient_for=dialog,
            )

        save_btn.connect("clicked", on_save)
        entry.connect("activate", on_save)
        dialog.present()

    def on_create_new_project(self, button):
        dialog = Adw.Window(transient_for=self, modal=True)
        dialog.set_default_size(360, 200)
        dialog.set_title("New Project")

        tb = Adw.ToolbarView()
        dialog.set_content(tb)
        hb = Adw.HeaderBar()
        tb.add_top_bar(hb)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        box.set_margin_top(20)
        box.set_margin_bottom(20)
        box.set_margin_start(20)
        box.set_margin_end(20)

        lbl = Gtk.Label(label="Project Name:")
        lbl.set_halign(Gtk.Align.START)
        box.append(lbl)

        entry = Gtk.Entry()
        entry.set_placeholder_text("my_new_project")
        entry.set_hexpand(True)
        box.append(entry)

        create_btn = Gtk.Button(label="Create Project")
        create_btn.add_css_class("suggested-action")
        create_btn.add_css_class("pill")
        create_btn.set_margin_top(8)
        box.append(create_btn)

        tb.set_content(box)

        def on_create(btn):
            name = _strip_project_extension(entry.get_text().strip())
            if not _is_safe_project_name(name):
                self._show_error(
                    "Invalid Project Name",
                    "Use a single file name without '/' or '\\' characters.",
                    transient_for=dialog,
                )
                return

            parent = self.parent_window
            if parent.is_running:
                self._show_error(
                    "Automation Running",
                    "Stop the running automation before switching projects.",
                    transient_for=dialog,
                )
                return

            new_filepath = project_library.project_path(name)

            def do_create():
                variables = copy.deepcopy(parent.default_variables)
                # New projects inherit from the application-wide settings, not
                # from whatever the currently open project uses.
                config = copy.deepcopy(parent.default_webdriver_config)
                # Write the new project *before* switching the editor over, so a
                # disk error leaves the currently open project untouched.
                if not project_library.create_project(
                        new_filepath, variables, config):
                    self._show_error(
                        "Could Not Create Project",
                        f"WebStudio could not write to:\n{new_filepath}",
                        transient_for=dialog,
                    )
                    return
                parent._adopt_project(new_filepath, [], variables, config)
                dialog.close()
                self.refresh_projects_list()
                parent.toast_overlay.add_toast(
                    Adw.Toast.new(f"Created and opened project: {name}")
                )

            def after_unsaved_guard():
                self._confirm_replace(
                    new_filepath,
                    do_create,
                    f"A project named '{name}' already exists.\n\n"
                    "Creating this project will replace its contents with an empty project "
                    "(a backup copy is kept first).",
                    transient_for=dialog,
                )

            parent.guard_unsaved_changes(
                after_unsaved_guard, "create a new project", transient_for=dialog
            )

        create_btn.connect("clicked", on_create)
        entry.connect("activate", on_create)
        dialog.present()
