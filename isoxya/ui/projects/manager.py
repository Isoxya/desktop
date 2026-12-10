# -*- coding: utf-8 -*-
"""The project manager window."""

import copy
import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw

from isoxya.ui.key_handling import close_on_escape
from isoxya.projects.core import backup_state_file
from isoxya.projects.core.naming import is_safe_project_name, strip_project_extension
from isoxya.projects import library as project_library
from isoxya.projects import recent as recent_projects
from isoxya.settings import project_automation
from isoxya.ui.projects.confirm_replace import confirm_replace
from isoxya.ui.projects.export_dialog import ProjectExportDialog
from isoxya.ui.projects.import_project import open_or_import_project
from isoxya.ui.projects.run_cards import ProjectRunCardsMixin
from isoxya.settings.defaults import DEFAULT_PROJECT_CONFIG
from isoxya.ui.a11y import describe_icon_controls
from isoxya.ui import file_dialogs
from isoxya.ui.dialog_helpers import _plain_row, _scroll_boxed_list
from isoxya.ui.shell.errors import report_status_error, show_error_toast

from isoxya.ui.icons import Icon


class ProjectsDialog(ProjectRunCardsMixin, Adw.Window):
    def __init__(self, parent, on_project_opened=None, *, standalone=False,
                 application=None):
        # The manager is always an independent application window.  It can
        # stay behind the editor, where the user put it, or move to another
        # workspace or monitor.  At startup it opens before the editor exists.
        super().__init__()
        application = application or (
            parent.get_application() if parent is not None else None)
        if application is not None:
            self.set_application(application)
        self.parent_window = parent
        self.on_project_opened = on_project_opened
        self._standalone = bool(standalone)
        # Runs belong to the application; each project card shows its own.
        self._follow_runs()
        self.set_default_size(720, 720)
        # At launch this window represents the application itself, so it shows
        # the app name.  Reopening it from the headerbar is a project action,
        # so it keeps the manager title.
        self._base_title = "Isoxya" if standalone else "Manage Projects"
        self.set_title(self._base_title)

        self.toast_overlay = Adw.ToastOverlay()
        # The tour is an overlay child of the whole manager, so it can dim the
        # header and the Create/Open bar together.
        self.root_overlay = Gtk.Overlay()
        self.root_overlay.set_child(self.toast_overlay)
        self.set_content(self.root_overlay)

        # The manager is one column: the project list and the Create/Open bar.
        self.toast_overlay.set_child(self._build_project_content())

        header_bar = Adw.HeaderBar()
        self._build_manager_header(header_bar)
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

        self.manager_body.append(self.build_bottom_bar())
        self.connect("close-request", self._on_run_close_request)

        self.refresh_projects_list()

        # Another program (or the app's own import) can add a project while
        # this window is open.  Refresh when the window is shown again and
        # whenever the managed directory changes.
        self.connect("map", lambda *_args: self.refresh_projects_list())
        from isoxya.ui.library_monitor import DirectoryWatcher
        self._project_watcher = DirectoryWatcher(
            project_library.projects_dir(), self.refresh_projects_list)

    def _build_settings_button(self, header_bar):
        """Open Settings from the manager when it is the root window."""
        self.settings_btn = Gtk.Button(
            icon_name=Icon.APP_SETTINGS)
        self.settings_btn.set_tooltip_text("Settings")
        self.settings_btn.add_css_class("flat")
        self.settings_btn.set_accessible_role(Gtk.AccessibleRole.BUTTON)
        self.settings_btn.update_property(
            [Gtk.AccessibleProperty.LABEL], ["Settings"])
        self.settings_btn.connect("clicked", lambda _button: self.open_settings())
        header_bar.pack_start(self.settings_btn)

    def start_interface_tour(self, include_welcome=True, on_finish=None,
                             on_skip=None):
        """Show the welcome/project tour over this manager window."""
        from isoxya.ui.onboarding import manager_steps, show_tour

        existing = getattr(self, "_interface_tour", None)
        if existing is not None:
            return existing
        steps = manager_steps(self)
        if not include_welcome:
            steps = steps[1:]
        tour = show_tour(
            self.root_overlay, steps, on_finish=on_finish, on_skip=on_skip,
            on_closed=lambda: setattr(self, "_interface_tour", None))
        self._interface_tour = tour
        return tour

    def open_settings(self):
        """Show the application settings without requiring a visible editor."""
        editor = self._host()
        opener = getattr(editor, "open_settings_window", None)
        if callable(opener):
            return opener()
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
        self.list_box.add_css_class("project-list")
        self.list_box.set_valign(Gtk.Align.START)

        list_scroller = _scroll_boxed_list(self.list_box)
        list_scroller.set_vexpand(True)

        self.project_empty_page = Adw.StatusPage(
            icon_name=Icon.PROJECTS,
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
                    Icon.SEARCH)
                self.project_empty_page.set_title("No Projects Found")
                self.project_empty_page.set_description(
                    f"Nothing matches '{query}'.")
            else:
                self.project_empty_page.set_icon_name(Icon.PROJECTS)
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
            # The card itself is the edit control: clicking anywhere that is
            # not an action button opens the project.  Lets a run find the
            # card of its project too.  _decorate_run_card inserts the play
            # button after the journal/log so that the log keeps the leftmost
            # action slot in every run state.
            row._ws_project_path = filepath
            row.set_activatable(True)
            row.connect(
                "activated",
                lambda _row, path=filepath: self.on_edit_project(path))
            play_btn = self._icon_button(
                Icon.RUN, "Run this project",
                lambda _b, path=filepath: self.on_play_project(path))
            row._ws_play_button = play_btn

            # ActionRow.add_prefix() prepends, so the automation toggle is
            # added last to become the card's leftmost widget.  The run's
            # spinner or result icon follows it; run controls stay on the right.
            self._decorate_run_card(row, filepath)
            self._decorate_automation_toggle(row, filepath)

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
            menu_btn.set_icon_name(Icon.MENU)
            menu_btn.set_valign(Gtk.Align.CENTER)
            menu_btn.set_tooltip_text("Project Actions")
            menu_btn.set_popover(popover)
            row.add_suffix(menu_btn)

            describe_icon_controls(row)
            self.list_box.append(row)
            # A run that was going before this list was built shows again.
            self._render_card(row, self._registry.get(filepath))

    def _decorate_automation_toggle(self, row, filepath):
        """Add the per-machine automatic-run switch to a card's start."""
        enabled = project_automation.is_project_enabled(filepath)

        switch = Gtk.Switch()
        switch.set_active(enabled)
        switch.set_valign(Gtk.Align.CENTER)
        switch.set_tooltip_text("Allow automatic runs for this project")
        switch.update_property(
            [Gtk.AccessibleProperty.LABEL],
            ["Allow automatic runs for this project"])
        switch.connect(
            "notify::active",
            lambda control, _param, path=filepath:
                self._on_automation_toggled(control, path))

        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        controls.set_valign(Gtk.Align.CENTER)
        controls.append(switch)

        row._ws_automation_switch = switch
        row.add_prefix(controls)

    def _on_automation_toggled(self, switch, filepath):
        """Save a switch change without opening the row it belongs to."""
        if getattr(switch, "_ws_automation_updating", False):
            return
        enabled = switch.get_active()
        if not project_automation.set_project_enabled(filepath, enabled):
            switch._ws_automation_updating = True
            try:
                switch.set_active(not enabled)
            finally:
                switch._ws_automation_updating = False
            show_error_toast(
                self,
                "Could not save the automatic-run setting for this project.")
            return
        self._refresh_automatic_runs()

    def _refresh_automatic_runs(self):
        """Ask the application-owned trigger service to re-arm its timers."""
        application = self.get_application()
        if application is None and self.parent_window is not None:
            getter = getattr(self.parent_window, "get_application", None)
            if callable(getter):
                application = getter()
        refresh = getattr(application, "refresh_project_triggers", None)
        if callable(refresh):
            refresh()

    @staticmethod
    def _icon_button(icon, tooltip, callback):
        button = Gtk.Button(icon_name=icon)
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

    def on_edit_project(self, filepath):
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
            "Open or Import Isoxya Project",
            filters=file_dialogs.project_filter(),
            on_picked=on_picked,
        )

    def on_export_project(self, filepath, proj_name):
        def exported(path):
            self._toast(
                f"Exported '{proj_name}' to {os.path.basename(path)}.")
        ProjectExportDialog(self._dialog_parent(), filepath, proj_name,
                            on_exported=exported).present()

    def on_delete_project(self, filepath, proj_name):
        if self._refuse_while_running(filepath, "delete"):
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
                project_automation.forget_project(filepath)
                self._refresh_automatic_runs()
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
            project_automation.forget_project(filepath)
            self._refresh_automatic_runs()
            self.refresh_projects_list()
            message = f"Deleted project '{proj_name}' from disk."
            if backup:
                message += f" Backup: {os.path.basename(backup)}"
            self._toast(message)

        dialog.connect("response", on_response)
        dialog.present()

    def on_rename_project(self, old_filepath, old_name):
        if self._refuse_while_running(old_filepath, "rename"):
            return
        dialog = Adw.Window(transient_for=self._dialog_parent(), modal=True)
        close_on_escape(dialog)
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
                migrated = project_automation.migrate_project(
                    old_filepath, new_filepath)
                recent_projects.forget_project(old_filepath)
                recent_projects.remember_project(new_filepath)
                self._refresh_automatic_runs()
                self.refresh_projects_list()
                dialog.close()
                if not migrated:
                    self._toast(
                        "Renamed the project, but could not update its "
                        "automatic-run setting.")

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
        close_on_escape(dialog)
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
                        f"Isoxya could not write to:\n{new_filepath}",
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
