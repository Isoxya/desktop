# -*- coding: utf-8 -*-
"""Dialog for importing a profile from an installed browser."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw

from webstudio.ui.dialog_helpers import (
    _plain_row, _run_bg, _scroll_boxed_list,
)


class ImportFromBrowserDialog(Adw.Window):
    """Zip a profile out of an installed browser into the .wsp library.

    The browser's own directory is only read; the imported archive becomes
    the copy automations run on, so the original profile stays intact.
    """

    def __init__(self, parent, on_imported):
        super().__init__(transient_for=parent, modal=True)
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
        close_btn.set_tooltip_text("Close")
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

    def on_row_selected(self, _listbox, row):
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
