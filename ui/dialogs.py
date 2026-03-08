# -*- coding: utf-8 -*-
import os
import glob
import shutil
import json
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw, Gdk, Gio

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

        content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        content_box.set_margin_top(20)
        content_box.set_margin_bottom(20)
        content_box.set_margin_start(20)
        content_box.set_margin_end(20)

        actions_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        
        new_proj_btn = Gtk.Button(label="Create New Project")
        new_proj_btn.add_css_class("suggested-action")
        new_proj_btn.add_css_class("pill")
        new_proj_btn.set_hexpand(True)
        new_proj_btn.connect("clicked", self.on_create_new_project)
        actions_box.append(new_proj_btn)

        import_proj_btn = Gtk.Button(label="Import Project")
        import_proj_btn.add_css_class("pill")
        import_proj_btn.set_hexpand(True)
        import_proj_btn.connect("clicked", self.on_import_project_clicked)
        actions_box.append(import_proj_btn)

        content_box.append(actions_box)

        lbl = Gtk.Label(label="Saved Projects on Disk:")
        lbl.set_halign(Gtk.Align.START)
        lbl.add_css_class("heading")
        content_box.append(lbl)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)

        self.list_box = Gtk.ListBox()
        self.list_box.add_css_class("boxed-list")
        scrolled.set_child(self.list_box)
        content_box.append(scrolled)

        toolbar_view.set_content(content_box)
        self.refresh_projects_list()

    def refresh_projects_list(self):
        while child := self.list_box.get_first_child():
            self.list_box.remove(child)

        projects_dir = os.path.expanduser("~/.config/webstudio/projects/")
        os.makedirs(projects_dir, exist_ok=True)
        
        pattern = os.path.join(projects_dir, "*.webstudio")
        files = glob.glob(pattern)

        if not files:
            row = Adw.ActionRow(title="No saved projects found", subtitle=projects_dir)
            self.list_box.append(row)
            return

        for filepath in sorted(files):
            filename = os.path.basename(filepath)
            proj_name = filename[:-10]  # Fixed: len(".webstudio") is 10

            row = Adw.ActionRow(title=proj_name, subtitle=filepath)
            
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

    def on_edit_project(self, filepath):
        try:
            self.parent_window.load_project_from_path(filepath)
            toast = Adw.Toast.new(f"Opened project: {os.path.basename(filepath)[:-10]}")
            self.parent_window.toast_overlay.add_toast(toast)
            self.close()
        except Exception as e:
            print(f"Error opening project: {e}")

    def on_play_project(self, filepath):
        try:
            self.parent_window.load_project_from_path(filepath)
            self.close()
            if hasattr(self.parent_window, "on_play_stop_clicked"):
                self.parent_window.on_play_stop_clicked(None)
            toast = Adw.Toast.new(f"Running project: {os.path.basename(filepath)[:-10]}")
            self.parent_window.toast_overlay.add_toast(toast)
        except Exception as e:
            print(f"Error running project: {e}")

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
                if file:
                    dest_path = file.get_path()
                    if not dest_path.endswith(".webstudio"):
                        dest_path += ".webstudio"
                    shutil.copy(filepath, dest_path)
                    toast = Adw.Toast.new(f"Project '{proj_name}' exported successfully!")
                    self.parent_window.toast_overlay.add_toast(toast)
            except Exception as e:
                print(f"Export failed: {e}")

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
                if file:
                    src_path = file.get_path()
                    projects_dir = os.path.expanduser("~/.config/webstudio/projects/")
                    os.makedirs(projects_dir, exist_ok=True)
                    
                    base_name = os.path.basename(src_path)
                    if not base_name.endswith(".webstudio"):
                        base_name += ".webstudio"
                    
                    dest_path = os.path.join(projects_dir, base_name)
                    if os.path.abspath(src_path) != os.path.abspath(dest_path):
                        shutil.copy(src_path, dest_path)
                    
                    self.refresh_projects_list()
                    toast = Adw.Toast.new(f"Imported project '{base_name[:-10]}'")
                    self.parent_window.toast_overlay.add_toast(toast)
            except Exception as e:
                print(f"Import failed: {e}")

        dialog.open(self, None, on_file_selected)

    def on_delete_project(self, filepath, proj_name):
        dialog = Adw.MessageDialog(
            transient_for=self,
            heading=f"Delete Project '{proj_name}'?",
            body="This will permanently delete the project file from disk. This action cannot be undone."
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("delete", "Delete")
        dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)

        def on_response(dlg, response_id):
            if response_id == "delete":
                try:
                    if os.path.exists(filepath):
                        os.remove(filepath)
                    self.refresh_projects_list()
                    toast = Adw.Toast.new(f"Project '{proj_name}' deleted.")
                    self.parent_window.toast_overlay.add_toast(toast)
                except Exception as e:
                    print(f"Error deleting project: {e}")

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
            new_name = entry.get_text().strip()
            if new_name and new_name != old_name:
                projects_dir = os.path.dirname(old_filepath)
                new_filepath = os.path.join(projects_dir, f"{new_name}.webstudio")
                if os.path.exists(new_filepath):
                    return
                os.rename(old_filepath, new_filepath)
                if self.parent_window.state_file_path == old_filepath:
                    self.parent_window.state_file_path = new_filepath
                self.refresh_projects_list()
                dialog.close()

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
            name = entry.get_text().strip()
            if name:
                projects_dir = os.path.expanduser("~/.config/webstudio/projects/")
                os.makedirs(projects_dir, exist_ok=True)
                new_filepath = os.path.join(projects_dir, f"{name}.webstudio")
                
                self.parent_window.state_file_path = new_filepath
                self.parent_window.push_undo_state()
                self.parent_window.actions = []
                self.parent_window.variables = dict(self.parent_window.default_variables)
                self.parent_window.runtime_variables = dict(self.parent_window.variables)
                self.parent_window.save_app_state()
                self.parent_window.rebuild_var_list()
                self.parent_window.rebuild_list_box()
                self.parent_window.main_stack.set_visible_child_name("empty")

                dialog.close()
                self.refresh_projects_list()

                toast = Adw.Toast.new(f"Created and opened project: {name}")
                self.parent_window.toast_overlay.add_toast(toast)

        create_btn.connect("clicked", on_create)
        entry.connect("activate", on_create)
        dialog.present()


class AddOrEditVariableDialog(Adw.Window):
    def __init__(self, parent, var_type_idx, var_name, var_val, on_saved, is_container_item=False):
        super().__init__(transient_for=parent, modal=True)
        self.parent_window = parent
        self.on_saved = on_saved
        self.old_name = var_name
        self.var_type_idx = var_type_idx
        self.is_container_item = is_container_item

        self.set_default_size(400, 360)
        self.set_title("Edit Variable" if var_name or is_container_item else "Add Variable")

        tb = Adw.ToolbarView()
        self.set_content(tb)
        hb = Adw.HeaderBar()
        tb.add_top_bar(hb)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        box.set_margin_top(20)
        box.set_margin_bottom(20)
        box.set_margin_start(20)
        box.set_margin_end(20)

        lbl_name = Gtk.Label(label="Variable Name / Key:")
        lbl_name.set_halign(Gtk.Align.START)
        box.append(lbl_name)

        self.name_entry = Gtk.Entry()
        self.name_entry.set_text(str(var_name) if var_name is not None else "")
        self.name_entry.set_placeholder_text("my_variable")
        box.append(self.name_entry)

        lbl_val = Gtk.Label(label="Variable Value:")
        lbl_val.set_halign(Gtk.Align.START)
        box.append(lbl_val)

        if var_type_idx == 2:  # Boolean
            self.val_widget = Gtk.Switch()
            self.val_widget.set_halign(Gtk.Align.START)
            self.val_widget.set_active(bool(var_val))
            box.append(self.val_widget)
        elif var_type_idx in [5, 6]:  # File or Folder
            val_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            self.val_entry = Gtk.Entry()
            self.val_entry.set_text(str(var_val) if var_val else "")
            self.val_entry.set_hexpand(True)
            self.val_entry.set_editable(False)
            val_box.append(self.val_entry)

            browse_btn = Gtk.Button(label="Browse...")
            browse_btn.connect("clicked", self.on_browse_clicked)
            val_box.append(browse_btn)
            box.append(val_box)
            self.val_widget = self.val_entry
        else:  # String, Int, List, Dict
            self.val_widget = Gtk.Entry()
            if var_type_idx == 3 and isinstance(var_val, list):
                self.val_widget.set_text(json.dumps(var_val))
            elif var_type_idx == 4 and isinstance(var_val, dict):
                self.val_widget.set_text(json.dumps(var_val))
            else:
                self.val_widget.set_text(str(var_val) if var_val is not None else "")
            box.append(self.val_widget)

        save_btn = Gtk.Button(label="Save Variable")
        save_btn.add_css_class("suggested-action")
        save_btn.add_css_class("pill")
        save_btn.set_margin_top(12)
        save_btn.connect("clicked", self.on_save_clicked)
        box.append(save_btn)

        tb.set_content(box)

    def on_browse_clicked(self, button):
        dialog = Gtk.FileDialog.new()
        if self.var_type_idx == 5:
            dialog.set_title("Select File")
            dialog.open(self, None, lambda s, res: self.on_file_selected(dialog, res))
        else:
            dialog.set_title("Select Folder")
            dialog.select_folder(self, None, lambda s, res: self.on_folder_selected(dialog, res))

    def on_file_selected(self, dialog, result):
        try:
            file = dialog.open_finish(result)
            if file:
                self.val_entry.set_text(file.get_path())
        except Exception as e:
            print(f"File select failed: {e}")

    def on_folder_selected(self, dialog, result):
        try:
            folder = dialog.select_folder_finish(result)
            if folder:
                self.val_entry.set_text(folder.get_path())
        except Exception as e:
            print(f"Folder select failed: {e}")

    def on_save_clicked(self, button):
        name = self.name_entry.get_text().strip()
        if not name and not self.is_container_item:
            return

        if self.var_type_idx == 2:
            val = self.val_widget.get_active()
        elif self.var_type_idx in [5, 6]:
            val = self.val_widget.get_text()
        else:
            txt = self.val_widget.get_text()
            if self.var_type_idx == 1:
                try:
                    val = int(txt)
                except ValueError:
                    val = 0
            elif self.var_type_idx == 3:
                try:
                    val = json.loads(txt)
                    if not isinstance(val, list):
                        val = [txt]
                except Exception:
                    val = [item.strip() for item in txt.split(",") if item.strip()]
            elif self.var_type_idx == 4:
                try:
                    val = json.loads(txt)
                    if not isinstance(val, dict):
                        val = {}
                except Exception:
                    val = {}
            else:
                val = txt

        self.on_saved(self.old_name, name, val)
        self.close()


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

    def on_submit_clicked(self, button):
        val = self.entry.get_text()
        self.on_submitted(val)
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
            row = Adw.ActionRow(title=keys, subtitle=desc)
            list_box.append(row)

        scrolled.set_child(list_box)
        content_box.append(scrolled)
        toolbar_view.set_content(content_box)


class WebDriverConfigDialog(Adw.Window):
    def __init__(self, parent, config_dict, on_saved, on_reset):
        super().__init__(transient_for=parent, modal=True)
        self.parent_window = parent
        self.config_dict = config_dict
        self.on_saved = on_saved
        self.on_reset = on_reset

        self.set_default_size(500, 680)
        self.set_title("Configuration & Settings")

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
        scrolled.set_child(content_box)
        scrolled.set_vexpand(True)
        toolbar_view.set_content(scrolled)

        lbl_browser = Gtk.Label(label="Browser Choice:")
        lbl_browser.set_halign(Gtk.Align.START)
        content_box.append(lbl_browser)

        self.available_browsers = self.scan_installed_browsers()
        browser_labels = [b["label"] for b in self.available_browsers]
        
        if not browser_labels:
            browser_labels = ["Chrome"]
            self.available_browsers = [{"label": "Chrome", "name": "Chrome", "type": "system", "app_id": "com.google.Chrome", "exec": "google-chrome"}]

        self.browser_dropdown = Gtk.DropDown.new(Gtk.StringList.new(browser_labels), None)
        
        curr_browser_name = self.config_dict.get("browser", "Chrome")
        curr_browser_type = self.config_dict.get("browser_type", "system")
        curr_app_id = self.config_dict.get("browser_app_id", "com.google.Chrome")
        
        selected_idx = 0
        for i, b in enumerate(self.available_browsers):
            if b["name"] == curr_browser_name and b["type"] == curr_browser_type and b["app_id"] == curr_app_id:
                selected_idx = i
                break
        self.browser_dropdown.set_selected(selected_idx)
        content_box.append(self.browser_dropdown)

        lbl_profile = Gtk.Label(label="Browser Profile:")
        lbl_profile.set_halign(Gtk.Align.START)
        content_box.append(lbl_profile)

        self.profile_dropdown = Gtk.DropDown.new(Gtk.StringList.new(["Default"]), None)
        content_box.append(self.profile_dropdown)

        self.override_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.override_box.add_css_class("code-editor-frame")
        self.override_box.set_margin_top(6)
        self.override_box.set_margin_bottom(6)
        self.override_box.set_margin_start(0)
        self.override_box.set_margin_end(0)

        override_title = Gtk.Label(label="Firefox Flatpak Sandbox Permissions Helper:")
        override_title.set_halign(Gtk.Align.START)
        override_title.add_css_class("heading")
        self.override_box.append(override_title)

        override_desc = Gtk.Label(
            label="To allow GeckoDriver to access Firefox Flatpak's profile without sandbox blockages, grant host filesystem / profile permissions using Flatpak overrides:"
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

        content_box.append(self.override_box)

        lbl_selector = Gtk.Label(label="Default Selector Method:")
        lbl_selector.set_halign(Gtk.Align.START)
        content_box.append(lbl_selector)

        self.selectors_list = ["XPath", "CSS Selector", "ID", "Class Name", "Name", "Tag Name"]
        self.selector_dropdown = Gtk.DropDown.new(Gtk.StringList.new(self.selectors_list), None)
        curr_selector = self.config_dict.get("default_selector", "XPath")
        try:
            self.selector_dropdown.set_selected(self.selectors_list.index(curr_selector))
        except ValueError:
            self.selector_dropdown.set_selected(0)
        content_box.append(self.selector_dropdown)

        verbose_row = Adw.ActionRow(
            title="Enable Verbose Logging",
            subtitle="Show detailed step-by-step execution and variable/subscript lookups in the log"
        )
        self.verbose_switch = Gtk.Switch()
        self.verbose_switch.set_valign(Gtk.Align.CENTER)
        self.verbose_switch.set_active(self.config_dict.get("verbose_logging", False))
        verbose_row.add_suffix(self.verbose_switch)
        content_box.append(verbose_row)

        save_btn = Gtk.Button(label="Save Settings")
        save_btn.add_css_class("suggested-action")
        save_btn.add_css_class("pill")
        save_btn.set_margin_top(12)
        save_btn.connect("clicked", self.on_save_clicked)
        content_box.append(save_btn)

        separator = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        separator.set_margin_top(12)
        separator.set_margin_bottom(4)
        content_box.append(separator)

        lbl_reset = Gtk.Label(label="Reset Application:")
        lbl_reset.set_halign(Gtk.Align.START)
        lbl_reset.add_css_class("caption")
        content_box.append(lbl_reset)

        reset_btn = Gtk.Button(label="Reset App to Defaults")
        reset_btn.add_css_class("destructive-action")
        reset_btn.add_css_class("pill")
        reset_btn.connect("clicked", self.on_reset_clicked)
        content_box.append(reset_btn)

        self.populate_profiles(self.available_browsers[selected_idx])
        self.browser_dropdown.connect("notify::selected", lambda d, p: self.on_browser_selection_changed())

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
        import subprocess
        browsers = []
        seen_keys = set()

        def add_browser(label, name, b_type, app_id, executable):
            key = (name, b_type, app_id)
            if key not in seen_keys:
                seen_keys.add(key)
                browsers.append({
                    "label": label,
                    "name": name,
                    "type": b_type,
                    "app_id": app_id,
                    "exec": executable
                })

        in_flatpak = os.path.exists("/.flatpak-info")

        def run_cmd(cmd):
            try:
                full_cmd = f"flatpak-spawn --host {cmd}" if in_flatpak else cmd
                res = subprocess.run(full_cmd, shell=True, capture_output=True, text=True, timeout=3)
                if res.returncode == 0:
                    return res.stdout.strip()
            except Exception:
                pass
            return ""

        flatpak_apps = [
            ("org.mozilla.firefox", "Firefox", "Firefox (Flatpak)"),
            ("com.google.Chrome", "Chrome", "Chrome (Flatpak)"),
            ("org.chromium.Chromium", "Chromium", "Chromium (Flatpak)")
        ]

        for app_id, name, label in flatpak_apps:
            out = run_cmd(f"flatpak info {app_id}")
            if out or os.path.exists(f"/var/lib/flatpak/app/{app_id}") or os.path.exists(os.path.expanduser(f"~/.local/share/flatpak/app/{app_id}")):
                add_browser(label, name, "flatpak", app_id, "flatpak")

        if not in_flatpak:
            system_binaries = [
                ("firefox", "Firefox", "Firefox"),
                ("firefox-esr", "Firefox", "Firefox ESR"),
                ("google-chrome", "Chrome", "Chrome"),
                ("chrome", "Chrome", "Chrome"),
                ("chromium", "Chromium", "Chromium"),
                ("chromium-browser", "Chromium", "Chromium-browser")
            ]

            for bin_name, name, label in system_binaries:
                path_out = run_cmd(f"command -v {bin_name}")
                if path_out:
                    add_browser(label, name, "system", "", path_out.splitlines()[0])

        return browsers

    def on_browser_selection_changed(self):
        idx = self.browser_dropdown.get_selected()
        if 0 <= idx < len(self.available_browsers):
            browser_obj = self.available_browsers[idx]
            self.populate_profiles(browser_obj)
            
            if browser_obj["name"] == "Firefox" and browser_obj["type"] == "flatpak":
                self.override_box.set_visible(True)
            else:
                self.override_box.set_visible(False)

    def scan_available_profiles(self, browser_obj):
        import subprocess
        profiles = ["Default"]
        browser_name = browser_obj["name"]
        browser_type = browser_obj["type"]
        app_id = browser_obj["app_id"]

        def get_host_dir_entries(path):
            if os.path.exists(path) and os.path.isdir(path):
                try:
                    return os.listdir(path)
                except Exception:
                    pass
            if os.path.exists("/.flatpak-info"):
                try:
                    cmd = f'flatpak-spawn --host sh -c "ls -1 \\"{path}\\" 2>/dev/null"'
                    res = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=3)
                    if res.returncode == 0 and res.stdout:
                        return [line.strip() for line in res.stdout.splitlines() if line.strip()]
                except Exception:
                    pass
            return []

        user_name = os.environ.get("USER") or os.environ.get("LOGNAME") or "user"
        candidate_homes = {os.path.expanduser("~"), f"/home/{user_name}", f"/var/home/{user_name}", f"/run/host/home/{user_name}"}
        if "HOME" in os.environ:
            candidate_homes.add(os.environ["HOME"])

        target_paths = []
        if browser_type == "flatpak":
            flatpak_home_rel = f".var/app/{app_id}"
            for h_dir in candidate_homes:
                base_app_dir = os.path.join(h_dir, flatpak_home_rel)
                if browser_name in ["Chrome", "Chromium"]:
                    conf_sub = "config/google-chrome" if browser_name == "Chrome" else "config/chromium"
                    target_paths.append(os.path.join(base_app_dir, conf_sub))
                elif browser_name == "Firefox":
                    target_paths.append(os.path.join(base_app_dir, ".mozilla/firefox"))
        else:
            if browser_name in ["Chrome", "Chromium"]:
                sub = "google-chrome" if browser_name == "Chrome" else "chromium"
                for h_dir in candidate_homes:
                    target_paths.append(os.path.join(h_dir, f".config/{sub}"))
            elif browser_name == "Firefox":
                for h_dir in candidate_homes:
                    target_paths.append(os.path.join(h_dir, ".mozilla/firefox"))

        for b_dir in target_paths:
            if browser_name in ["Chrome", "Chromium"]:
                entries = get_host_dir_entries(b_dir)
                for entry in entries:
                    if entry == "Default" or entry.startswith("Profile "):
                        if entry not in profiles:
                            profiles.append(entry)
            elif browser_name == "Firefox":
                ini_path = os.path.join(b_dir, "profiles.ini")
                if os.path.exists(ini_path):
                    try:
                        with open(ini_path, "r", encoding="utf-8", errors="ignore") as f:
                            for line in f:
                                if line.startswith("Path="):
                                    p_name = line.strip().split("=", 1)[1]
                                    label = os.path.basename(p_name)
                                    if label and label not in profiles:
                                        profiles.append(label)
                    except Exception:
                        pass
                entries = get_host_dir_entries(b_dir)
                for entry in entries:
                    if ("default" in entry.lower() or "." in entry) and entry not in ["pending-messager-ping"]:
                        if entry not in profiles:
                            profiles.append(entry)

        return profiles

    def populate_profiles(self, browser_obj):
        profiles = self.scan_available_profiles(browser_obj)
        self.profile_dropdown.set_model(Gtk.StringList.new(profiles))
        
        curr_profile = self.config_dict.get("profile", "Default")
        try:
            self.profile_dropdown.set_selected(profiles.index(curr_profile))
        except ValueError:
            self.profile_dropdown.set_selected(0)

        if browser_obj["name"] == "Firefox" and browser_obj["type"] == "flatpak":
            self.override_box.set_visible(True)
        else:
            self.override_box.set_visible(False)

    def on_save_clicked(self, button):
        b_idx = self.browser_dropdown.get_selected()
        s_idx = self.selector_dropdown.get_selected()
        p_idx = self.profile_dropdown.get_selected()

        if 0 <= b_idx < len(self.available_browsers):
            selected_browser_obj = self.available_browsers[b_idx]
            self.config_dict["browser"] = selected_browser_obj["name"]
            self.config_dict["browser_type"] = selected_browser_obj["type"]
            self.config_dict["browser_app_id"] = selected_browser_obj["app_id"]
            self.config_dict["browser_exec"] = selected_browser_obj["exec"]

        self.config_dict["default_selector"] = self.selectors_list[s_idx]
        self.config_dict["verbose_logging"] = self.verbose_switch.get_active()
        
        model = self.profile_dropdown.get_model()
        if model and p_idx < model.get_n_items():
            self.config_dict["profile"] = model.get_string(p_idx)

        self.on_saved()
        self.close()

    def on_reset_clicked(self, button):
        confirm_dialog = Adw.MessageDialog(
            transient_for=self,
            heading="Reset Application?",
            body="This will permanently delete all actions, variables, and reset configuration options back to defaults."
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
