# -*- coding: utf-8 -*-
import os
import glob
import json
import copy
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw, Gdk, Gio, GLib

from webstudio.state import (
    save_app_state as write_state_file,
    backup_state_file,
)
from webstudio.utils.helpers import atomic_copy_file
from webstudio.browser.builtin import (
    BROWSER_LABEL as BUILTIN_BROWSER_LABEL,
    BROWSER_NAME as BUILTIN_BROWSER_NAME,
    BROWSER_TYPE as BUILTIN_BROWSER_TYPE,
)


def _plain_row(title="", subtitle=""):
    row = Adw.ActionRow(title=title, subtitle=subtitle)
    row.set_use_markup(False)
    return row


def _scroll_boxed_list(list_box, inset=6):
    """Return a scroller that shows a ``boxed-list`` without clipping it.

    A ``boxed-list`` paints a shadow just outside its bounds, so it needs a
    small inset.  The inset must live on a holder *inside* the scroller: any
    padding on the scroller itself is part of the scrollable area and gets
    cropped, which is what made the list look cut off on three sides.
    """
    holder = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    holder.set_margin_top(inset)
    holder.set_margin_bottom(inset)
    holder.set_margin_start(inset)
    holder.set_margin_end(inset)
    holder.append(list_box)

    scrolled = Gtk.ScrolledWindow()
    scrolled.set_vexpand(True)
    scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    scrolled.set_child(holder)
    return scrolled


def _call_on_saved(handler, config, new_name):
    """Invoke a settings save callback, tolerating the older zero-arg form.

    The dialog gained a ``(config, new_name)`` signature so app and project
    settings can be stored differently; callbacks that still take no arguments
    keep working.
    """
    import inspect

    try:
        params = inspect.signature(handler).parameters
    except (TypeError, ValueError):
        return handler(config, new_name)

    required = [p for p in params.values()
                if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
                and p.default is p.empty]
    has_varargs = any(p.kind == p.VAR_POSITIONAL for p in params.values())
    if has_varargs or len(required) >= 2 or len(params) >= 2:
        return handler(config, new_name)
    if len(params) == 0:
        return handler()
    return handler(config)


def _is_safe_project_name(name):
    """Reject names that would escape the projects directory or be ambiguous."""
    if not name or name.strip() != name or name in (".", ".."):
        return False
    if name.startswith("."):
        return False
    if os.sep in name or "/" in name or "\\" in name:
        return False
    if os.altsep and os.altsep in name:
        return False
    return True


def _strip_project_extension(name):
    if name.endswith(".webstudio"):
        return name[: -len(".webstudio")]
    return name


# --------------------------------------------------------------------------- #
# Helpers for the browser profile flows
# --------------------------------------------------------------------------- #
def _run_bg(worker, on_ok, on_err):
    """Run ``worker`` off the UI thread; deliver the result via the main loop."""
    import threading

    def target():
        try:
            result = worker()
        except Exception as exc:
            GLib.idle_add(on_err, exc)
            return
        GLib.idle_add(on_ok, result)

    threading.Thread(target=target, daemon=True).start()


def _wsp_filter():
    filter_wsp = Gtk.FileFilter()
    filter_wsp.set_name("WebStudio Profiles (*.wsp)")
    filter_wsp.add_pattern("*.wsp")
    filters = Gio.ListStore.new(Gtk.FileFilter)
    filters.append(filter_wsp)
    return filter_wsp, filters


def _open_wsp_file(parent, on_picked):
    """Ask for a .wsp file to import; ``on_picked(path)`` on success."""
    dialog = Gtk.FileDialog.new()
    dialog.set_title("Import Browser Profile")
    filter_wsp, filters = _wsp_filter()
    dialog.set_filters(filters)
    dialog.set_default_filter(filter_wsp)

    def on_file_selected(dlg, res):
        try:
            file = dlg.open_finish(res)
        except Exception:
            return  # cancelled
        if file and file.get_path():
            on_picked(file.get_path())

    dialog.open(parent, None, on_file_selected)
    return dialog


def _save_wsp_file(parent, initial_name, on_picked):
    """Ask where to export a profile; ``on_picked(path)`` on success."""
    dialog = Gtk.FileDialog.new()
    dialog.set_title("Export Browser Profile")
    dialog.set_initial_name(initial_name)
    filter_wsp, filters = _wsp_filter()
    dialog.set_filters(filters)
    dialog.set_default_filter(filter_wsp)

    def on_file_selected(dlg, res):
        try:
            file = dlg.save_finish(res)
        except Exception:
            return  # cancelled
        if not file or not file.get_path():
            return
        dest = file.get_path()
        if not dest.lower().endswith(".wsp"):
            dest += ".wsp"
        on_picked(dest)

    dialog.save(parent, None, on_file_selected)
    return dialog


def _fmt_size(num):
    try:
        num = float(num)
    except (TypeError, ValueError):
        return "?"
    for unit in ("B", "KB", "MB", "GB"):
        if num < 1024 or unit == "GB":
            return f"{num:.1f} {unit}" if unit != "B" else f"{int(num)} B"
        num /= 1024
    return f"{num:.1f} GB"


def _fmt_mtime(ts):
    import time
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(float(ts)))
    except (TypeError, ValueError, OSError):
        return "?"


def _toast(owner, message):
    """Show a toast on the main window reachable from a dialog."""
    win = getattr(owner, "main_window", None) \
        or getattr(owner, "parent_window", None)
    overlay = getattr(win, "toast_overlay", None)
    if overlay is not None:
        overlay.add_toast(Adw.Toast.new(message))
    else:
        print(message)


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

        toolbar_view.set_content(page)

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

        project_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        project_bar.set_halign(Gtk.Align.CENTER)
        project_bar.append(self.btn_new_project)
        project_bar.append(self.btn_import_project)

        # `set_center_widget` ignores the widget's own margins, so the padding
        # goes on a wrapper the bar actually lays out.
        project_wrap = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        project_wrap.set_halign(Gtk.Align.CENTER)
        project_wrap.set_margin_top(10)
        project_wrap.set_margin_bottom(10)
        project_wrap.set_margin_start(12)
        project_wrap.set_margin_end(12)
        project_wrap.append(project_bar)

        bottom_bar = Gtk.ActionBar()
        bottom_bar.set_center_widget(project_wrap)
        toolbar_view.add_bottom_bar(bottom_bar)

        self.refresh_projects_list()

    def refresh_projects_list(self):
        while child := self.list_box.get_first_child():
            self.list_box.remove(child)

        projects_dir = os.path.expanduser("~/.config/webstudio/projects/")
        os.makedirs(projects_dir, exist_ok=True)
        
        pattern = os.path.join(projects_dir, "*.webstudio")
        files = glob.glob(pattern)

        if not files:
            row = _plain_row(title="No saved projects found", subtitle=projects_dir)
            self.list_box.append(row)
            return

        for filepath in sorted(files):
            filename = os.path.basename(filepath)
            proj_name = filename[:-10]  # Fixed: len(".webstudio") is 10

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
            menu_btn.set_popover(popover)
            row.add_suffix(menu_btn)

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
            toast = Adw.Toast.new(f"Opened project: {os.path.basename(filepath)[:-10]}")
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
            toast = Adw.Toast.new(f"Running project: {os.path.basename(filepath)[:-10]}")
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
            if not dest_path.endswith(".webstudio"):
                dest_path += ".webstudio"

            if os.path.abspath(dest_path) == os.path.abspath(filepath):
                self._show_error(
                    "Export Failed",
                    "Choose a different file name: exporting a project onto itself "
                    "would overwrite it with no benefit.",
                )
                return

            def do_export():
                try:
                    atomic_copy_file(filepath, dest_path)
                except Exception as e:
                    self._show_error("Export Failed", f"Could not write:\n{dest_path}\n\n{e}")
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
            projects_dir = os.path.expanduser("~/.config/webstudio/projects/")
            os.makedirs(projects_dir, exist_ok=True)

            base_name = os.path.basename(src_path)
            if not base_name.endswith(".webstudio"):
                base_name += ".webstudio"

            dest_path = os.path.join(projects_dir, base_name)
            if os.path.abspath(src_path) == os.path.abspath(dest_path):
                self.refresh_projects_list()
                self.parent_window.toast_overlay.add_toast(
                    Adw.Toast.new(f"'{base_name[:-10]}' is already in your projects folder.")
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
                    atomic_copy_file(src_path, dest_path)
                except Exception as e:
                    self._show_error("Import Failed", f"Could not write:\n{dest_path}\n\n{e}")
                    return
                self.refresh_projects_list()
                toast = Adw.Toast.new(f"Imported project '{base_name[:-10]}'")
                self.parent_window.toast_overlay.add_toast(toast)

            self._confirm_replace(
                dest_path,
                do_import,
                f"A project named '{base_name[:-10]}' already exists.\n\n"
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
                if os.path.exists(filepath):
                    os.remove(filepath)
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

            projects_dir = os.path.dirname(old_filepath)
            new_filepath = os.path.join(projects_dir, f"{new_name}.webstudio")

            def do_rename():
                try:
                    os.replace(old_filepath, new_filepath)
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

            projects_dir = os.path.expanduser("~/.config/webstudio/projects/")
            os.makedirs(projects_dir, exist_ok=True)
            new_filepath = os.path.join(projects_dir, f"{name}.webstudio")

            def do_create():
                variables = copy.deepcopy(parent.default_variables)
                # New projects inherit from the application-wide settings, not
                # from whatever the currently open project uses.
                config = copy.deepcopy(parent.default_webdriver_config)
                # Write the new project *before* switching the editor over, so a
                # disk error leaves the currently open project untouched.
                if not write_state_file(new_filepath, [], variables, config):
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


class ChildTypePickerDialog(Adw.Window):
    def __init__(self, parent, container, on_type_chosen):
        super().__init__(transient_for=parent, modal=True)
        self.set_default_size(360, 260)
        self.set_title("Select Child Variable Type")

        tb = Adw.ToolbarView()
        self.set_content(tb)
        hb = Adw.HeaderBar()
        tb.add_top_bar(hb)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        box.set_margin_top(20)
        box.set_margin_bottom(20)
        box.set_margin_start(20)
        box.set_margin_end(20)

        lbl = Gtk.Label(label="Choose type for new child item:")
        lbl.set_halign(Gtk.Align.START)
        box.append(lbl)

        self.dropdown = Gtk.DropDown.new(
            Gtk.StringList.new(["String", "Int", "Boolean", "List", "Dictionary", "File", "Folder"]), 
            None
        )
        self.dropdown.set_selected(0)
        box.append(self.dropdown)

        btn = Gtk.Button(label="Continue")
        btn.add_css_class("suggested-action")
        btn.add_css_class("pill")
        btn.set_margin_top(12)
        btn.connect("clicked", lambda b: [self.close(), on_type_chosen(self.dropdown.get_selected())])
        box.append(btn)

        tb.set_content(box)


class UserPromptDialog(Adw.Window):
    def __init__(self, parent, prompt_title, prompt_message, on_submitted):
        super().__init__(transient_for=parent, modal=True)
        self.on_submitted = on_submitted
        self._submitted = False
        self.connect("close-request", self._on_close_request)
        self.set_default_size(380, 220)
        self.set_title(prompt_title or "User Input Required")

        toolbar_view = Adw.ToolbarView()
        self.set_content(toolbar_view)

        header_bar = Adw.HeaderBar()
        toolbar_view.add_top_bar(header_bar)

        content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        content_box.set_margin_top(20)
        content_box.set_margin_bottom(20)
        content_box.set_margin_start(20)
        content_box.set_margin_end(20)
        toolbar_view.set_content(content_box)

        lbl = Gtk.Label(label=prompt_message or "Please provide input:")
        lbl.set_halign(Gtk.Align.START)
        lbl.set_wrap(True)
        content_box.append(lbl)

        self.entry = Gtk.Entry()
        self.entry.set_hexpand(True)
        self.entry.connect("activate", self.on_submit_clicked)
        content_box.append(self.entry)

        submit_btn = Gtk.Button(label="Submit Input")
        submit_btn.add_css_class("suggested-action")
        submit_btn.add_css_class("pill")
        submit_btn.set_margin_top(8)
        submit_btn.connect("clicked", self.on_submit_clicked)
        content_box.append(submit_btn)

    def _on_close_request(self, window):
        # Closing without submitting must still release the worker thread waiting for an answer.
        if not self._submitted:
            self._submitted = True
            self.on_submitted("")
        return False

    def on_submit_clicked(self, button):
        if self._submitted:
            return
        self._submitted = True
        self.on_submitted(self.entry.get_text())
        self.close()


class KeyboardShortcutsDialog(Adw.Window):
    def __init__(self, parent):
        super().__init__(transient_for=parent, modal=True)
        self.set_default_size(420, 500)
        self.set_title("Keyboard Shortcuts")

        toolbar_view = Adw.ToolbarView()
        self.set_content(toolbar_view)

        header_bar = Adw.HeaderBar()
        toolbar_view.add_top_bar(header_bar)

        content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        content_box.set_margin_top(20)
        content_box.set_margin_bottom(20)
        content_box.set_margin_start(20)
        content_box.set_margin_end(20)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)

        list_box = Gtk.ListBox()
        list_box.add_css_class("boxed-list")

        shortcuts = [
            ("Ctrl + Z", "Undo last workflow or variable modification"),
            ("Ctrl + Y", "Redo last undone action"),
            ("Ctrl + C", "Copy currently focused action"),
            ("Ctrl + V", "Paste copied action into active workflow"),
            ("Ctrl + S", "Save workflow state to disk"),
        ]

        for keys, desc in shortcuts:
            row = _plain_row(title=keys, subtitle=desc)
            list_box.append(row)

        scrolled.set_child(list_box)
        content_box.append(scrolled)
        toolbar_view.set_content(content_box)


class WebDriverConfigDialog(Adw.Window):
    # Sentinel entries in the profile dropdown: they open a flow instead of
    # selecting a profile.  The selector itself only lists imported .wsp
    # profiles from the profile library.
    NEW_PROFILE_ITEM = "New Profile…"
    IMPORT_BROWSER_ITEM = "Import from Browser…"
    IMPORT_FILE_ITEM = "Import from File…"
    MANAGE_ITEM = "Manage Profiles…"
    SENTINEL_ITEMS = (NEW_PROFILE_ITEM, IMPORT_BROWSER_ITEM,
                      IMPORT_FILE_ITEM, MANAGE_ITEM)

    # The dialog serves two jobs.  In "app" mode it edits the application-wide
    # defaults new projects inherit from; in "project" mode it edits only the
    # currently open project and can rename or lock it.
    MODE_APP = "app"
    MODE_PROJECT = "project"

    def __init__(self, parent, config_dict, on_saved, on_reset=None, title=None,
                 mode=MODE_APP, project_name=None, project_locked=False,
                 on_rename=None, on_lock_toggle=None):
        super().__init__(transient_for=parent, modal=True)
        self.parent_window = parent
        self.config_dict = config_dict
        self.on_saved = on_saved
        self.on_reset = on_reset
        self.mode = mode
        self.project_name = project_name
        self._project_locked = bool(project_locked)
        self.on_rename = on_rename
        self.on_lock_toggle = on_lock_toggle

        self.set_default_size(560, 640)
        self.set_title(title or (
            "Project Settings" if mode == self.MODE_PROJECT
            else "Preferences"))

        toolbar_view = Adw.ToolbarView()
        self.set_content(toolbar_view)

        header_bar = Adw.HeaderBar()
        toolbar_view.add_top_bar(header_bar)

        # A PreferencesPage is the canonical GNOME container for grouped
        # settings: it supplies the standard page margins and spacing, so the
        # groups are not pinned to the window edges.
        page = Adw.PreferencesPage()
        self.page = page
        toolbar_view.set_content(page)

        # ---- Project identity + lock (project mode only) -------------------- #
        # Both live in one group at the top, so the two things that are about
        # *this project* as a whole read as a single, coherent block.
        self.name_entry = None
        self.lock_switch = None
        if self.mode == self.MODE_PROJECT:
            project_group = Adw.PreferencesGroup()
            project_group.set_title("This Project")
            project_group.set_description(
                "Applies only to the project that is currently open.")

            name_row = Adw.EntryRow()
            name_row.set_title("Name")
            name_row.set_text(project_name or "")
            name_row.set_show_apply_button(True)
            name_row.connect("apply", self.on_name_applied)
            # Also rename while typing (debounced), so a name is never lost by
            # closing the dialog without pressing Enter/Apply.
            name_row.connect("changed", self._on_name_changed)
            self.name_entry = name_row
            self.name_row = name_row
            project_group.add(name_row)

            lock_row = Adw.SwitchRow()
            lock_row.set_title("Lock Editing")
            lock_row.set_subtitle(
                "Actions and variables become read-only, so a working automation "
                "cannot be damaged by a stray click, drag or delete.")
            lock_row.set_active(self._project_locked)
            lock_row.connect("notify::active", self.on_lock_switch_toggled)
            self.lock_switch = lock_row
            project_group.add(lock_row)

            page.add(project_group)

        browser_group = Adw.PreferencesGroup()
        browser_group.set_title("Browser")
        page.add(browser_group)
        self.browser_group = browser_group

        self.available_browsers = self.scan_installed_browsers()
        # The built-in browser ships with WebStudio and needs no driver, so it
        # is always the first choice in the dropdown.
        self.available_browsers.insert(0, {
            "label": BUILTIN_BROWSER_LABEL,
            "name": BUILTIN_BROWSER_NAME,
            "type": BUILTIN_BROWSER_TYPE,
            "app_id": "",
            "exec": "",
        })
        browser_labels = [b["label"] for b in self.available_browsers]

        if not browser_labels:
            browser_labels = ["Chrome"]
            self.available_browsers = [{"label": "Chrome", "name": "Chrome", "type": "system", "app_id": "com.google.Chrome", "exec": "google-chrome"}]

        self.browser_model = Gtk.StringList.new(browser_labels)
        self.browser_dropdown = Adw.ComboRow()
        self.browser_dropdown.set_title("Browser")
        self.browser_dropdown.set_model(self.browser_model)
        self.browser_dropdown.connect("notify::selected", self.on_browser_row_changed)

        curr_browser_name = self.config_dict.get("browser", "Chrome")
        curr_browser_type = self.config_dict.get("browser_type", "system")
        curr_app_id = self.config_dict.get("browser_app_id", "com.google.Chrome")

        selected_idx = 0
        for i, b in enumerate(self.available_browsers):
            if b["name"] == curr_browser_name and b["type"] == curr_browser_type and b["app_id"] == curr_app_id:
                selected_idx = i
                break
        else:
            # Older configs may miss browser_app_id; still restore name+type.
            for i, b in enumerate(self.available_browsers):
                if b["name"] == curr_browser_name and b["type"] == curr_browser_type:
                    selected_idx = i
                    break
        self.browser_dropdown.set_selected(selected_idx)
        self.browser_group.add(self.browser_dropdown)

        self.profile_model = Gtk.StringList.new(["Default"])
        self.profile_dropdown = Adw.ComboRow()
        self.profile_dropdown.set_title("Profile")
        self.profile_dropdown.set_model(self.profile_model)
        self.profile_dropdown.connect("notify::selected", self._on_profile_row_changed)
        self.browser_group.add(self.profile_dropdown)
        # Kept for callers/tests that toggled the old label's visibility.
        self.lbl_profile = self.profile_dropdown

        selector_row = Adw.ComboRow()
        selector_row.set_title("Default Selector")
        selector_row.set_subtitle("How elements are located by default")
        self.selectors_list = ["XPath", "CSS Selector", "ID", "Class Name", "Name", "Tag Name"]
        self.selector_model = Gtk.StringList.new(self.selectors_list)
        self.selector_dropdown = selector_row
        selector_row.set_model(self.selector_model)
        curr_selector = self.config_dict.get("default_selector", "XPath")
        try:
            selector_row.set_selected(self.selectors_list.index(curr_selector))
        except ValueError:
            selector_row.set_selected(0)
        selector_row.connect("notify::selected", self._on_setting_changed)
        self.browser_group.add(selector_row)

        verbose_row = Adw.SwitchRow()
        verbose_row.set_title("Verbose Logging")
        verbose_row.set_subtitle(
            "Show detailed step-by-step execution and variable/subscript "
            "lookups in the log")
        self.verbose_switch = verbose_row
        verbose_row.set_active(self.config_dict.get("verbose_logging", False))
        verbose_row.connect("notify::active", self._on_setting_changed)
        self.browser_group.add(verbose_row)

        # ---- Flatpak helper (only relevant to a flatpak Firefox) ----------- #
        self.override_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.override_box.add_css_class("code-editor-frame")
        self.override_box.set_margin_top(8)
        self.override_box.set_margin_bottom(8)
        self.override_box.set_margin_start(12)
        self.override_box.set_margin_end(12)

        override_desc = Gtk.Label(
            label="To let GeckoDriver reach a flatpak Firefox profile, grant "
                  "host filesystem access with these overrides:"
        )
        override_desc.set_halign(Gtk.Align.START)
        override_desc.set_wrap(True)
        self.override_box.append(override_desc)

        cmd1_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.cmd1_entry = Gtk.Entry()
        self.cmd1_entry.set_text("flatpak override --user --filesystem=host org.mozilla.firefox")
        self.cmd1_entry.set_hexpand(True)
        self.cmd1_entry.set_editable(False)
        cmd1_box.append(self.cmd1_entry)

        copy1_btn = Gtk.Button(icon_name="edit-copy-symbolic")
        copy1_btn.set_tooltip_text("Copy Override Command")
        copy1_btn.connect("clicked", lambda b: self.copy_to_clipboard(self.cmd1_entry.get_text()))
        cmd1_box.append(copy1_btn)

        run1_btn = Gtk.Button(label="Apply")
        run1_btn.add_css_class("suggested-action")
        run1_btn.set_tooltip_text("Apply override immediately via background process")
        run1_btn.connect("clicked", lambda b: self.run_shell_cmd(self.cmd1_entry.get_text(), "Firefox Flatpak override applied successfully!"))
        cmd1_box.append(run1_btn)
        self.override_box.append(cmd1_box)

        cmd2_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.cmd2_entry = Gtk.Entry()
        self.cmd2_entry.set_text("flatpak override --user --reset org.mozilla.firefox")
        self.cmd2_entry.set_hexpand(True)
        self.cmd2_entry.set_editable(False)
        cmd2_box.append(self.cmd2_entry)

        copy2_btn = Gtk.Button(icon_name="edit-copy-symbolic")
        copy2_btn.set_tooltip_text("Copy Reset Command")
        copy2_btn.connect("clicked", lambda b: self.copy_to_clipboard(self.cmd2_entry.get_text()))
        cmd2_box.append(copy2_btn)

        run2_btn = Gtk.Button(label="Reset")
        run2_btn.add_css_class("destructive-action")
        run2_btn.set_tooltip_text("Reset overrides immediately via background process")
        run2_btn.connect("clicked", lambda b: self.run_shell_cmd(self.cmd2_entry.get_text(), "Firefox Flatpak override reset successfully!"))
        cmd2_box.append(run2_btn)
        self.override_box.append(cmd2_box)

        flatpak_group = Adw.PreferencesGroup()
        flatpak_group.set_title("Firefox Flatpak Helper")
        flatpak_group.add(self.override_box)
        self.flatpak_group = flatpak_group
        page.add(flatpak_group)

        if self.mode == self.MODE_APP:
            # Only the application-wide defaults can be reset; a single project
            # has no "reset" that would not also wipe the user's work.
            reset_group = Adw.PreferencesGroup()
            reset_group.set_title("Reset")
            reset_row = Adw.ActionRow()
            reset_row.set_title("Reset Application to Defaults")
            reset_row.set_subtitle(
                "Keeps a timestamped backup of the current project first.")
            reset_btn = Gtk.Button(label="Reset")
            reset_btn.add_css_class("destructive-action")
            reset_btn.set_valign(Gtk.Align.CENTER)
            reset_btn.connect("clicked", self.on_reset_clicked)
            reset_row.add_suffix(reset_btn)
            reset_group.add(reset_row)
            page.add(reset_group)

        self.populate_profile_list()
        self._sync_flatpak_helper()

    def _on_setting_changed(self, *_args):
        if getattr(self, "_loading", False):
            return
        self._apply_config()

    def _on_profile_row_changed(self, dropdown, pspec):
        """Handle a profile choice, then persist it live."""
        self.on_profile_selection_changed(dropdown, pspec)
        if getattr(self, "_ignore_profile_select", False):
            return
        names = getattr(self, "_profile_names", [])
        idx = dropdown.get_selected()
        if 0 <= idx < len(names) and names[idx] in self.SENTINEL_ITEMS:
            return
        self._on_setting_changed()

    def _apply_config(self):
        """Persist the current widget values; returns True on success.

        The dialog's ``config_dict`` is re-synced to the window's live dict
        afterwards, because the save handler may rebind its config.  Without
        this the dialog would keep writing into an orphaned copy and later
        edits would silently miss the real one.
        """
        new_config = self._collect_config()
        ok = _call_on_saved(self.on_saved, new_config, None) is not False
        live = self._live_config()
        if live is not None and live is not self.config_dict:
            self.config_dict = live
        return ok

    def _live_config(self):
        """The window's current config for this dialog's mode, if reachable."""
        parent = self.parent_window
        if parent is None:
            return None
        if self.mode == self.MODE_PROJECT:
            return getattr(parent, "webdriver_config", None)
        return getattr(parent, "default_webdriver_config", None)

    def _sync_flatpak_helper(self):
        """Show the Flatpak helper only for a flatpak Firefox.

        Hiding the whole group matters: hiding just the inner box leaves the
        "Firefox Flatpak Helper" heading behind with nothing under it.
        """
        b_idx = self.browser_dropdown.get_selected()
        browser_obj = (self.available_browsers[b_idx]
                       if 0 <= b_idx < len(self.available_browsers) else None)
        show = bool(browser_obj
                    and browser_obj["name"] == "Firefox"
                    and browser_obj["type"] == "flatpak")
        self.override_box.set_visible(show)
        self.flatpak_group.set_visible(show)

    def on_browser_row_changed(self, *_args):
        """Reflect the new browser's options, then apply."""
        self._sync_flatpak_helper()
        self.on_browser_selection_changed()

    def _on_name_changed(self, row):
        """Debounce typing in the name row, then rename."""
        if getattr(self, "_ignore_name_change", False):
            return
        source = getattr(self, "_name_debounce_id", None)
        if source is not None:
            try:
                GLib.source_remove(source)
            except Exception:
                pass
        # 600 ms of quiet before touching the filesystem.
        self._name_debounce_id = GLib.timeout_add(600, self._commit_name_from_row)

    def _commit_name_from_row(self):
        self._name_debounce_id = None
        row = getattr(self, "name_entry", None)
        if row is not None:
            self.on_name_applied(row)
        return False

    def on_name_applied(self, row):
        """Rename the project from the name row (or restore it if invalid)."""
        candidate = _strip_project_extension((row.get_text() or "").strip())
        if not candidate or candidate == self.project_name:
            return
        if not _is_safe_project_name(candidate):
            self._set_name_text(self.project_name or "")
            error = Adw.MessageDialog(
                transient_for=self,
                heading="Invalid Project Name",
                body="Use a single file name without '/' or '\\' characters.",
            )
            error.add_response("ok", "OK")
            error.set_default_response("ok")
            error.set_close_response("ok")
            error.present()
            self._name_error_dialog = error
            return
        if self.on_rename is not None and self.on_rename(candidate) is False:
            self._set_name_text(self.project_name or "")
            return
        self.project_name = candidate

    def _set_name_text(self, text):
        """Set the name row without re-triggering the debounced rename."""
        row = getattr(self, "name_entry", None)
        if row is None:
            return
        self._ignore_name_change = True
        try:
            row.set_text(text)
        finally:
            self._ignore_name_change = False

    def on_lock_switch_toggled(self, switch, pspec):
        """Forward the lock switch to the window's confirmed lock flow.

        The confirmation is asynchronous, so the switch is not snapped back
        here: the window re-syncs it (via ``sync_lock_switch``) once the
        project's real lock state changes, including when the user cancels.
        """
        if getattr(self, "_ignore_lock_switch", False):
            return
        handler = self.on_lock_toggle
        if handler is None:
            return
        handler(None)

    def sync_lock_switch(self, locked):
        """Reflect the project's real lock state without re-triggering the flow."""
        switch = getattr(self, "lock_switch", None)
        if switch is None:
            return
        self._ignore_lock_switch = True
        try:
            switch.set_active(bool(locked))
        finally:
            self._ignore_lock_switch = False

    def copy_to_clipboard(self, text):
        display = Gdk.Display.get_default()
        clipboard = display.get_clipboard()
        clipboard.set(text)
        toast = Adw.Toast.new("Command copied to clipboard!")
        self.parent_window.toast_overlay.add_toast(toast)

    def run_shell_cmd(self, cmd, success_msg):
        import subprocess
        try:
            in_flatpak = os.path.exists("/.flatpak-info")
            full_cmd = f"flatpak-spawn --host {cmd}" if in_flatpak else cmd
            res = subprocess.run(full_cmd, shell=True, capture_output=True, text=True, timeout=5)
            if res.returncode == 0:
                toast = Adw.Toast.new(success_msg)
            else:
                toast = Adw.Toast.new(f"Command failed: {res.stderr.strip() or res.stdout.strip()}")
            self.parent_window.toast_overlay.add_toast(toast)
        except Exception as e:
            toast = Adw.Toast.new(f"Error executing command: {e}")
            self.parent_window.toast_overlay.add_toast(toast)

    def scan_installed_browsers(self):
        from webstudio.browser import profiles as browser_profiles
        return browser_profiles.installed_browsers()

    def current_browser_token(self):
        """Library token (``webstudio``/``chrome``/...) of the chosen browser."""
        from webstudio.browser import profiles as browser_profiles
        idx = self.browser_dropdown.get_selected()
        browser_obj = (self.available_browsers[idx]
                       if 0 <= idx < len(self.available_browsers) else None)
        if browser_obj is None:
            return browser_profiles.BUILTIN_TOKEN
        return browser_profiles.browser_token(browser_obj["name"],
                                              browser_obj["type"])

    def populate_profile_list(self):
        """Fill the profile selector from the .wsp profile library.

        The selector only shows imported profiles of the current browser plus
        sentinel entries for the import/management flows — it never lists a
        browser's own live profile directories.
        """
        from webstudio.browser import profiles as browser_profiles
        token = self.current_browser_token()
        records = browser_profiles.list_library_profiles(token)
        names = [r["name"] for r in records]
        if token == browser_profiles.BUILTIN_TOKEN:
            sentinels = [self.NEW_PROFILE_ITEM, self.IMPORT_FILE_ITEM,
                         self.MANAGE_ITEM]
        else:
            sentinels = [self.IMPORT_BROWSER_ITEM, self.IMPORT_FILE_ITEM,
                         self.MANAGE_ITEM]
        all_names = names + sentinels
        self._profile_names = all_names
        self._profile_records = records
        curr = (self.config_dict.get("builtin_profile")
                if token == browser_profiles.BUILTIN_TOKEN
                else self.config_dict.get("profile")) \
            or browser_profiles.DEFAULT_PROFILE
        self._ignore_profile_select = True
        try:
            self.profile_dropdown.set_model(Gtk.StringList.new(all_names))
            try:
                self.profile_dropdown.set_tooltip_text(
                    "Imported profiles (.wsp archives) for the selected "
                    "browser:\n" + browser_profiles.library_root())
            except Exception:
                pass
            if curr in names:
                self.profile_dropdown.set_selected(names.index(curr))
            elif names:
                self.profile_dropdown.set_selected(0)
            else:
                self.profile_dropdown.set_selected(0)
        finally:
            self._ignore_profile_select = False

        idx = self.browser_dropdown.get_selected()
        browser_obj = (self.available_browsers[idx]
                       if 0 <= idx < len(self.available_browsers) else None)
        self.lbl_profile.set_visible(True)
        self.profile_dropdown.set_visible(True)
        self._sync_flatpak_helper()

    def select_profile_by_name(self, name):
        """Select ``name`` (or the first entry) without firing the handler."""
        names = getattr(self, "_profile_names", [])
        idx = names.index(name) if name in names else 0
        self._ignore_profile_select = True
        try:
            self.profile_dropdown.set_selected(idx)
        finally:
            self._ignore_profile_select = False

    def on_browser_selection_changed(self):
        self.populate_profile_list()

    def scan_available_profiles(self, browser_obj):
        """Names of the browser's own profiles (kept for compatibility)."""
        from webstudio.browser import profiles as browser_profiles
        records = browser_profiles.discover_browser_profiles(
            browser_obj["name"], browser_obj["type"], browser_obj["app_id"])
        names = ["Default"]
        for rec in records:
            if rec["name"] not in names:
                names.append(rec["name"])
        return names

    # -- importing profiles ---------------------------------------------------- #
    def import_profile_from_file(self):
        """Pick a .wsp file and add it to the profile library."""
        _open_wsp_file(self, self._do_import_profile_file)

    def _do_import_profile_file(self, path):
        from webstudio.browser import profiles as browser_profiles

        def work():
            return browser_profiles.import_from_file(path)

        def done(record):
            token = self.current_browser_token()
            self.populate_profile_list()
            if record["token"] == token:
                self.select_profile_by_name(record["name"])
                _toast(self, "Imported profile '%s'" % record["name"])
            else:
                _toast(self, "Imported '%s' for %s"
                       % (record["name"], browser_profiles.token_to_label(record["token"])))

        _run_bg(work, done, lambda exc: self._show_profile_error("Import Failed", str(exc)))

    def open_import_from_browser(self):
        """Open the dialog that zips a browser's own profile into a .wsp."""
        dlg = ImportFromBrowserDialog(self, on_imported=self._on_browser_profile_imported)
        self._import_browser_dialog = dlg
        dlg.present()
        return dlg

    def _on_browser_profile_imported(self, record):
        from webstudio.browser import profiles as browser_profiles
        token = self.current_browser_token()
        self.populate_profile_list()
        if record["token"] == token:
            self.select_profile_by_name(record["name"])
        _toast(self, "Imported profile '%s' (%s)"
               % (record["name"], browser_profiles.token_to_label(record["token"])))

    def open_profile_manager(self):
        """Open the profile manager (rename, duplicate, export, delete...)."""
        dlg = ProfileManagerDialog(self, on_changed=self.populate_profile_list)
        self._profile_manager = dlg
        dlg.present()
        return dlg

    def _show_profile_error(self, heading, body):
        dialog = Adw.MessageDialog(
            transient_for=self, heading=heading, body=body)
        dialog.add_response("ok", "OK")
        dialog.set_default_response("ok")
        dialog.set_close_response("ok")
        dialog.present()
        self._profile_error_dialog = dialog
        return dialog

    def on_profile_selection_changed(self, dropdown, pspec):
        """Snap back from sentinel entries and open the matching flow."""
        if getattr(self, "_ignore_profile_select", False):
            return
        names = getattr(self, "_profile_names", None)
        if not names:
            return
        idx = dropdown.get_selected()
        if not (0 <= idx < len(names)) or names[idx] not in self.SENTINEL_ITEMS:
            return
        item = names[idx]
        token = self.current_browser_token()
        from webstudio.browser import profiles as browser_profiles
        configured = (self.config_dict.get("builtin_profile")
                      if token == browser_profiles.BUILTIN_TOKEN
                      else self.config_dict.get("profile"))
        self.select_profile_by_name(configured)
        if item == self.NEW_PROFILE_ITEM:
            self.prompt_new_builtin_profile()
        elif item == self.IMPORT_BROWSER_ITEM:
            self.open_import_from_browser()
        elif item == self.IMPORT_FILE_ITEM:
            self.import_profile_from_file()
        elif item == self.MANAGE_ITEM:
            self.open_profile_manager()

    def prompt_new_builtin_profile(self):
        """Ask for a name and create a persistent built-in profile."""
        from webstudio.browser import profiles as browser_profiles
        dialog = Adw.MessageDialog(
            transient_for=self,
            heading="New Browser Profile",
            body="Cookies, logins and site data of a profile are kept on disk "
                 "and picked up again the next time WebStudio starts.",
        )
        entry = Gtk.Entry()
        entry.set_placeholder_text("Profile name, e.g. Seller Account")
        entry.set_margin_top(8)
        dialog.set_extra_child(entry)
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("create", "Create")
        dialog.set_response_appearance("create", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("create")
        dialog.set_close_response("cancel")

        def on_response(dlg, response_id):
            created = None
            if response_id == "create":
                created = browser_profiles.create_profile(entry.get_text())
            self.populate_profile_list()
            target = created or (self.config_dict.get("builtin_profile")
                                 if self.current_browser_token()
                                 == browser_profiles.BUILTIN_TOKEN else None) \
                or browser_profiles.DEFAULT_PROFILE
            self.select_profile_by_name(target)

        dialog.connect("response", on_response)
        dialog.present()
        self._new_profile_dialog = dialog
        return dialog

    def _collect_config(self):
        """Write the widget choices back into ``config_dict`` and return it."""
        b_idx = self.browser_dropdown.get_selected()
        s_idx = self.selector_dropdown.get_selected()
        p_idx = self.profile_dropdown.get_selected()

        # Write the choices back into the dict the dialog was handed.  This
        # keeps the long-standing contract that ``config_dict`` reflects the
        # saved values (the window passes the live project/app config in).
        cfg = self.config_dict

        if 0 <= b_idx < len(self.available_browsers):
            selected_browser_obj = self.available_browsers[b_idx]
            cfg["browser"] = selected_browser_obj["name"]
            cfg["browser_type"] = selected_browser_obj["type"]
            cfg["browser_app_id"] = selected_browser_obj["app_id"]
            cfg["browser_exec"] = selected_browser_obj["exec"]

        cfg["default_selector"] = self.selectors_list[s_idx]
        cfg["verbose_logging"] = self.verbose_switch.get_active()

        # Both browser families select imported .wsp profiles; the key differs
        # so switching browsers never leaves a stale profile behind.  A
        # sentinel entry (empty library) saves nothing rather than a flow name.
        b_is_builtin = (0 <= b_idx < len(self.available_browsers)
                        and self.available_browsers[b_idx]["type"] == BUILTIN_BROWSER_TYPE)
        names = getattr(self, "_profile_names", [])
        if 0 <= p_idx < len(names) and names[p_idx] not in self.SENTINEL_ITEMS:
            key = "builtin_profile" if b_is_builtin else "profile"
            cfg[key] = names[p_idx]
        # Return a snapshot, never the live dict: the save handler owns the live
        # one and must not have it mutated out from under it mid-write.
        import copy as _copy
        return _copy.deepcopy(cfg)

    def on_save_clicked(self, button=None):
        """Legacy hook: settings now apply on edit, so this just re-applies."""
        self._apply_config()

    def on_reset_clicked(self, button):
        confirm_dialog = Adw.MessageDialog(
            transient_for=self,
            heading="Reset Application?",
            body="This will replace all actions, variables, and configuration options with defaults. "
                 "A timestamped backup of the current project is kept first, and the reset can still be undone."
        )
        confirm_dialog.add_response("cancel", "Cancel")
        confirm_dialog.add_response("reset", "Reset Everything")
        confirm_dialog.set_response_appearance("reset", Adw.ResponseAppearance.DESTRUCTIVE)

        def on_response(dialog, response_id):
            if response_id == "reset":
                self.on_reset()
                self.close()

        confirm_dialog.connect("response", on_response)
        confirm_dialog.present()


class ImportFromBrowserDialog(Adw.Window):
    """Zip a profile out of an installed browser into the .wsp library.

    The browser's own directory is only read; the imported archive becomes
    the copy automations run on, so the original profile stays intact.
    """

    def __init__(self, parent, on_imported):
        super().__init__(transient_for=parent, modal=True)
        self.parent_dialog = parent
        self.main_window = getattr(parent, "main_window", None) \
            or getattr(parent, "parent_window", None) or parent
        self.on_imported = on_imported
        self._busy = False

        self.set_default_size(460, 540)
        self.set_title("Import from Browser")

        toolbar_view = Adw.ToolbarView()
        self.set_content(toolbar_view)
        header_bar = Adw.HeaderBar()
        close_btn = Gtk.Button(icon_name="window-close-symbolic")
        close_btn.connect("clicked", lambda b: self.close())
        header_bar.pack_start(close_btn)
        toolbar_view.add_top_bar(header_bar)

        content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        content_box.set_margin_top(12)
        content_box.set_margin_bottom(12)
        content_box.set_margin_start(12)
        content_box.set_margin_end(12)

        lbl_browser = Gtk.Label(label="Browser:")
        lbl_browser.set_halign(Gtk.Align.START)
        content_box.append(lbl_browser)

        self.browsers = []
        try:
            from webstudio.browser import profiles as browser_profiles
            self.browsers = browser_profiles.installed_browsers()
        except Exception as exc:
            print(f"Could not scan installed browsers: {exc}")

        self.browser_dropdown = None
        if self.browsers:
            labels = [b["label"] for b in self.browsers]
            self.browser_dropdown = Gtk.DropDown.new(Gtk.StringList.new(labels), None)
            self.browser_dropdown.connect("notify::selected", self.on_browser_changed)
            content_box.append(self.browser_dropdown)
        else:
            none_row = _plain_row(
                title="No external browsers found",
                subtitle="Install Chrome, Chromium or Firefox and import its "
                         "profile here, or use \"Import from File…\" instead.")
            none_row.set_sensitive(False)
            content_box.append(none_row)

        lbl_profile = Gtk.Label(label="Profile:")
        lbl_profile.set_halign(Gtk.Align.START)
        content_box.append(lbl_profile)

        self.profile_list = Gtk.ListBox()
        self.profile_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.profile_list.add_css_class("boxed-list")
        self.profile_list.connect("row-selected", self.on_row_selected)
        content_box.append(_scroll_boxed_list(self.profile_list))

        toolbar_view.set_content(content_box)

        action_bar = Gtk.ActionBar()
        self.btn_import = Gtk.Button(label="Import")
        self.btn_import.add_css_class("suggested-action")
        self.btn_import.set_sensitive(False)
        self.btn_import.connect("clicked", self.on_import_clicked)
        action_bar.pack_start(self.btn_import)
        toolbar_view.add_bottom_bar(action_bar)

        if self.browser_dropdown is not None:
            self.fill_profiles()

    def on_browser_changed(self, dropdown, pspec):
        self.fill_profiles()

    def fill_profiles(self):
        from webstudio.browser import profiles as browser_profiles
        while child := self.profile_list.get_first_child():
            self.profile_list.remove(child)
        self.btn_import.set_sensitive(False)
        idx = self.browser_dropdown.get_selected()
        if not (0 <= idx < len(self.browsers)):
            return
        browser = self.browsers[idx]
        try:
            entries = browser_profiles.discover_browser_profiles(
                browser["name"], browser["type"], browser["app_id"])
        except Exception as exc:
            print(f"Could not scan browser profiles: {exc}")
            entries = []
        if not entries:
            row = _plain_row(
                title="No profiles found",
                subtitle="This browser has no profile directories WebStudio "
                         "can import.")
            row.set_sensitive(False)
            self.profile_list.append(row)
            return
        for entry in entries:
            row = Adw.ActionRow()
            row.set_title(entry["name"])
            row.set_subtitle(entry["path"])
            row._ws_name = entry["name"]
            row._ws_path = entry["path"]
            self.profile_list.append(row)

    def on_row_selected(self, listbox, row):
        if not self._busy:
            self.btn_import.set_sensitive(row is not None)

    def on_import_clicked(self, button):
        row = self.profile_list.get_selected_row()
        idx = self.browser_dropdown.get_selected()
        if row is None or not (0 <= idx < len(self.browsers)):
            return
        browser = self.browsers[idx]
        name = getattr(row, "_ws_name", None)
        path = getattr(row, "_ws_path", None)
        self._set_busy(True)

        def work():
            from webstudio.browser import profiles as browser_profiles
            return browser_profiles.import_from_browser_source(
                browser["name"], browser["type"], browser["app_id"], name, path)

        def done(record):
            self._set_busy(False)
            self.close()
            if self.on_imported:
                self.on_imported(record)

        def failed(exc):
            self._set_busy(False)
            dialog = Adw.MessageDialog(
                transient_for=self, heading="Import Failed", body=str(exc))
            dialog.add_response("ok", "OK")
            dialog.set_default_response("ok")
            dialog.set_close_response("ok")
            dialog.present()

        _run_bg(work, done, failed)

    def _set_busy(self, busy):
        self._busy = busy
        row = self.profile_list.get_selected_row()
        self.btn_import.set_sensitive(not busy and row is not None)
        self.btn_import.set_label("Importing…" if busy else "Import")


class ProfileManagerDialog(Adw.Window):
    """Manage the .wsp profile library: import, rename, duplicate, export, delete.

    Deleting a profile removes only the imported archive and its working
    copy; a browser the profile came from keeps its own directory untouched,
    ready to be imported again.
    """

    def __init__(self, parent, on_changed=None):
        super().__init__(transient_for=parent, modal=True)
        self.parent_dialog = parent
        self.main_window = getattr(parent, "main_window", None) \
            or getattr(parent, "parent_window", None) or parent
        self.on_changed = on_changed
        self._busy = False

        self.set_default_size(560, 640)
        self.set_title("Profile Manager")

        toolbar_view = Adw.ToolbarView()
        self.set_content(toolbar_view)

        header_bar = Adw.HeaderBar()
        header_bar.set_title_widget(Adw.WindowTitle(
            title="Profile Manager",
            subtitle="Imported profile copies"))
        toolbar_view.add_top_bar(header_bar)

        # Hidden, never shown: the row menus reuse the same handlers, and the
        # sensitivity of these proxies mirrors the menu items (see
        # _update_sensitivity).  Kept as real buttons so existing callers and
        # tests can drive them.
        self.btn_rename = Gtk.Button(label="Rename")
        self.btn_rename.connect("clicked", self.on_rename_clicked)
        self.btn_duplicate = Gtk.Button(label="Duplicate")
        self.btn_duplicate.connect("clicked", self.on_duplicate_clicked)
        self.btn_export = Gtk.Button(label="Export…")
        self.btn_export.connect("clicked", self.on_export_clicked)
        self.btn_delete = Gtk.Button(label="Delete")
        self.btn_delete.connect("clicked", self.on_delete_clicked)

        content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        content_box.set_margin_top(18)
        content_box.set_margin_bottom(18)
        # Line the heading/hint up with the list's text, not its shadow inset.
        content_box.set_margin_start(18)
        content_box.set_margin_end(18)

        self.section_label = Gtk.Label(label="Profiles")
        self.section_label.set_halign(Gtk.Align.START)
        self.section_label.add_css_class("heading")
        content_box.append(self.section_label)

        self.hint_label = Gtk.Label()
        self.hint_label.set_halign(Gtk.Align.START)
        self.hint_label.set_wrap(True)
        self.hint_label.set_xalign(0)
        self.hint_label.add_css_class("dim-label")
        self.hint_label.add_css_class("caption")
        self.hint_label.set_label(
            "Each entry is an imported copy with its own cookies and logins. "
            "Removing one leaves the browser it came from untouched.")
        content_box.append(self.hint_label)

        self.profile_list = Gtk.ListBox()
        self.profile_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.profile_list.add_css_class("boxed-list")
        self.profile_list.connect("row-selected", self.on_row_selected)
        content_box.append(_scroll_boxed_list(self.profile_list))

        self.empty_state = Adw.StatusPage()
        self.empty_state.set_icon_name("avatar-default-symbolic")
        self.empty_state.set_title("No Profiles Yet")
        self.empty_state.set_description(
            "Import a profile from a browser, or open a .wsp archive "
            "someone shared with you.")
        self.empty_state.set_vexpand(True)
        self.empty_state.set_visible(False)
        content_box.append(self.empty_state)

        toolbar_view.set_content(content_box)

        # The two import actions sit in a quiet bar at the bottom, big and
        # centred so they read as the one obvious thing to do next.
        import_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        import_bar.set_halign(Gtk.Align.CENTER)

        self.btn_import_browser = Gtk.Button(label="Import from Browser")
        self.btn_import_browser.add_css_class("suggested-action")
        self.btn_import_browser.add_css_class("pill")
        self.btn_import_browser.add_css_class("large-pill-btn")
        self.btn_import_browser.set_tooltip_text("Copy a profile away from a browser")
        self.btn_import_browser.connect("clicked", self.on_import_browser_clicked)
        import_bar.append(self.btn_import_browser)

        self.btn_import_file = Gtk.Button(label="Import from File…")
        self.btn_import_file.add_css_class("pill")
        self.btn_import_file.add_css_class("large-pill-btn")
        self.btn_import_file.set_tooltip_text("Open a .wsp profile archive")
        self.btn_import_file.connect("clicked", self.on_import_file_clicked)
        import_bar.append(self.btn_import_file)

        # `set_center_widget` ignores the widget's own margins, so the padding
        # goes on a wrapper the bar actually lays out.
        import_wrap = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        import_wrap.set_halign(Gtk.Align.CENTER)
        import_wrap.set_margin_top(10)
        import_wrap.set_margin_bottom(10)
        import_wrap.set_margin_start(12)
        import_wrap.set_margin_end(12)
        import_wrap.append(import_bar)

        bottom_bar = Gtk.ActionBar()
        bottom_bar.set_center_widget(import_wrap)
        toolbar_view.add_bottom_bar(bottom_bar)

        self.refresh()

    def _build_profile_row(self, rec):
        """One profile as a row: identity on the left, a menu on the right."""
        from webstudio.browser import profiles as browser_profiles
        row = Adw.ActionRow()
        row.set_title(rec["name"])
        row.set_subtitle("%s · %s · modified %s" % (
            browser_profiles.token_to_label(rec["token"]),
            _fmt_size(rec.get("size")), _fmt_mtime(rec.get("mtime"))))
        row._ws_name = rec["name"]
        row._ws_token = rec["token"]
        row.set_activatable(True)

        avatar = Adw.Avatar()
        avatar.set_size(32)
        avatar.set_show_initials(True)
        avatar.set_text(rec["name"])
        avatar.set_valign(Gtk.Align.CENTER)
        row.add_prefix(avatar)

        row._ws_items = {}

        def make_item(label, handler, destructive=False):
            item = Gtk.Button(label=label)
            item.add_css_class("flat")
            item.set_halign(Gtk.Align.FILL)
            if destructive:
                item.add_css_class("error")
            item.connect(
                "clicked",
                lambda b, r=row: [self._close_row_menu(r), handler(b)])
            row._ws_items[label] = item
            return item

        popover = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.set_margin_top(6)
        box.set_margin_bottom(6)
        box.set_margin_start(6)
        box.set_margin_end(6)

        header = Gtk.Label(label=rec["name"])
        header.set_halign(Gtk.Align.START)
        header.set_ellipsize(3)  # Pango.EllipsizeMode.END
        header.add_css_class("dim-label")
        header.add_css_class("caption")
        header.set_margin_start(6)
        header.set_margin_bottom(4)
        box.append(header)

        box.append(make_item("Rename…", self.on_rename_clicked))
        box.append(make_item("Duplicate…", self.on_duplicate_clicked))
        box.append(make_item("Export to File…", self.on_export_clicked))
        box.append(make_item("Delete", self.on_delete_clicked, destructive=True))
        popover.set_child(box)

        menu_btn = Gtk.MenuButton()
        menu_btn.set_icon_name("open-menu-symbolic")
        menu_btn.add_css_class("flat")
        menu_btn.set_valign(Gtk.Align.CENTER)
        menu_btn.set_tooltip_text("Profile Actions")
        menu_btn.set_popover(popover)
        row.add_suffix(menu_btn)
        row._ws_menu_btn = menu_btn
        return row

    def _close_row_menu(self, row):
        btn = getattr(row, "_ws_menu_btn", None)
        if btn is not None:
            pop = btn.get_popover()
            if pop is not None:
                pop.popdown()

    # -- listing -------------------------------------------------------------- #
    def refresh(self, select_name=None):
        """Rebuild the list; keeps the selected profile when possible."""
        from webstudio.browser import profiles as browser_profiles
        if select_name is None:
            row = self.profile_list.get_selected_row()
            select_name = getattr(row, "_ws_name", None) if row else None
        while child := self.profile_list.get_first_child():
            self.profile_list.remove(child)
        records = browser_profiles.list_library_profiles()
        select_row = None
        for rec in records:
            row = self._build_profile_row(rec)
            self.profile_list.append(row)
            if rec["name"] == select_name:
                select_row = row
        if select_row is None and records:
            select_row = self.profile_list.get_row_at_index(0)
        if select_row is not None:
            self.profile_list.select_row(select_row)
        self._update_sensitivity()

    def selected_record(self):
        row = self.profile_list.get_selected_row()
        if row is None:
            return None
        name = getattr(row, "_ws_name", None)
        token = getattr(row, "_ws_token", None)
        if not name:
            return None
        return {"name": name, "token": token}

    def on_row_selected(self, listbox, row):
        self._update_sensitivity()

    def _update_sensitivity(self):
        has_row = self.selected_record() is not None
        editable = has_row and not self._busy
        for widget in (self.btn_rename, self.btn_duplicate,
                       self.btn_export, self.btn_delete):
            widget.set_sensitive(editable)
        for widget in (self.btn_import_browser, self.btn_import_file):
            widget.set_sensitive(not self._busy)
        child = self.profile_list.get_first_child()
        while child is not None:
            items = getattr(child, "_ws_items", None) or {}
            for label, item in items.items():
                item.set_sensitive(editable)
            delete = items.get("Delete")
            if delete is not None:
                delete.set_sensitive(editable)
            child = child.get_next_sibling()
        self._sync_empty_state(has_row)

    def _sync_empty_state(self, has_row):
        """Swap between the list and the friendly empty-state page."""
        empty = not has_row
        self.empty_state.set_visible(empty)
        self.section_label.set_visible(not empty)
        self.hint_label.set_visible(not empty)
        self.profile_list.set_visible(not empty)

    def _set_busy(self, busy):
        self._busy = busy
        self._update_sensitivity()

    # -- shared result handling ---------------------------------------------- #
    def _finish(self, name=None, message=None):
        self.refresh(select_name=name)
        if self.on_changed:
            try:
                self.on_changed()
            except Exception as exc:
                print(f"Profile manager notification failed: {exc}")
        if message:
            _toast(self, message)

    def _error(self, heading, body):
        dialog = Adw.MessageDialog(transient_for=self, heading=heading, body=body)
        dialog.add_response("ok", "OK")
        dialog.set_default_response("ok")
        dialog.set_close_response("ok")
        dialog.present()
        self._error_dialog = dialog
        return dialog

    def _prompt_name(self, heading, body, initial, on_accept):
        dialog = Adw.MessageDialog(transient_for=self, heading=heading, body=body)
        entry = Gtk.Entry()
        entry.set_text(initial or "")
        entry.set_margin_top(8)
        dialog.set_extra_child(entry)
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("ok", "OK")
        dialog.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("ok")
        dialog.set_close_response("cancel")

        def on_response(dlg, response_id):
            if response_id == "ok":
                on_accept(entry.get_text())

        dialog.connect("response", on_response)
        dialog.present()
        self._name_dialog = dialog
        return dialog

    def _window_hook(self, token, old_name, new_name=None):
        hook = getattr(self.main_window, "on_profile_library_change", None)
        if hook is None:
            return
        try:
            hook(token, old_name, new_name)
        except Exception as exc:
            print(f"Could not update the active profile selection: {exc}")

    # -- import --------------------------------------------------------------- #
    def on_import_browser_clicked(self, button):
        dlg = ImportFromBrowserDialog(self, on_imported=self._after_import)
        self._import_dialog = dlg
        dlg.present()

    def _after_import(self, record):
        self._finish(record.get("name"),
                     "Imported profile '%s'" % record.get("name"))

    def on_import_file_clicked(self, button):
        _open_wsp_file(self, self._do_import_file)

    def _do_import_file(self, path):
        from webstudio.browser import profiles as browser_profiles
        self._set_busy(True)

        def work():
            return browser_profiles.import_from_file(path)

        def done(record):
            self._set_busy(False)
            self._finish(record["name"],
                         "Imported profile '%s' (%s)" % (
                             record["name"],
                             browser_profiles.token_to_label(record["token"])))

        def failed(exc):
            self._set_busy(False)
            self._error("Import Failed", str(exc))

        _run_bg(work, done, failed)

    # -- row actions ----------------------------------------------------------- #
    def on_rename_clicked(self, button):
        rec = self.selected_record()
        if not rec:
            return

        def accept(new_name):
            from webstudio.browser import profiles as browser_profiles
            try:
                renamed = browser_profiles.rename_profile(
                    rec["token"], rec["name"], new_name)
            except ValueError as exc:
                self._error("Rename Failed", str(exc))
                return
            self._window_hook(rec["token"], rec["name"], renamed)
            self._finish(renamed, "Renamed to '%s'" % renamed)

        self._prompt_name("Rename Profile",
                          "The profile keeps its data, cookies and logins.",
                          rec["name"], accept)

    def on_duplicate_clicked(self, button):
        rec = self.selected_record()
        if not rec:
            return

        def accept(new_name):
            from webstudio.browser import profiles as browser_profiles
            self._set_busy(True)

            def work():
                return browser_profiles.duplicate_profile(
                    rec["token"], rec["name"], new_name)

            def done(created):
                self._set_busy(False)
                self._finish(created, "Duplicated as '%s'" % created)

            def failed(exc):
                self._set_busy(False)
                self._error("Duplicate Failed", str(exc))

            _run_bg(work, done, failed)

        self._prompt_name("Duplicate Profile",
                          "The copy starts as a snapshot of the current profile.",
                          f"{rec['name']} copy", accept)

    def on_export_clicked(self, button):
        rec = self.selected_record()
        if not rec:
            return
        from webstudio.browser import profiles as browser_profiles
        initial = browser_profiles.wsp_filename(rec["name"], rec["token"])
        _save_wsp_file(self, initial, lambda path: self._do_export(rec, path))

    def _do_export(self, rec, path):
        from webstudio.browser import profiles as browser_profiles
        self._set_busy(True)

        def work():
            return browser_profiles.export_to_file(
                rec["name"], rec["token"], path)

        def done(dest):
            self._set_busy(False)
            _toast(self, "Exported profile to %s" % dest)

        def failed(exc):
            self._set_busy(False)
            self._error("Export Failed", str(exc))

        _run_bg(work, done, failed)

    def on_delete_clicked(self, button):
        rec = self.selected_record()
        if not rec:
            return
        dialog = Adw.MessageDialog(
            transient_for=self,
            heading=f"Delete Profile '{rec['name']}'?",
            body="Only the imported copy is removed. A browser this profile "
                 "was imported from keeps its own data and the profile can "
                 "be imported again at any time.",
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("delete", "Delete")
        dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")

        def on_response(dlg, response_id):
            if response_id != "delete":
                return
            from webstudio.browser import profiles as browser_profiles
            self._set_busy(True)

            def work():
                return browser_profiles.delete_profile(rec["token"], rec["name"])

            def done(_result):
                self._set_busy(False)
                self._window_hook(rec["token"], rec["name"], None)
                self._finish(None, "Deleted profile '%s'" % rec["name"])

            def failed(exc):
                self._set_busy(False)
                self._error("Delete Failed", str(exc))

            _run_bg(work, done, failed)

        dialog.connect("response", on_response)
        dialog.present()
        self._delete_dialog = dialog
        return dialog
