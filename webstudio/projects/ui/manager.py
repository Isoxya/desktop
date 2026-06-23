# -*- coding: utf-8 -*-
"""The project manager window."""

import copy
import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw, Gio

from webstudio.project import backup_state_file
from webstudio.project.subflows import import_subflow_file, load_library
from webstudio.projects import library as project_library
from webstudio.projects import recent as recent_projects
from webstudio.projects.ui.confirm_replace import confirm_replace
from webstudio.projects.ui.export_dialog import ProjectExportDialog
from webstudio.projects.ui.import_project import ProjectImporter
from webstudio.ui.a11y import describe_icon_controls
from webstudio.ui.dialog_helpers import (
    _is_safe_project_name, _plain_row, _scroll_boxed_list,
    _strip_project_extension,
)


class ProjectsDialog(Adw.Window):
    def __init__(self, parent, on_project_opened=None):
        super().__init__(transient_for=parent, modal=True)
        self.parent_window = parent
        self.on_project_opened = on_project_opened
        self.set_default_size(520, 560)
        self.set_title("Manage Projects")

        toolbar_view = Adw.ToolbarView()
        self.set_content(toolbar_view)

        header_bar = Adw.HeaderBar()
        toolbar_view.add_top_bar(header_bar)

        toolbar_view.set_content(self._build_body())

        # Create/Open live in a bottom bar, matching the Profile Manager.
        self.btn_new_project = Gtk.Button(label="Create New Project")
        self.btn_new_project.add_css_class("suggested-action")
        self.btn_new_project.add_css_class("pill")
        self.btn_new_project.add_css_class("large-pill-btn")
        self.btn_new_project.set_tooltip_text("Start a new, empty project")
        self.btn_new_project.connect("clicked", self.on_create_new_project)

        self.btn_open_file = Gtk.Button(label="Open File…")
        self.btn_open_file.add_css_class("pill")
        self.btn_open_file.add_css_class("large-pill-btn")
        self.btn_open_file.set_tooltip_text(
            "Open a project file from anywhere on disk")
        self.btn_open_file.connect("clicked", self.on_open_file_clicked)

        self.btn_import_project = Gtk.Button(label="Import Project…")
        self.btn_import_project.add_css_class("pill")
        self.btn_import_project.add_css_class("large-pill-btn")
        self.btn_import_project.connect("clicked", self.on_import_project)

        self.btn_export_project = Gtk.Button(label="Export Project…")
        self.btn_export_project.add_css_class("pill")
        self.btn_export_project.add_css_class("large-pill-btn")
        self.btn_export_project.set_tooltip_text(
            "Export the open project as a portable bundle")
        self.btn_export_project.connect(
            "clicked", self.on_export_active_project)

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
        """The Create/Open action bar, reusable by the Settings window.

        Built once and cached: the buttons can only live in one place, so a
        second call hands back the same bar instead of re-parenting them.
        """
        existing = getattr(self, "_bottom_bar", None)
        if existing is not None:
            return existing

        bar = Gtk.ActionBar()
        wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        wrap.set_halign(Gtk.Align.CENTER)
        wrap.set_margin_top(10)
        wrap.set_margin_bottom(10)
        wrap.set_margin_start(12)
        wrap.set_margin_end(12)
        inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        inner.set_halign(Gtk.Align.CENTER)
        inner.append(self.btn_new_project)
        inner.append(self.btn_open_file)
        wrap.append(inner)
        extras = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        extras.set_halign(Gtk.Align.CENTER)
        extras.append(self.btn_import_project)
        extras.append(self.btn_export_project)
        wrap.append(extras)
        bar.set_center_widget(wrap)
        self._bottom_bar = bar
        return bar

    def _build_body(self):
        page = Adw.PreferencesPage()
        self.page = page

        group = Adw.PreferencesGroup()
        group.set_title("Recent Projects")
        group.set_description(
            "Recently opened project files that are still on disk")
        page.add(group)

        self.list_box = Gtk.ListBox()
        self.list_box.add_css_class("boxed-list")
        self.list_box.set_valign(Gtk.Align.START)
        group.add(_scroll_boxed_list(self.list_box))
        return page

    def refresh_projects_list(self):
        self.btn_export_project.set_sensitive(
            bool(getattr(self.parent_window, "state_file_path", None)))
        while child := self.list_box.get_first_child():
            self.list_box.remove(child)

        files = recent_projects.visible_projects()

        if not files:
            row = _plain_row(
                title="No projects found",
                subtitle="Open a project file or create a new one")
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

            edit_btn = self._icon_button(
                "document-open-symbolic", "Open and Edit Project",
                lambda _b, path=filepath: self.on_edit_project(path))
            row.add_suffix(edit_btn)

            popover = Gtk.Popover()
            popover_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            popover_box.set_margin_top(6)
            popover_box.set_margin_bottom(6)
            popover_box.set_margin_start(6)
            popover_box.set_margin_end(6)

            export_btn = Gtk.Button(label="Export Project…")
            export_btn.add_css_class("flat")
            export_btn.set_halign(Gtk.Align.FILL)
            export_btn.connect(
                "clicked",
                lambda b, p=filepath, n=proj_name, pop=popover: [
                    pop.popdown(), self.on_export_project(p, n)])
            popover_box.append(export_btn)

            subflow_btn = Gtk.Button(label="Save to Subflows")
            subflow_btn.add_css_class("flat")
            subflow_btn.set_halign(Gtk.Align.FILL)
            subflow_btn.connect(
                "clicked",
                lambda b, p=filepath, n=proj_name, pop=popover: [
                    pop.popdown(), self.on_save_to_subflows(p, n)])
            popover_box.append(subflow_btn)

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

    @staticmethod
    def _icon_button(icon, tooltip, callback):
        button = Gtk.Button(icon_name=icon)
        button.add_css_class("flat")
        button.set_valign(Gtk.Align.CENTER)
        button.set_tooltip_text(tooltip)
        button.set_accessible_role(Gtk.AccessibleRole.BUTTON)
        button.update_property([Gtk.AccessibleProperty.LABEL], [tooltip])
        button.connect("clicked", callback)
        return button

    def _show_error(self, heading, body, transient_for=None):
        self.parent_window._show_error_dialog(heading, body, transient_for=transient_for or self)

    def _dialog_parent(self):
        """The window dialogs should sit above, usually the embedded Settings."""
        return getattr(self.parent_window, "_settings_window", None) or self

    def _finish_project_switch(self):
        """Leave the manager after a project opens, closing Settings if embedded."""
        self.close()
        callback = self.on_project_opened
        if callable(callback):
            callback()

    def on_edit_project(self, filepath):
        def loaded():
            self.refresh_projects_list()
            toast = Adw.Toast.new(
                f"Opened project: {project_library.project_name(filepath)}")
            self.parent_window.toast_overlay.add_toast(toast)
            self._finish_project_switch()

        self.parent_window.request_open_project(
            filepath, on_loaded=loaded, transient_for=self._dialog_parent()
        )

    def on_play_project(self, filepath):
        def loaded():
            self.refresh_projects_list()
            self._finish_project_switch()
            if hasattr(self.parent_window, "on_play_stop_clicked"):
                self.parent_window.on_play_stop_clicked(None)
            toast = Adw.Toast.new(
                f"Running project: {project_library.project_name(filepath)}")
            self.parent_window.toast_overlay.add_toast(toast)

        self.parent_window.request_open_project(
            filepath, on_loaded=loaded, transient_for=self._dialog_parent()
        )

    def on_open_file_clicked(self, button):
        dialog = Gtk.FileDialog.new()
        dialog.set_title("Open WebStudio Project")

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
            except Exception:
                return
            path = file.get_path() if file is not None else None
            if path:
                self.on_edit_project(path)

        dialog.open(self._dialog_parent(), None, on_file_selected)

    def on_import_project(self, _button):
        ProjectImporter(
            self.parent_window, self._dialog_parent(),
            on_done=self._after_import, on_error=self._show_error).start()

    def _after_import(self, path, already):
        self.refresh_projects_list()
        name = project_library.project_name(path)
        message = (f"'{name}' is already in your projects folder."
                   if already else f"Imported project '{name}'.")
        self.parent_window.toast_overlay.add_toast(Adw.Toast.new(message))

    def on_export_active_project(self, _button):
        path = getattr(self.parent_window, "state_file_path", None)
        if not path:
            self._show_error(
                "No Project Open", "Open a project before exporting it.")
            return
        self.on_export_project(path, project_library.project_name(path))

    def on_export_project(self, filepath, proj_name):
        def exported(path):
            self.parent_window.toast_overlay.add_toast(Adw.Toast.new(
                f"Exported '{proj_name}' to {os.path.basename(path)}."))
        ProjectExportDialog(self._dialog_parent(), filepath, proj_name,
                            on_exported=exported).present()

    def on_save_to_subflows(self, filepath, proj_name):
        from webstudio.project.bundle import bundle_extras

        subflows, profile = bundle_extras(filepath)
        if not subflows and profile is None:
            self._save_to_subflows(filepath, proj_name)
            return

        from webstudio.browser.ui.profile_prompt import prompt_bundle_extras

        def on_choice(choice):
            if choice is None:
                return
            self._save_to_subflows(
                filepath, proj_name,
                install_embedded_profile=choice["install_profile"],
                install_embedded_subflows=choice["install_subflows"],
                profile_name=choice["profile_name"],
                profile_token=choice["profile_token"],
            )

        prompt_bundle_extras(
            self._dialog_parent(), profile, subflows, on_choice)

    def _save_to_subflows(self, filepath, proj_name,
                          install_embedded_profile=True,
                          install_embedded_subflows=True,
                          profile_name=None, profile_token=None):
        parent = self.parent_window
        active = getattr(parent, "state_file_path", None)
        if active and os.path.abspath(active) == os.path.abspath(filepath):
            if not parent.save_app_state():
                return
        try:
            subflow = import_subflow_file(
                filepath,
                install_embedded_profile=install_embedded_profile,
                install_embedded_subflows=install_embedded_subflows,
                profile_name=profile_name,
                profile_token=profile_token,
            )
        except Exception as exc:
            self._show_error(
                "Could Not Save to Subflows",
                f"The project could not be copied into the subflow library:"
                f"\n\n{exc}")
            return

        parent.subflows = load_library()
        settings_window = getattr(parent, "_settings_window", None)
        refresh = getattr(settings_window, "refresh_subflows", None)
        if callable(refresh):
            refresh()
        saved_as = str(subflow.get("name") or proj_name)
        parent.toast_overlay.add_toast(Adw.Toast.new(
            f"Saved '{proj_name}' to Subflows as '{saved_as}'."))

    def on_delete_project(self, filepath, proj_name):
        active = getattr(self.parent_window, "state_file_path", None)
        if active and os.path.abspath(filepath) == os.path.abspath(active):
            self._show_error(
                "Project Is Open",
                f"'{proj_name}' is currently open. Switch to another project before deleting it.",
            )
            return

        dialog = Adw.MessageDialog(
            transient_for=self._dialog_parent(),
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

            recent_projects.forget_project(filepath)
            self.refresh_projects_list()
            message = f"Project '{proj_name}' deleted."
            if backup:
                message += f" Backup: {os.path.basename(backup)}"
            self.parent_window.toast_overlay.add_toast(Adw.Toast.new(message))

        dialog.connect("response", on_response)
        dialog.present()

    def on_rename_project(self, old_filepath, old_name):
        dialog = Adw.Window(transient_for=self._dialog_parent(), modal=True)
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
                recent_projects.forget_project(old_filepath)
                recent_projects.remember_project(new_filepath)
                self.refresh_projects_list()
                dialog.close()
                self.parent_window.toast_overlay.add_toast(
                    Adw.Toast.new(f"Project renamed to '{new_name}'.")
                )

            confirm_replace(
                self.parent_window, new_filepath, do_rename,
                f"A project named '{new_name}' already exists.\n\n"
                "Replacing it will permanently overwrite that project file.",
                transient_for=dialog, on_error=self._show_error,
            )

        save_btn.connect("clicked", on_save)
        entry.connect("activate", on_save)
        dialog.present()

    def on_create_new_project(self, button):
        dialog = Adw.Window(transient_for=self._dialog_parent(), modal=True)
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
                self._finish_project_switch()

            def after_unsaved_guard():
                confirm_replace(
                    self.parent_window, new_filepath, do_create,
                    f"A project named '{name}' already exists.\n\n"
                    "Creating this project will replace its contents with an empty project "
                    "(a backup copy is kept first).",
                    transient_for=dialog, on_error=self._show_error,
                )

            parent.guard_unsaved_changes(
                after_unsaved_guard, "create a new project", transient_for=dialog
            )

        create_btn.connect("clicked", on_create)
        entry.connect("activate", on_create)
        dialog.present()
