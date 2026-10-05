# -*- coding: utf-8 -*-
"""The project manager window."""

import copy
import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw

from webstudio.project import backup_state_file, load_app_state
from webstudio.project.naming import is_safe_project_name, strip_project_extension
from webstudio.project.subflows import import_subflow_file, load_library
from webstudio.projects import library as project_library
from webstudio.projects import recent as recent_projects
from webstudio.projects.ui.confirm_replace import confirm_replace
from webstudio.projects.ui.export_dialog import ProjectExportDialog
from webstudio.projects.ui.import_project import open_or_import_project
from webstudio.projects.ui.run_view import ProjectRunHostMixin
from webstudio.settings.defaults import (
    DEFAULT_PROJECT_CONFIG, DEFAULT_VARIABLES,
)
from webstudio.ui.a11y import describe_icon_controls
from webstudio.ui import file_dialogs
from webstudio.ui.dialog_helpers import _plain_row, _scroll_boxed_list
from webstudio.ui.shell.errors import report_status_error, show_error_toast


class ProjectsDialog(ProjectRunHostMixin, Adw.Window):
    def __init__(self, parent, on_project_opened=None, *, standalone=False,
                 application=None):
        # The startup manager opens before the main window exists, so it
        # cannot be a transient child of that window.  In that mode it becomes
        # the first application window instead.
        if standalone:
            super().__init__()
            application = application or (
                parent.get_application() if parent is not None else None)
            if application is not None:
                self.set_application(application)
        else:
            super().__init__(transient_for=parent, modal=True)
        self.parent_window = parent
        self.on_project_opened = on_project_opened
        self._standalone = bool(standalone)
        # Live run state.  Projects run headlessly, so the manager owns the
        # run lifecycle instead of borrowing the editor's browser panel.
        self._run_active = False
        self._run_in_progress = False
        self._run_exit_after = False
        self._close_after_run = False
        self._run_failed_pending = False
        self._failed_index = None
        self._failed_snapshot = None
        self._failed_error = None
        self._run_deadline = None
        self._headless_window = None
        self._current_project_path = None
        self._run_poll_id = None
        # A successful run leaves a marker on its project row until the list
        # is refreshed or that project starts another run.
        self._last_run_outcomes = {}
        self.set_default_size(720, 720)
        # At launch this window represents the application itself, so it shows
        # the app name.  Reopening it from the headerbar is a project action,
        # so it keeps the manager title.
        self._base_title = "WebStudio" if standalone else "Manage Projects"
        self.set_title(self._base_title)

        self.toast_overlay = Adw.ToastOverlay()
        self.set_content(self.toast_overlay)

        # The manager is one column: the project list, with a bottom stack
        # that switches between Create/Open and the live headless run surface.
        self.toast_overlay.set_child(self._build_project_content())

        header_bar = Adw.HeaderBar()
        self._build_run_header(header_bar)
        if self._standalone:
            self._build_settings_button(header_bar)
        self.project_toolbar.add_top_bar(header_bar)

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
            "Open a project file, or import a copy into your library")
        self.btn_open_file.connect("clicked", self.on_open_file_clicked)

        # One full-width bottom stack: Create/Open while browsing, the live
        # run controls while a project is playing.  It sits outside the split
        # view so it also stays visible when the browser overlays the list.
        self.manager_body.append(self._build_bottom_stack())
        self.connect("close-request", self._on_run_close_request)

        self.refresh_projects_list()

        # Another program (or the app's own import) can add a project while
        # this window is open.  Refresh when the window is shown again and
        # whenever the managed directory changes.
        self.connect("map", lambda *_args: self.refresh_projects_list())
        from webstudio.ui.library_monitor import DirectoryWatcher
        self._project_watcher = DirectoryWatcher(
            project_library.projects_dir(), self.refresh_projects_list)

    def _build_settings_button(self, header_bar):
        """Open Settings from the manager when it is the root window."""
        self.settings_btn = Gtk.Button(
            icon_name="preferences-other-symbolic")
        self.settings_btn.set_tooltip_text("Settings")
        self.settings_btn.add_css_class("flat")
        self.settings_btn.set_accessible_role(Gtk.AccessibleRole.BUTTON)
        self.settings_btn.update_property(
            [Gtk.AccessibleProperty.LABEL], ["Settings"])
        self.settings_btn.connect("clicked", lambda _button: self.open_settings())
        header_bar.pack_start(self.settings_btn)

    def open_settings(self):
        """Show the application settings without requiring a visible editor."""
        editor = self._host()
        opener = getattr(editor, "open_settings_window", None)
        if callable(opener):
            return opener(transient_for=self)
        show_error_toast(
            self, "Settings are not available yet. Try again in a moment.")
        return None

    def build_page(self):
        """Return the manager's content for callers that embed it.

        The page already exists (``__init__`` built it); reusing it keeps the
        list and its live handlers intact rather than building a second set.
        """
        return getattr(self, "page", None) or self._build_body()

    def build_bottom_bar(self):
        """Return the Create/Open action bar, built once and cached.

        Built once and cached: the buttons can only live in one place, so a
        second call hands back the same bar instead of re-parenting them.
        """
        existing = getattr(self, "_bottom_bar", None)
        if existing is not None:
            return existing

        bar = Gtk.ActionBar()
        bar.set_valign(Gtk.Align.END)
        wrap = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        wrap.set_halign(Gtk.Align.CENTER)
        wrap.set_valign(Gtk.Align.CENTER)
        wrap.set_margin_top(10)
        wrap.set_margin_bottom(10)
        wrap.set_margin_start(12)
        wrap.set_margin_end(12)
        inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        inner.set_halign(Gtk.Align.CENTER)
        inner.set_valign(Gtk.Align.CENTER)
        for button in (self.btn_new_project, self.btn_open_file):
            button.set_valign(Gtk.Align.CENTER)
        inner.append(self.btn_new_project)
        inner.append(self.btn_open_file)
        wrap.append(inner)
        bar.set_center_widget(wrap)
        self._bottom_bar = bar
        return bar

    def _build_body(self):
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        body.set_hexpand(True)
        body.set_vexpand(True)
        self.page = body

        self.project_search_entry = Gtk.SearchEntry()
        self.project_search_entry.set_placeholder_text("Search projects...")
        self.project_search_entry.set_tooltip_text(
            "Filter projects by name or file path")
        self.project_search_entry.set_width_chars(34)
        self.project_search_entry.connect(
            "search-changed", self.on_project_search_changed)

        search_box = Gtk.CenterBox()
        search_box.set_hexpand(True)
        search_box.set_margin_top(24)
        search_box.set_margin_bottom(12)
        search_box.set_margin_start(24)
        search_box.set_margin_end(24)
        search_box.set_center_widget(self.project_search_entry)
        body.append(search_box)

        page = Adw.PreferencesPage()
        page.set_hexpand(True)
        page.set_vexpand(True)

        group = Adw.PreferencesGroup()
        page.add(group)

        self.list_box = Gtk.ListBox()
        self.list_box.add_css_class("boxed-list")
        self.list_box.set_valign(Gtk.Align.START)

        list_scroller = _scroll_boxed_list(self.list_box)
        list_scroller.set_vexpand(True)

        self.project_empty_page = Adw.StatusPage(
            icon_name="folder-symbolic",
            title="No Projects Yet",
            description=("Create a new project or open an existing project "
                         "file to get started."),
        )
        self.project_empty_page.set_vexpand(True)
        self.project_empty_page.set_margin_top(24)
        self.project_empty_page.set_margin_bottom(24)
        self.project_empty_page.set_margin_start(24)
        self.project_empty_page.set_margin_end(24)

        self.project_stack = Gtk.Stack()
        self.project_stack.set_transition_type(
            Gtk.StackTransitionType.CROSSFADE)
        self.project_stack.set_transition_duration(180)
        self.project_stack.set_vexpand(True)
        self.project_stack.add_named(list_scroller, "list")
        self.project_stack.add_named(self.project_empty_page, "empty")
        self.project_stack.set_visible_child_name("empty")
        group.add(self.project_stack)

        body.append(page)
        return body

    def on_project_search_changed(self, _entry):
        """Filter the project list as the search field changes."""
        self.refresh_projects_list()

    def refresh_projects_list(self):
        # A refresh discards transient run markers; the stored outcome is
        # only meant to survive the switch back from the run surface.
        outcomes = getattr(self, "_last_run_outcomes", None)
        if outcomes is not None:
            outcomes.clear()
        while child := self.list_box.get_first_child():
            self.list_box.remove(child)

        all_files = recent_projects.visible_projects()
        entry = getattr(self, "project_search_entry", None)
        query = entry.get_text().strip() if entry is not None else ""
        files = all_files
        if query:
            files = [
                filepath for filepath in files
                if project_library.project_matches(filepath, query)
            ]

        if not files:
            if query and all_files:
                self.project_empty_page.set_icon_name(
                    "system-search-symbolic")
                self.project_empty_page.set_title("No Projects Found")
                self.project_empty_page.set_description(
                    f"Nothing matches '{query}'.")
            else:
                self.project_empty_page.set_icon_name("folder-symbolic")
                self.project_empty_page.set_title("No Projects Yet")
                self.project_empty_page.set_description(
                    "Create a new project or open an existing project file "
                    "to get started.")
            self.project_stack.set_visible_child_name("empty")
            return

        self.project_stack.set_visible_child_name("list")

        for filepath in files:
            proj_name = project_library.project_name(filepath)

            row = _plain_row(title=proj_name, subtitle=filepath)
            # Lets the run surface pulse the row of the project being run.
            row._ws_project_path = filepath

            play_btn = self._icon_button(
                "media-playback-start-symbolic",
                "Run this project in the browser panel",
                lambda _b, path=filepath: self.on_play_project(path))
            row._ws_play_button = play_btn
            row.add_suffix(play_btn)

            edit_btn = self._icon_button(
                "document-edit-symbolic", "Open and Edit Project",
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
            self._apply_project_run_badge(
                filepath, self._last_run_outcomes.get(filepath))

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
        report_status_error(self, body, heading=heading)
        parent = self._host()
        if parent is not None:
            parent._show_error_dialog(
                heading, body, transient_for=transient_for or self)
            return
        dialog = Adw.MessageDialog(
            transient_for=transient_for or self, heading=heading, body=body)
        dialog.add_response("ok", "OK")
        dialog.present()

    def _toast(self, message):
        """Show manager-scoped feedback, including during startup."""
        self.toast_overlay.add_toast(Adw.Toast.new(message))

    def _dialog_parent(self):
        """The window dialogs should sit above: this manager."""
        return self

    def attach_parent_window(self, parent):
        """Attach the editor once the deferred startup build finishes."""
        self.parent_window = parent

    def _host(self):
        """Return the editor window, building it if the manager needs it."""
        parent = self.parent_window
        if parent is None:
            application = self.get_application()
            ensure = getattr(application, "ensure_main_window", None)
            if callable(ensure):
                parent = ensure()
                self.parent_window = parent
        return parent

    def _finish_project_switch(self):
        """Show the chosen project's window, then close the manager."""
        callback = self.on_project_opened
        if callable(callback):
            callback()
        self.close()

    def _blocked_by_run(self):
        """True when a headless run must finish before switching projects."""
        if getattr(self, "_run_active", False):
            show_error_toast(
                self, "Stop the current run before switching projects.")
            return True
        return False

    def on_edit_project(self, filepath):
        if self._blocked_by_run():
            return
        parent = self._host()
        if parent is None:
            show_error_toast(
                self, "The editor is still starting. Try again in a moment.")
            return

        def loaded():
            self.refresh_projects_list()
            self._finish_project_switch()

        parent.request_open_project(
            filepath, on_loaded=loaded, transient_for=self._dialog_parent()
        )

    def on_play_project(self, filepath):
        if getattr(self, "_run_active", False):
            show_error_toast(
                self, "Stop the current run before starting another project.")
            return
        # Load the project to get its actions, then run headlessly.
        try:
            actions, project_vars, config, _locked, _chat = load_app_state(
                filepath, DEFAULT_VARIABLES, DEFAULT_PROJECT_CONFIG)
        except Exception as exc:
            self._show_error(
                "Could Not Open Project",
                f"WebStudio could not read:\n{filepath}\n\n{exc}",
                transient_for=self._dialog_parent(),
            )
            return
        if not actions:
            name = project_library.project_name(filepath)
            show_error_toast(self, f"'{name}' has no actions to run.")
            return
        self._current_project_path = filepath
        self._enter_run_mode(
            project_library.project_name(filepath),
            loaded_state=(actions, project_vars, config, _chat))

    def on_open_file_clicked(self, button):
        def on_picked(path):
            parent = self._host()
            if parent is None:
                show_error_toast(
                    self, "The editor is still starting. Try again in a moment.")
                return
            open_or_import_project(
                parent, self._dialog_parent(), path,
                on_open=self.on_edit_project, on_error=self._show_error)

        file_dialogs.open_file(
            self._dialog_parent(),
            "Open or Import WebStudio Project",
            filters=file_dialogs.project_filter(),
            on_picked=on_picked,
        )

    def on_export_project(self, filepath, proj_name):
        def exported(path):
            self._toast(
                f"Exported '{proj_name}' to {os.path.basename(path)}.")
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
        parent = self._host()
        if parent is None:
            show_error_toast(
                self, "The editor is still starting. Try again in a moment.")
            return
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
        self._toast(
            f"Saved '{proj_name}' to Subflows as '{saved_as}'.")

    def on_delete_project(self, filepath, proj_name):
        if self._blocked_by_run():
            return
        active = getattr(self._host(), "state_file_path", None)
        if active and os.path.abspath(filepath) == os.path.abspath(active):
            self._show_error(
                "Project Is Open",
                f"'{proj_name}' is currently open. Switch to another project before deleting it.",
            )
            return

        dialog = Adw.MessageDialog(
            transient_for=self._dialog_parent(),
            heading=f"Remove Project '{proj_name}'?",
            body="Keep the file on disk and remove it from this list, or "
                 "delete the project file. A timestamped backup is kept "
                 "when deleting.",
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("keep", "Keep File")
        dialog.add_response("delete", "Delete File")
        dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("keep")
        dialog.set_close_response("cancel")

        def on_response(dlg, response_id):
            if response_id == "keep":
                recent_projects.forget_project(filepath)
                self.refresh_projects_list()
                return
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
            message = f"Deleted project '{proj_name}' from disk."
            if backup:
                message += f" Backup: {os.path.basename(backup)}"
            self._toast(message)

        dialog.connect("response", on_response)
        dialog.present()

    def on_rename_project(self, old_filepath, old_name):
        if self._blocked_by_run():
            return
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
            new_name = strip_project_extension(entry.get_text().strip())
            if not is_safe_project_name(new_name):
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
                parent = self._host()
                if (parent is not None
                        and os.path.abspath(
                            parent.state_file_path or "") == os.path.abspath(
                                old_filepath)):
                    parent.state_file_path = new_filepath
                recent_projects.forget_project(old_filepath)
                recent_projects.remember_project(new_filepath)
                self.refresh_projects_list()
                dialog.close()

            parent = self._host()
            if parent is None:
                show_error_toast(
                    self, "The editor is still starting. Try again in a moment.")
                return
            confirm_replace(
                parent, new_filepath, do_rename,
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
            name = strip_project_extension(entry.get_text().strip())
            if not is_safe_project_name(name):
                self._show_error(
                    "Invalid Project Name",
                    "Use a single file name without '/' or '\\' characters.",
                    transient_for=dialog,
                )
                return

            parent = self._host()
            if parent is None:
                show_error_toast(
                    self, "The editor is still starting. Try again in a moment.")
                return
            if parent.is_running:
                self._show_error(
                    "Automation Running",
                    "Stop the running automation before switching projects.",
                    transient_for=dialog,
                )
                return

            new_filepath = project_library.project_path(name)

            def do_create():
                # A new project starts truly empty: no starter actions and no
                # starter variables.  The open project's values and the
                # application templates are not inherited.
                variables = {}
                # New projects always start with the embedded browser and its
                # Default profile.  Browser choices are project-only, so they
                # are neither inherited from the open project nor from app
                # settings.  Execution settings stay app-wide.
                config = copy.deepcopy(getattr(
                    parent, "default_project_config", DEFAULT_PROJECT_CONFIG))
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
                self._finish_project_switch()

            def after_unsaved_guard():
                confirm_replace(
                    parent, new_filepath, do_create,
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
