# -*- coding: utf-8 -*-
"""The imported browser profile manager."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw

from webstudio.ui.key_handling import close_on_escape
from webstudio.ui.a11y import describe_icon_controls
from webstudio.ui.dialog_helpers import (
    _fmt_mtime, _fmt_size, _open_profile_bundle, _run_bg,
    _save_profile_bundle, _scroll_boxed_list, _toast,
)
from webstudio.ui.shell.errors import report_status_error

from webstudio.ui.icons import Icon


# The flat menu button Adwaita renders at 34x34.  The locked Incognito row
# uses an equally sized slot so its padlock lines up with the menu icons.
_ACTION_SLOT_SIZE = 34


class ProfileManagerDialog(Adw.Window):
    """Manage browser profiles: create, import, rename, duplicate, export, delete.

    A created profile starts empty.  Deleting one removes only its archive and
    working copy; a browser the profile came from keeps its own directory
    untouched, ready to be imported again.
    """

    def __init__(self, parent, on_changed=None):
        super().__init__(transient_for=parent, modal=True)
        close_on_escape(self)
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
            subtitle="Profiles and Incognito"))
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
        self.btn_clear = Gtk.Button(label="Clear Cookies and Site Data")
        self.btn_clear.connect("clicked", self.on_clear_clicked)

        # The bottom bar holds the two ways to add a profile: start a new
        # empty one, or import a bundle.
        self.btn_create_profile = Gtk.Button(label="Create New Profile")
        self.btn_create_profile.add_css_class("pill")
        self.btn_create_profile.add_css_class("suggested-action")
        self.btn_create_profile.add_css_class("large-pill-btn")
        self.btn_create_profile.set_tooltip_text(
            "Create an empty profile with its own cookies and logins")
        self.btn_create_profile.connect(
            "clicked", self.on_create_profile_clicked)

        self.btn_import_file = Gtk.Button(label="Import from File…")
        self.btn_import_file.add_css_class("pill")
        self.btn_import_file.add_css_class("large-pill-btn")
        self.btn_import_file.set_tooltip_text(
            "Open a .webstudio profile bundle")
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

        # Use the same PreferencesPage/PreferencesGroup structure as every
        # other Settings destination.  That gives the page libadwaita's
        # standard centered content width and margins instead of the old
        # hand-set 18 px box margins.
        page = Adw.PreferencesPage()
        self.page = page

        self.profiles_group = Adw.PreferencesGroup()
        self.profiles_group.set_title("Profiles")
        self.profiles_group.set_description(
            "Each profile keeps its own cookies and logins on disk. Create an "
            "empty profile, or import a copy from a browser. Removing one "
            "leaves the browser it came from untouched. Incognito is always "
            "available, cannot be changed, and never saves its data.")
        page.add(self.profiles_group)

        self.profile_list = Gtk.ListBox()
        self.profile_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.profile_list.add_css_class("boxed-list")
        self.profile_list.set_valign(Gtk.Align.START)
        self.profile_list.connect("row-selected", self.on_row_selected)
        self.profiles_group.add(_scroll_boxed_list(self.profile_list))

        self._page = page
        return page

    def build_bottom_bar(self):
        """The create/import action bar, reusable by the Settings window.

        Built once and cached: the buttons can only live in one place, so a
        second call hands back the same bar instead of re-parenting them.
        """
        existing = getattr(self, "_bottom_bar", None)
        if existing is not None:
            return existing

        import_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        import_bar.set_halign(Gtk.Align.CENTER)
        import_bar.append(self.btn_create_profile)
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
        ephemeral = bool(rec.get("ephemeral"))
        row = Adw.ActionRow()
        row.set_title(rec["name"])
        if ephemeral:
            row.set_subtitle(
                "Temporary · cleared on session, run start and run end")
        else:
            row.set_subtitle("%s · %s · modified %s" % (
                browser_profiles.token_to_label(rec["token"]),
                _fmt_size(rec.get("size")), _fmt_mtime(rec.get("mtime"))))
        row._ws_name = rec["name"]
        row._ws_token = rec["token"]
        row._ws_ephemeral = ephemeral
        row.set_activatable(True)

        avatar = Adw.Avatar()
        avatar.set_size(32)
        avatar.set_show_initials(True)
        avatar.set_text(rec["name"])
        avatar.set_valign(Gtk.Align.CENTER)
        row.add_prefix(avatar)

        row._ws_items = {}
        row._ws_menu_btn = None
        if ephemeral:
            # Match the menu button's footprint exactly: the padlock must sit
            # on the same vertical centre and in the same column as the menu
            # icons of the other rows.
            slot = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
            slot.set_size_request(_ACTION_SLOT_SIZE, _ACTION_SLOT_SIZE)
            # Adw.ActionRow can hand a short row's suffix area extra width.
            # Anchor the slot to the same right edge as the menu buttons.
            slot.set_halign(Gtk.Align.END)
            slot.set_valign(Gtk.Align.CENTER)
            slot.set_tooltip_text(
                "Permanent profile; its data is never saved")
            lock = Gtk.Image.new_from_icon_name(Icon.PROFILE_LOCKED)
            lock.set_pixel_size(16)
            lock.set_hexpand(True)
            lock.set_halign(Gtk.Align.CENTER)
            lock.set_valign(Gtk.Align.CENTER)
            slot.append(lock)
            row.add_suffix(slot)
            row._ws_lock_slot = slot
            row._ws_lock_icon = lock
            return row

        def make_item(label, handler, destructive=False):
            item = Gtk.Button(label=label)
            item.add_css_class("flat")
            item.set_halign(Gtk.Align.FILL)
            if destructive:
                item.add_css_class("error")
            item.connect(
                "clicked",
                lambda b, r=row: [
                    self._close_row_menu(r), self._select_row(r), handler(b)])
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
        if rec["token"] == browser_profiles.BUILTIN_TOKEN:
            box.append(make_item("Clear Cookies and Site Data…",
                                 self.on_clear_clicked, destructive=True))
        box.append(make_item("Delete", self.on_delete_clicked, destructive=True))
        popover.set_child(box)

        menu_btn = Gtk.MenuButton()
        menu_btn.set_icon_name(Icon.MENU)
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

    def _select_row(self, row):
        """Make row actions operate on the row whose menu was clicked."""
        if self.profile_list.get_selected_row() is not row:
            self.profile_list.select_row(row)

    # -- listing -------------------------------------------------------------- #
    def refresh(self, select_name=None):
        """Rebuild the list; keeps the selected profile when possible."""
        from webstudio.browser import profiles as browser_profiles
        if select_name is None:
            row = self.profile_list.get_selected_row()
            select_name = getattr(row, "_ws_name", None) if row else None
        while child := self.profile_list.get_first_child():
            self.profile_list.remove(child)
        records = browser_profiles.list_profile_choices()
        select_row = None
        first_real_row = None
        for rec in records:
            row = self._build_profile_row(rec)
            describe_icon_controls(row)
            self.profile_list.append(row)
            if rec["name"] == select_name:
                select_row = row
            if first_real_row is None and not rec.get("ephemeral"):
                first_real_row = row
        if not records:
            empty = Adw.ActionRow(
                title="No Profiles Yet",
                subtitle="Create a new empty profile, import a profile from a "
                         "browser, or open a .webstudio bundle someone shared "
                         "with you.")
            empty.set_activatable(False)
            empty.set_selectable(False)
            empty.add_prefix(Gtk.Image.new_from_icon_name(
                Icon.PROFILE_MANAGER))
            self.profile_list.append(empty)
        if select_row is None and records:
            # Prefer a real, editable profile so the manager does not open
            # with every action disabled; Incognito is the only fallback.
            select_row = (first_real_row
                          or self.profile_list.get_row_at_index(0))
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
        return {
            "name": name,
            "token": token,
            "ephemeral": bool(getattr(row, "_ws_ephemeral", False)),
        }

    def on_row_selected(self, _listbox, row):
        self._update_sensitivity()

    def _update_sensitivity(self):
        rec = self.selected_record()
        has_row = rec is not None
        editable = has_row and not self._busy and not rec.get("ephemeral")
        for widget in (self.btn_rename, self.btn_duplicate,
                       self.btn_export, self.btn_delete, self.btn_clear):
            widget.set_sensitive(editable)
        self.btn_create_profile.set_sensitive(not self._busy)
        self.btn_import_file.set_sensitive(not self._busy)
        child = self.profile_list.get_first_child()
        while child is not None:
            # A row's own menu stays usable even while the locked Incognito
            # row is selected; only the Incognito row itself has no actions.
            row_editable = (not self._busy
                            and not getattr(child, "_ws_ephemeral", False))
            items = getattr(child, "_ws_items", None) or {}
            for label, item in items.items():
                item.set_sensitive(row_editable)
            child = child.get_next_sibling()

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
        report_status_error(self, body, heading=heading)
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
        entry.set_placeholder_text("Profile name")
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

    # -- create --------------------------------------------------------------- #
    def on_create_profile_clicked(self, button):
        self._prompt_name(
            "Create New Profile",
            "A new empty profile keeps its own cookies, logins and site data "
            "on disk for the next time WebStudio starts.",
            "",
            self._create_profile)

    def _create_profile(self, name):
        from webstudio.browser import profiles as browser_profiles
        if not str(name or "").strip():
            self._error("Could Not Create Profile", "Enter a profile name.")
            return
        cleaned = browser_profiles.sanitize_profile_name(name)
        existing = {
            record["name"]
            for record in browser_profiles.list_profile_choices()
        }
        if cleaned in existing:
            self._error(
                "Could Not Create Profile",
                f"A profile named '{cleaned}' already exists.")
            return
        try:
            created = browser_profiles.create_profile(cleaned)
        except ValueError as exc:
            self._error("Could Not Create Profile", str(exc))
            return
        self._finish(created, "Created profile '%s'" % created)

    # -- import --------------------------------------------------------------- #
    def on_import_file_clicked(self, button):
        _open_profile_bundle(self, self._do_import_file)

    def _do_import_file(self, path):
        from webstudio.browser import profiles as browser_profiles
        self._set_busy(True)

        def work():
            return browser_profiles.import_from_bundle(path)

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
        if not rec or rec.get("ephemeral"):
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
        if not rec or rec.get("ephemeral"):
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
        if not rec or rec.get("ephemeral"):
            return
        initial = f"{rec['name']}.webstudio"
        _save_profile_bundle(
            self, initial, lambda path: self._do_export(rec, path))

    def _do_export(self, rec, path):
        from webstudio.browser import profiles as browser_profiles
        self._set_busy(True)

        def work():
            return browser_profiles.export_to_bundle(
                rec["name"], rec["token"], path)

        def done(dest):
            self._set_busy(False)
            _toast(self, "Exported profile bundle to %s" % dest)

        def failed(exc):
            self._set_busy(False)
            self._error("Export Failed", str(exc))

        _run_bg(work, done, failed)

    def on_clear_clicked(self, button):
        rec = self.selected_record()
        if not rec or rec.get("ephemeral"):
            return
        from webstudio.browser import profiles as browser_profiles
        if rec["token"] != browser_profiles.BUILTIN_TOKEN:
            return
        dialog = Adw.MessageDialog(
            transient_for=self,
            heading=f"Clear Cookies and Site Data from '{rec['name']}'?",
            body="This signs the profile out of every website and removes its "
                 "cookies, local storage and caches. The profile itself stays, "
                 "and any open tab for it is reloaded empty.",
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("clear", "Clear Data")
        dialog.set_response_appearance("clear", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")

        def on_response(dlg, response_id):
            if response_id != "clear":
                return
            clear = getattr(self.main_window, "clear_builtin_profile_data", None)
            if callable(clear):
                if clear(rec["name"]):
                    self._finish(
                        rec["name"],
                        "Cleared cookies and site data from '%s'" % rec["name"])
                return
            try:
                browser_profiles.clear_profile_data(
                    rec["name"], browser_profiles.BUILTIN_TOKEN)
            except Exception as exc:
                self._error("Clear Failed", str(exc))
                return
            self._finish(
                rec["name"],
                "Cleared cookies and site data from '%s'" % rec["name"])

        dialog.connect("response", on_response)
        dialog.present()
        self._clear_dialog = dialog
        return dialog

    def on_delete_clicked(self, button):
        rec = self.selected_record()
        if not rec or rec.get("ephemeral"):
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
