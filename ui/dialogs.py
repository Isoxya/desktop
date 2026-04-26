# -*- coding: utf-8 -*-
import os
import glob
import json
import copy
import threading
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw, Gdk, Gio, GLib

from webstudio.state import (
    save_app_state as write_state_file,
    backup_state_file,
    is_safe_project_name,
    strip_project_extension,
)
from webstudio.config import DEFAULT_SELECTORS
from webstudio import commands
from webstudio import variables as variable_module
from webstudio.utils.helpers import atomic_copy_file
from webstudio.browser.builtin import (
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
    return is_safe_project_name(name)


def _strip_project_extension(name):
    return strip_project_extension(name)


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
            Gtk.StringList.new(list(variable_module.TYPE_MENU_LABELS)),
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
    SHORTCUTS = [
        ("Ctrl + Z", "Undo last workflow or variable modification"),
        ("Ctrl + Y", "Redo last undone action"),
        ("Ctrl + C", "Copy currently focused action"),
        ("Ctrl + V", "Paste copied action into active workflow"),
        ("Ctrl + S", "Save workflow state to disk"),
        ("Ctrl + K", "Open the command palette"),
    ]

    def __init__(self, parent):
        super().__init__(transient_for=parent, modal=True)
        self.set_default_size(420, 500)
        self.set_title("Keyboard Shortcuts")

        toolbar_view = Adw.ToolbarView()
        self.set_content(toolbar_view)

        header_bar = Adw.HeaderBar()
        toolbar_view.add_top_bar(header_bar)

        toolbar_view.set_content(self.build_page())

    def build_page(self):
        """The shortcuts list, reusable by the Settings window."""
        page = Adw.PreferencesPage()

        group = Adw.PreferencesGroup()
        group.set_title("Keyboard Shortcuts")
        page.add(group)

        list_box = Gtk.ListBox()
        list_box.add_css_class("boxed-list")
        list_box.set_valign(Gtk.Align.START)

        for keys, desc in self.SHORTCUTS:
            list_box.append(_plain_row(title=keys, subtitle=desc))

        group.add(_scroll_boxed_list(list_box))
        return page


class WebDriverConfigDialog(Adw.Window):
    # Sentinel entries in the profile dropdown: they open a flow instead of
    # selecting a profile.  The selector itself only lists imported .wsp
    # profiles from the profile library.
    NEW_PROFILE_ITEM = "New Profile…"
    IMPORT_BROWSER_ITEM = "Import from Browser…"
    IMPORT_FILE_ITEM = "Import from File…"
    SENTINEL_ITEMS = (NEW_PROFILE_ITEM, IMPORT_BROWSER_ITEM,
                      IMPORT_FILE_ITEM)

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
        # Building the page selects widgets, which emits "changed" signals.
        # Keep those from looking like user edits; construction turns this
        # off once every control and its model exists.
        self._loading = True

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

        # The built-in browser ships with WebStudio and needs no driver, so it
        # is always the first choice in the dropdown.
        self.available_browsers = self.scan_installed_browsers()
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

        selector_row = Adw.ComboRow()
        selector_row.set_title("Default Selector")
        selector_row.set_subtitle("How elements are located by default")
        self.selectors_list = list(DEFAULT_SELECTORS)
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
        self._loading = False

    def build_page(self):
        """The settings page, reusable by the Settings window."""
        return self.page

    def _on_setting_changed(self, *_args):
        if getattr(self, "_loading", False):
            return
        self._apply_config()

    def _on_profile_row_changed(self, dropdown, pspec):
        """Handle a profile choice, then persist it live."""
        if getattr(self, "_loading", False):
            return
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

        Project Settings is command-backed.  Preferences is application-wide
        and keeps its direct save path.
        """
        if self.mode == self.MODE_PROJECT:
            return self._apply_project_config()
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

    def _selected_browser(self):
        idx = self.browser_dropdown.get_selected()
        if 0 <= idx < len(self.available_browsers):
            return self.available_browsers[idx]
        return None

    def _selected_profile_name(self):
        names = getattr(self, "_profile_names", [])
        idx = self.profile_dropdown.get_selected()
        if 0 <= idx < len(names) and names[idx] not in self.SENTINEL_ITEMS:
            return names[idx]
        return None

    @staticmethod
    def _same_browser(choice, config):
        """Whether a browser dropdown entry is the one in the live config."""
        if not isinstance(choice, dict) or not isinstance(config, dict):
            return False
        if (str(choice.get("name") or "") != str(config.get("browser") or "")
                or str(choice.get("type") or "")
                != str(config.get("browser_type") or "")):
            return False
        configured_app_id = str(config.get("browser_app_id") or "")
        return (not configured_app_id
                or str(choice.get("app_id") or "") == configured_app_id)

    @staticmethod
    def _live_profile_name(config):
        from webstudio.browser import profiles as browser_profiles
        config = config if isinstance(config, dict) else {}
        token = browser_profiles.browser_token(
            config.get("browser"), config.get("browser_type"))
        key = ("builtin_profile"
               if token == browser_profiles.BUILTIN_TOKEN else "profile")
        return str(config.get(key) or browser_profiles.DEFAULT_PROFILE)

    def _run_project_settings(self, settings):
        """Apply project settings through ``settings\\set`` and re-sync."""
        runner = getattr(self.parent_window, "run_edit_command", None)
        if not callable(runner):
            return False
        line = commands.settings_command(settings)
        ok = runner(line, context={"from_settings_dialog": True})
        self._sync_from_window()
        return bool(ok)

    def _apply_project_config(self):
        """Turn the changed project widgets into one ``settings\\set`` line."""
        if getattr(self, "_loading", False):
            return True
        live = self._live_config()
        live = live if isinstance(live, dict) else {}
        settings = []

        browser = self._selected_browser()
        browser_changed = (browser is not None
                           and not self._same_browser(browser, live))
        if browser_changed:
            label = str(browser.get("label") or browser.get("name") or "")
            if label:
                settings.append(("browser", label))
        else:
            profile = self._selected_profile_name()
            if (profile is not None
                    and profile != self._live_profile_name(live)):
                settings.append(("profile", profile))

        selector_index = self.selector_dropdown.get_selected()
        selector = (self.selectors_list[selector_index]
                    if 0 <= selector_index < len(self.selectors_list)
                    else self.selectors_list[0])
        live_selector = (commands.canonical_selector(
            live.get("default_selector")) or self.selectors_list[0])
        if selector != live_selector:
            settings.append(("default_selector", selector))

        verbose = bool(self.verbose_switch.get_active())
        if verbose != bool(live.get("verbose_logging", False)):
            settings.append(("verbose_logging",
                             "true" if verbose else "false"))

        if not settings:
            return True
        return self._run_project_settings(settings)

    def _sync_from_window(self):
        """Show the live project values after a command (or a refusal)."""
        parent = self.parent_window
        live = self._live_config()
        if isinstance(live, dict) and self.config_dict is not live:
            self.config_dict.clear()
            self.config_dict.update(copy.deepcopy(live))

        if self.mode == self.MODE_PROJECT:
            name_getter = getattr(parent, "project_name", None)
            if callable(name_getter):
                self.project_name = str(name_getter() or "")
                self._set_name_text(self.project_name)
                self.set_title(f"Project Settings — {self.project_name}")
            locked_getter = getattr(parent, "edits_locked", None)
            locked = (bool(locked_getter()) if callable(locked_getter)
                      else bool(getattr(parent, "project_locked", False)))
            self._project_locked = locked
            self.sync_lock_switch(locked)

        self._loading = True
        try:
            if isinstance(live, dict):
                index = 0
                for position, browser in enumerate(self.available_browsers):
                    if self._same_browser(browser, live):
                        index = position
                        break
                else:
                    for position, browser in enumerate(self.available_browsers):
                        if (str(browser.get("name") or "")
                                == str(live.get("browser") or "")
                                and str(browser.get("type") or "")
                                == str(live.get("browser_type") or "")):
                            index = position
                            break
                if self.browser_dropdown.get_selected() != index:
                    self.browser_dropdown.set_selected(index)
            self.populate_profile_list()
            selector = (commands.canonical_selector(
                (live or {}).get("default_selector"))
                or self.selectors_list[0])
            try:
                self.selector_dropdown.set_selected(
                    self.selectors_list.index(selector))
            except ValueError:
                self.selector_dropdown.set_selected(0)
            self.verbose_switch.set_active(
                bool((live or {}).get("verbose_logging", False)))
        finally:
            self._loading = False
        self._sync_flatpak_helper()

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
        """Reflect the new browser's options, then persist the change."""
        if getattr(self, "_loading", False):
            return
        self._sync_flatpak_helper()
        self.on_browser_selection_changed()
        # Changing the browser is a real setting edit, so it must auto-save
        # like every other control (the selector's own handler already does).
        self._on_setting_changed()

    def _on_name_changed(self, row):
        """Debounce typing in the name row, then rename."""
        if getattr(self, "_ignore_name_change", False) \
                or getattr(self, "_loading", False):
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
        if getattr(self, "_loading", False):
            return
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
        if self.mode == self.MODE_PROJECT:
            self._run_project_settings([("project_name", candidate)])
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
        return browser_profiles.selectable_browsers()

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
            sentinels = [self.NEW_PROFILE_ITEM, self.IMPORT_FILE_ITEM]
        else:
            sentinels = [self.IMPORT_BROWSER_ITEM, self.IMPORT_FILE_ITEM]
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
        self.profile_dropdown.set_visible(True)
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

    def _select_profile_and_apply(self, name):
        """Select a just-created/imported profile and save that choice."""
        self.select_profile_by_name(name)
        if not name or name in self.SENTINEL_ITEMS:
            return
        if self.mode == self.MODE_PROJECT:
            live = self._live_config()
            if name == self._live_profile_name(live):
                return
            self._run_project_settings([("profile", name)])
        else:
            self._apply_config()

    def on_browser_selection_changed(self):
        self.populate_profile_list()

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
                self._select_profile_and_apply(record["name"])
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
            self._select_profile_and_apply(record["name"])
        _toast(self, "Imported profile '%s' (%s)"
               % (record["name"], browser_profiles.token_to_label(record["token"])))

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
            self._select_profile_and_apply(target)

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

        # The two import actions sit in a quiet bar at the bottom, big and
        # centred so they read as the one obvious thing to do next.
        self.btn_import_browser = Gtk.Button(label="Import from Browser")
        self.btn_import_browser.add_css_class("suggested-action")
        self.btn_import_browser.add_css_class("pill")
        self.btn_import_browser.add_css_class("large-pill-btn")
        self.btn_import_browser.set_tooltip_text("Copy a profile away from a browser")
        self.btn_import_browser.connect("clicked", self.on_import_browser_clicked)

        self.btn_import_file = Gtk.Button(label="Import from File…")
        self.btn_import_file.add_css_class("pill")
        self.btn_import_file.add_css_class("large-pill-btn")
        self.btn_import_file.set_tooltip_text("Open a .wsp profile archive")
        self.btn_import_file.connect("clicked", self.on_import_file_clicked)

        toolbar_view.set_content(self.build_page())
        toolbar_view.add_bottom_bar(self.build_bottom_bar())

        self.refresh()

    def build_page(self):
        """The profile list, reusable by the Settings window.

        Built once and cached, so a second call returns the same widget tree
        instead of re-parenting the labels and list into a fresh box.
        """
        existing = getattr(self, "_page", None)
        if existing is not None:
            return existing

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

        self._page = content_box
        return content_box

    def build_bottom_bar(self):
        """The import action bar, reusable by the Settings window.

        Built once and cached: the buttons can only live in one place, so a
        second call hands back the same bar instead of re-parenting them.
        """
        existing = getattr(self, "_bottom_bar", None)
        if existing is not None:
            return existing

        import_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        import_bar.set_halign(Gtk.Align.CENTER)
        import_bar.append(self.btn_import_browser)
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
        self._bottom_bar = bottom_bar
        return bottom_bar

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


class AISettingsDialog(Adw.Window):
    """Provider, model and request options for the AI actions.

    The settings are application-wide: every project uses the provider that
    is configured here.  Changes are applied the moment they are made, the
    same way the other settings pages behave.
    """

    # Shown in the model dropdown when the provider has not been asked yet.
    NO_MODELS_LABEL = "No models yet — press Fetch Models"

    def __init__(self, parent, config_dict, on_saved, host=None):
        super().__init__(transient_for=parent, modal=True)
        self.parent_window = parent
        # The window the page is actually shown in.  The dialog itself is
        # never presented, so anything that has to appear on top (an error
        # message) belongs to the host, not to this window.
        self.host = host
        self.config_dict = config_dict
        self.on_saved = on_saved
        self._loading = False
        self._model_names = []

        self.set_default_size(560, 680)
        self.set_title("AI Settings")

        toolbar_view = Adw.ToolbarView()
        self.set_content(toolbar_view)

        header_bar = Adw.HeaderBar()
        toolbar_view.add_top_bar(header_bar)

        page = Adw.PreferencesPage()
        self.page = page
        toolbar_view.set_content(page)

        self._build_provider_group(page)
        self._build_options_group(page)
        self._build_prompt_group(page)

        self._apply_to_widgets()

    # -- layout ---------------------------------------------------------------- #
    def _spin_row(self, title, lower, upper, step, digits=0):
        """A spin row for one numeric request option."""
        adjustment = Gtk.Adjustment(
            value=lower, lower=lower, upper=upper,
            step_increment=step, page_increment=step * 10,
        )
        row = Adw.SpinRow(adjustment=adjustment, digits=digits, numeric=True,
                          valign=Gtk.Align.CENTER)
        row.set_title(title)
        row.set_snap_to_ticks(digits == 0)
        return row

    def _build_provider_group(self, page):
        from webstudio.ai import PROVIDERS, provider_ids

        group = Adw.PreferencesGroup()
        group.set_title("Provider")
        group.set_description(
            "Where the prompts are sent. Ollama runs the models on this machine.")

        self.provider_ids = provider_ids()
        labels = [PROVIDERS[p]["label"] for p in self.provider_ids]
        self.provider_row = Adw.ComboRow()
        self.provider_row.set_title("Provider")
        self.provider_row.set_model(Gtk.StringList.new(labels))
        self.provider_row.connect("notify::selected", self._on_setting_changed)
        group.add(self.provider_row)

        self.url_row = Adw.EntryRow()
        self.url_row.set_title("Server URL")
        self.url_row.set_tooltip_text("The address of the AI server")
        self.url_row.connect("changed", lambda *_: self._on_setting_changed())
        group.add(self.url_row)

        self.model_row = Adw.ComboRow()
        self.model_row.set_title("Model")
        self.model_row.connect("notify::selected", self._on_setting_changed)
        group.add(self.model_row)

        self.fetch_btn = Gtk.Button(label="Fetch Models")
        self.fetch_btn.set_valign(Gtk.Align.CENTER)
        self.fetch_btn.add_css_class("flat")
        self.fetch_btn.set_tooltip_text("Ask the provider which models it has")
        self.fetch_btn.connect("clicked", self.on_fetch_models)
        self.model_row.add_suffix(self.fetch_btn)

        page.add(group)

    def _build_options_group(self, page):
        group = Adw.PreferencesGroup()
        group.set_title("Request Options")
        group.set_description("Sent to the provider with every request.")

        self.temperature_row = self._spin_row("Temperature", 0.0, 2.0, 0.05, digits=2)
        self.top_p_row = self._spin_row("Top P", 0.0, 1.0, 0.05, digits=2)
        self.top_k_row = self._spin_row("Top K", 1, 1000, 1, digits=0)
        self.num_ctx_row = self._spin_row("Context Size", 256, 1048576, 256, digits=0)
        self.num_predict_row = self._spin_row("Max Tokens", -1, 1048576, 128, digits=0)
        self.repeat_penalty_row = self._spin_row("Repeat Penalty", 0.0, 2.0, 0.05, digits=2)
        self.seed_row = self._spin_row("Seed", -1, 2147483647, 1, digits=0)
        self.timeout_row = self._spin_row("Timeout (seconds)", 5, 3600, 5, digits=0)

        for row in (self.temperature_row, self.top_p_row, self.top_k_row,
                    self.num_ctx_row, self.num_predict_row,
                    self.repeat_penalty_row, self.seed_row, self.timeout_row):
            row.connect("notify::value", lambda *_: self._on_setting_changed())
            group.add(row)

        self.format_row = Adw.ComboRow()
        self.format_row.set_title("Response Format")
        self.format_row.set_model(Gtk.StringList.new(["Text", "JSON"]))
        self.format_row.connect("notify::selected", self._on_setting_changed)
        group.add(self.format_row)

        self.keep_alive_row = Adw.EntryRow()
        self.keep_alive_row.set_title("Keep Alive")
        self.keep_alive_row.set_tooltip_text(
            "How long the model stays loaded, e.g. 5m. Empty uses the provider's own default.")
        self.keep_alive_row.connect("changed", lambda *_: self._on_setting_changed())
        group.add(self.keep_alive_row)

        page.add(group)

    def _build_prompt_group(self, page):
        group = Adw.PreferencesGroup()
        group.set_title("Prompt")
        group.set_description("Sent along with every prompt.")

        self.system_prompt_row = Adw.EntryRow()
        self.system_prompt_row.set_title("System Prompt")
        self.system_prompt_row.set_tooltip_text(
            "Instructions that frame every prompt, e.g. 'Answer in one sentence.'")
        self.system_prompt_row.connect("changed", lambda *_: self._on_setting_changed())
        group.add(self.system_prompt_row)

        page.add(group)

    def build_page(self):
        """The settings page, reusable by the Settings window."""
        return self.page

    # -- values ---------------------------------------------------------------- #
    def _apply_to_widgets(self):
        """Show the stored config in the widgets."""
        cfg = self.config_dict or {}
        self._loading = True
        try:
            provider = str(cfg.get("provider") or "")
            if provider in self.provider_ids:
                self.provider_row.set_selected(self.provider_ids.index(provider))
            self.url_row.set_text(str(cfg.get("url") or ""))
            self.format_row.set_selected(
                1 if str(cfg.get("format") or "").lower() == "json" else 0)
            self.keep_alive_row.set_text(str(cfg.get("keep_alive") or ""))
            self.system_prompt_row.set_text(str(cfg.get("system_prompt") or ""))

            for row, key in ((self.temperature_row, "temperature"),
                             (self.top_p_row, "top_p"),
                             (self.top_k_row, "top_k"),
                             (self.num_ctx_row, "num_ctx"),
                             (self.num_predict_row, "num_predict"),
                             (self.repeat_penalty_row, "repeat_penalty"),
                             (self.seed_row, "seed"),
                             (self.timeout_row, "timeout")):
                try:
                    row.set_value(float(cfg.get(key) or 0))
                except (TypeError, ValueError):
                    pass

            self._set_model_choices(cfg.get("available_models") or [],
                                    str(cfg.get("model") or ""))
        finally:
            self._loading = False

    def _set_model_choices(self, names, selected=""):
        """Fill the model dropdown, keeping the current choice selected."""
        models = []
        for name in names or []:
            text = str(name)
            if text and text not in models:
                models.append(text)
        current = str(selected or "")
        if current and current not in models:
            models.insert(0, current)

        was_loading = self._loading
        self._loading = True
        try:
            self._model_names = models
            self.model_row.set_model(
                Gtk.StringList.new(models if models else [self.NO_MODELS_LABEL]))
            try:
                self.model_row.set_selected(models.index(current))
            except ValueError:
                self.model_row.set_selected(0)
        finally:
            self._loading = was_loading
        # Rebuilding the list silences the dropdown's own notification, so the
        # new choice is stored here instead.
        if not was_loading:
            self._apply_config()

    def _selected_model(self):
        idx = self.model_row.get_selected()
        if 0 <= idx < len(self._model_names):
            return self._model_names[idx]
        return ""

    def _collect_config(self):
        """Write the widget choices back into the config dict and return it."""
        cfg = self.config_dict
        if self.provider_ids:
            idx = self.provider_row.get_selected()
            if 0 <= idx < len(self.provider_ids):
                cfg["provider"] = self.provider_ids[idx]
        cfg["url"] = self.url_row.get_text().strip()
        cfg["model"] = self._selected_model()
        cfg["available_models"] = list(self._model_names)
        cfg["system_prompt"] = self.system_prompt_row.get_text()
        cfg["format"] = "json" if self.format_row.get_selected() == 1 else ""
        cfg["keep_alive"] = self.keep_alive_row.get_text().strip()
        cfg["temperature"] = round(self.temperature_row.get_value(), 3)
        cfg["top_p"] = round(self.top_p_row.get_value(), 3)
        cfg["top_k"] = int(self.top_k_row.get_value())
        cfg["num_ctx"] = int(self.num_ctx_row.get_value())
        cfg["num_predict"] = int(self.num_predict_row.get_value())
        cfg["repeat_penalty"] = round(self.repeat_penalty_row.get_value(), 3)
        cfg["seed"] = int(self.seed_row.get_value())
        cfg["timeout"] = int(self.timeout_row.get_value())
        # Return a snapshot, never the live dict: the save handler owns the
        # live one and must not have it mutated out from under it mid-write.
        return copy.deepcopy(cfg)

    # -- saving ---------------------------------------------------------------- #
    def _live_config(self):
        """The window's current AI config for this dialog, if reachable."""
        parent = self.parent_window
        if parent is None:
            return None
        return getattr(parent, "ai_config", None)

    def _apply_config(self):
        """Persist the current widget values; returns True on success."""
        new_config = self._collect_config()
        ok = _call_on_saved(self.on_saved, new_config, None) is not False
        live = self._live_config()
        if live is not None and live is not self.config_dict:
            self.config_dict = live
        return ok

    def _on_setting_changed(self, *_args):
        if getattr(self, "_loading", False):
            return
        self._apply_config()

    # -- models ---------------------------------------------------------------- #
    def on_fetch_models(self, button):
        """Ask the provider which models it has, without freezing the window."""
        from webstudio.ai import list_models

        if not self.url_row.get_text().strip():
            self._show_error("No Server URL",
                             "Enter the address of the AI server first.")
            return

        config = self._collect_config()
        button.set_sensitive(False)
        button.set_label("Fetching…")

        def work():
            try:
                models = list_models(config)
                error = None
            except Exception as exc:
                models, error = [], str(exc)
            GLib.idle_add(self._finish_fetch, models, error, button)

        threading.Thread(target=work, daemon=True).start()

    def _finish_fetch(self, models, error, button):
        button.set_sensitive(True)
        button.set_label("Fetch Models")
        if error:
            self._show_error("Could Not Fetch Models", error)
            return False
        if not models:
            self._show_error(
                "No Models Found",
                f"{self.url_row.get_text().strip()} did not report any models.")
            return False
        current = self._selected_model()
        self._set_model_choices(models, current or models[0])
        return False

    def _show_error(self, heading, body):
        dialog = Adw.MessageDialog(transient_for=self._transient_for(),
                                   heading=heading, body=body)
        dialog.add_response("ok", "OK")
        dialog.set_default_response("ok")
        dialog.set_close_response("ok")
        dialog.present()
        self._error_dialog = dialog
        return dialog

    def _transient_for(self):
        """The window an error dialog should belong to.

        The AI settings page lives inside the Settings window, which is the
        one on screen; this window is never presented itself.
        """
        host = getattr(self, "host", None)
        return host if host is not None else self


class SettingsWindow(Adw.Window):
    """A GNOME Settings-style window: sidebar on the left, page on the right.

    Each sidebar entry mirrors a header-menu item and shows the *same* content
    the corresponding dialog would show, by reusing that dialog's page builder
    rather than duplicating the widgets.  The host dialog instance is kept
    alive on ``self._dialogs`` so its live handlers and state stay connected.
    """

    # (id, sidebar title, subtitle, icon name)
    DESTINATIONS = [
        ("project_manager", "Project Manager", "Create, import and open projects",
         "folder-symbolic"),
        ("project_settings", "Project Settings", "Settings for the open project",
         "document-properties-symbolic"),
        ("profile_manager", "Profile Manager", "Imported browser profiles",
         "avatar-default-symbolic"),
        ("preferences", "Preferences", "Defaults new projects inherit",
         "preferences-system-symbolic"),
        ("ai_settings", "AI Settings", "Provider, model and request options",
         "chat-message-new-symbolic"),
        ("shortcuts", "Keyboard Shortcuts", "Keys for common actions",
         "input-keyboard-symbolic"),
    ]

    def __init__(self, parent, initial="project_manager"):
        super().__init__(transient_for=parent, modal=False)
        self.parent_window = parent
        self.set_default_size(940, 680)
        self.set_title("Settings")
        self._dialogs = {}
        self._pages = {}
        self._rows = {}
        self._stack_pages = {}

        # GNOME Settings has no title bar: just a sidebar on the left and the
        # selected pane on the right, each with its own inline heading.
        split = Adw.NavigationSplitView()
        split.set_min_sidebar_width(230)
        split.set_max_sidebar_width(300)
        # show-content decides both which pane is on screen and which header
        # bar owns the window controls, so it is part of the split view's
        # identity here, not a late adjustment.
        split.set_show_content(False)
        self.split_view = split

        split.set_sidebar(self._build_sidebar())
        split.set_content(self._build_content())
        self.set_content(split)

        self._setup_convergence()
        self.select(initial)

    # -- convergence ----------------------------------------------------------- #
    # Width (px) below which the two panes stop sharing the window.  Sized from
    # the panes themselves: the sidebar wants up to 300 px and a settings page
    # needs roughly 400 px to stay usable, so below this the sidebar overlays.
    CONVERGENCE_BREAKPOINT = 700

    def _setup_convergence(self):
        """Overlay the sidebar on a narrow window instead of squeezing the pane.

        Side by side, a narrow window leaves the settings page an unusable
        sliver beside the list.  Collapsing turns the sidebar into the whole
        window, exactly like GNOME Settings on a phone.
        """
        try:
            condition = Adw.BreakpointCondition.parse(
                f"max-width: {self.CONVERGENCE_BREAKPOINT}px"
            )
            breakpoint = Adw.Breakpoint.new(condition)
            breakpoint.add_setter(self.split_view, "collapsed", True)
            self.add_breakpoint(breakpoint)
            self._convergence_breakpoint = breakpoint
        except Exception as exc:
            # Convergence is a nicety: never let it stop the window from opening.
            print(f"Could not install the settings convergence breakpoint: {exc}")
            return

        self.split_view.connect("notify::collapsed", self._on_collapsed_changed)
        # show-content flips whenever a destination is chosen or backed out of,
        # and both the duplicate-back-button and window-control decisions hang
        # off it, so watch it too.
        self.split_view.connect("notify::show-content", lambda *_: self._sync_back_button())
        self._sync_back_button()

    def _on_collapsed_changed(self, split_view, _pspec):
        """Return to the list when the window widens back out.

        Collapsed, the content replaces the list, so widening should leave the
        list showing again rather than a pane with no visible way back.
        """
        if not split_view.get_collapsed():
            split_view.set_show_content(False)
        self._sync_back_button()

    def _sync_back_button(self):
        """Keep a single back button, and always offer a way to close.

        Collapsed, ``Adw.NavigationSplitView`` already draws its own back
        button over the content pane, so packing a second one there would show
        two identical arrows -- ours is only for the case libadwaita leaves
        bare, and is removed the moment theirs appears.  Widened back out there
        is no back step at all, so neither is shown.
        """
        button = getattr(self, "back_btn", None)
        split = getattr(self, "split_view", None)
        if button is None or split is None:
            return
        collapsed = bool(split.get_collapsed())
        # libadwaita shows its own back button when collapsed *and* the content
        # pane is up, which is exactly when ours would be a duplicate.
        libadwaita_has_one = collapsed and bool(split.get_show_content())
        button.set_visible(collapsed and not libadwaita_has_one)
        self._sync_sidebar_title_buttons()

    def _sync_sidebar_title_buttons(self):
        """Draw the close button on whichever header bar is currently on screen.

        Only one pane is visible at a time when collapsed, so the sidebar
        header owns the window controls exactly when the sidebar is showing.
        Side by side the content pane owns them, as it always did.
        """
        header = getattr(self, "sidebar_header", None)
        split = getattr(self, "split_view", None)
        if header is None or split is None:
            return
        sidebar_is_showing = not (
            split.get_collapsed() and split.get_show_content()
        )
        header.set_show_end_title_buttons(sidebar_is_showing)

    # -- layout ---------------------------------------------------------------- #
    def _build_sidebar(self):
        nav_page = Adw.NavigationPage()
        nav_page.set_title("Settings")

        toolbar = Adw.ToolbarView()
        self.sidebar_header = Adw.HeaderBar()
        # No start buttons (no back target), but the close button must live
        # here as well as on the content pane: while collapsed with no
        # destination chosen this pane is the whole window, so it is the only
        # title bar on screen and hiding the controls would leave no way out.
        self.sidebar_header.set_show_start_title_buttons(False)
        self.sidebar_header.set_show_end_title_buttons(True)
        self.sidebar_header.set_title_widget(
            Adw.WindowTitle(title="Settings", subtitle="")
        )
        self._sync_sidebar_title_buttons()
        toolbar.add_top_bar(self.sidebar_header)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)

        # A search field, like GNOME Settings, to filter the sidebar entries.
        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_placeholder_text("Search")
        self.search_entry.set_margin_top(6)
        self.search_entry.set_margin_bottom(6)
        self.search_entry.set_margin_start(12)
        self.search_entry.set_margin_end(12)
        self.search_entry.connect("search-changed", self._on_search_changed)
        body.append(self.search_entry)

        self.sidebar_list = Gtk.ListBox()
        self.sidebar_list.add_css_class("navigation-sidebar")
        self.sidebar_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.sidebar_list.set_filter_func(self._sidebar_filter)
        self.sidebar_list.connect("row-selected", self._on_row_selected)

        for dest_id, title, subtitle, icon in self.DESTINATIONS:
            row = Adw.ActionRow()
            row.set_title(title)
            # The description lives in a tooltip, keeping the sidebar compact
            # and the header free of a subtitle line.
            row.set_tooltip_text(subtitle)
            row.set_activatable(True)
            icon_widget = Gtk.Image.new_from_icon_name(icon)
            row.add_prefix(icon_widget)
            row._dest_id = dest_id
            self._rows[dest_id] = row
            self.sidebar_list.append(row)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_vexpand(True)
        scrolled.set_child(self.sidebar_list)
        body.append(scrolled)

        toolbar.set_content(body)
        nav_page.set_child(toolbar)
        return nav_page

    def _build_content(self):
        self.content_stack = Gtk.Stack()
        self.content_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)

        toolbar = Adw.ToolbarView()
        self.content_header = Adw.HeaderBar()
        # The window's only title bar, so keep the window controls here.
        self.content_header.set_show_start_title_buttons(False)
        self.content_header.set_show_end_title_buttons(True)

        # While the sidebar overlays, this is the way back to the destination
        # list.  Hidden side by side, where the list is always on screen.
        self.back_btn = Gtk.Button(icon_name="go-previous-symbolic")
        self.back_btn.set_tooltip_text("Back to Settings")
        self.back_btn.add_css_class("flat")
        self.back_btn.connect(
            "clicked", lambda *_: self.split_view.set_show_content(False)
        )
        self.back_btn.set_visible(False)
        self.content_header.pack_start(self.back_btn)

        self.window_title = Adw.WindowTitle(title="Settings", subtitle="")
        self.content_header.set_title_widget(self.window_title)
        toolbar.add_top_bar(self.content_header)
        toolbar.set_content(self.content_stack)

        nav_page = Adw.NavigationPage()
        nav_page.set_title("Settings")
        nav_page.set_child(toolbar)
        return nav_page

    def _on_search_changed(self, entry):
        self.sidebar_list.invalidate_filter()

    def _sidebar_filter(self, row):
        text = getattr(self, "search_entry", None)
        query = (text.get_text() if text is not None else "").strip().lower()
        if not query:
            return True
        # Subtitles now live in tooltips, so search those too.
        haystack = "%s %s" % (row.get_title() or "",
                              row.get_tooltip_text() or "")
        return query in haystack.lower()

    # -- navigation ------------------------------------------------------------ #
    def select(self, dest_id):
        """Show ``dest_id`` in the content pane, building it on first use."""
        if dest_id not in self._rows:
            dest_id = self.DESTINATIONS[0][0]

        page = self._pages.get(dest_id)
        if page is None:
            page = self._build_destination(dest_id)
            self._pages[dest_id] = page
            self.content_stack.add_named(page, dest_id)

        row = self._rows[dest_id]
        self.sidebar_list.select_row(row)
        self.window_title.set_title(row.get_title())
        self.window_title.set_subtitle("")
        self.content_stack.set_visible_child_name(dest_id)
        # Collapsed, the sidebar overlays the pane, so choosing a destination
        # has to move the content into view.
        if self.split_view.get_collapsed():
            self.split_view.set_show_content(True)
        return page

    def _on_row_selected(self, listbox, row):
        if row is None:
            return
        dest_id = getattr(row, "_dest_id", None)
        if dest_id is None:
            return
        page = self._pages.get(dest_id)
        if page is None:
            self.select(dest_id)
            return
        self.window_title.set_title(row.get_title())
        self.window_title.set_subtitle("")
        self.content_stack.set_visible_child_name(dest_id)
        # Collapsed, selecting a row on the overlay list should reveal the pane.
        if self.split_view.get_collapsed():
            self.split_view.set_show_content(True)

    # -- destination builders --------------------------------------------------- #
    def _build_destination(self, dest_id):
        """Wrap the matching dialog's page in a toolbar view."""
        builder = getattr(self, f"_dest_{dest_id}", None)
        if builder is None:
            return self._error_page("This section is unavailable.")
        return builder()

    def _wrap(self, page, bottom_bar=None):
        # The source dialog already put the page inside its own window; detach
        # it so this ToolbarView can adopt it (GTK widgets have one parent).
        parent = page.get_parent()
        if parent is not None:
            if isinstance(parent, Adw.ToolbarView):
                parent.set_content(None)
            elif isinstance(parent, Gtk.ScrolledWindow):
                parent.set_child(None)
            else:
                parent.remove(page)

        box = Adw.ToolbarView()
        box.set_content(page)
        if bottom_bar is not None:
            bar_parent = bottom_bar.get_parent()
            if bar_parent is not None:
                bar_parent.remove(bottom_bar)
            box.add_bottom_bar(bottom_bar)
        return box

    def _error_page(self, message):
        status = Adw.StatusPage()
        status.set_icon_name("dialog-error-symbolic")
        status.set_title("Unavailable")
        status.set_description(message)
        return self._wrap(status)

    def _dest_project_manager(self):
        dlg = ProjectsDialog(self.parent_window)
        self._dialogs["project_manager"] = dlg
        return self._wrap(dlg.build_page(), dlg.build_bottom_bar())

    def _dest_profile_manager(self):
        dlg = ProfileManagerDialog(self.parent_window)
        dlg.set_transient_for(self)
        self._dialogs["profile_manager"] = dlg
        return self._wrap(dlg.build_page(), dlg.build_bottom_bar())

    def _dest_shortcuts(self):
        dlg = KeyboardShortcutsDialog(self.parent_window)
        self._dialogs["shortcuts"] = dlg
        return self._wrap(dlg.build_page())

    def _dest_preferences(self):
        win = self.parent_window
        dlg = WebDriverConfigDialog(
            parent=win,
            config_dict=win.default_webdriver_config,
            on_saved=win.on_app_settings_saved,
            on_reset=win.reset_app_data,
            mode=WebDriverConfigDialog.MODE_APP,
            title="Preferences",
        )
        self._dialogs["preferences"] = dlg
        return self._wrap(dlg.build_page())

    def _dest_ai_settings(self):
        win = self.parent_window
        dlg = AISettingsDialog(
            parent=win,
            config_dict=win.ai_config,
            on_saved=win.on_ai_settings_saved,
            host=self,
        )
        self._dialogs["ai_settings"] = dlg
        return self._wrap(dlg.build_page())

    def _dest_project_settings(self):
        win = self.parent_window
        proj_name = win.project_name()
        dlg = WebDriverConfigDialog(
            parent=win,
            # A copy: the dialog must not change the live project until its
            # command has gone through the command engine.
            config_dict=copy.deepcopy(win.webdriver_config),
            on_saved=win.on_project_settings_saved,
            mode=WebDriverConfigDialog.MODE_PROJECT,
            project_name=proj_name,
            project_locked=win.edits_locked(),
            on_lock_toggle=lambda button: win.on_toggle_project_lock_clicked(
                button, use_command=True),
            title=f"Project Settings — {proj_name}",
        )
        self._dialogs["project_settings"] = dlg
        win._project_settings_dialog = dlg
        return self._wrap(dlg.build_page())

    def refresh_project_settings(self):
        """Rebuild the Project Settings page (e.g. after a rename)."""
        old = self._pages.pop("project_settings", None)
        if old is not None:
            self.content_stack.remove(old)
        self._dialogs.pop("project_settings", None)
        if self.content_stack.get_visible_child_name() == "project_settings":
            self.select("project_settings")
