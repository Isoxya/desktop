# -*- coding: utf-8 -*-
"""Browser and WebDriver settings form."""


import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gtk, Adw

from webstudio.ui.dialog_helpers import (
    _open_profile_bundle, _run_bg,
    _toast,
)
from webstudio.ui.shell.errors import report_status_error


class BrowserProfileProfilesMixin:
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
        return str(choice.get("app_id") or "") == str(config.get("app_id") or "")

    @staticmethod
    def _live_profile_name(config):
        from webstudio.browser import profiles as browser_profiles
        config = config if isinstance(config, dict) else {}
        token = browser_profiles.browser_token(
            config.get("browser"), config.get("browser_type"))
        key = ("builtin_profile"
               if token == browser_profiles.BUILTIN_TOKEN else "profile")
        return str(config.get(key) or browser_profiles.DEFAULT_PROFILE)

    def on_browser_row_changed(self, *_args):
        """Reflect the new browser's options, then persist the change."""
        if getattr(self, "_loading", False):
            return
        self.on_browser_selection_changed()
        # Changing the browser is a real setting edit, so it must auto-save
        # like every other control (the selector's own handler already does).
        self._on_setting_changed()

    def on_browser_selection_changed(self):
        self.populate_profile_list()

    def populate_profile_list(self):
        """Fill the profile selector from the profile choices.

        The selector shows imported profiles of the current browser, the
        permanent Incognito profile, and sentinel entries for the
        import/management flows.  It never lists a browser's own live profile
        directories.
        """
        from webstudio.browser import profiles as browser_profiles
        token = self.current_browser_token()
        records = browser_profiles.list_profile_choices(token)
        names = [r["name"] for r in records]
        if browser_profiles.DEFAULT_PROFILE not in names:
            # Incognito stays on top; Default is the next entry.
            index = (1 if names and browser_profiles.is_incognito(names[0])
                     else 0)
            names.insert(index, browser_profiles.DEFAULT_PROFILE)
        sentinels = [self.NEW_PROFILE_ITEM, self.IMPORT_FILE_ITEM]
        all_names = names + sentinels
        # Replacing the model destroys the dropdown's internal list view.
        # When only the selection changed there is no reason to do that, and
        # avoiding it keeps a click inside the popup from invalidating the
        # widget GTK is still activating.
        model_changed = getattr(self, "_profile_names", None) != all_names
        self._profile_names = all_names
        curr = (self.config_dict.get("builtin_profile")
                if token == browser_profiles.BUILTIN_TOKEN
                else self.config_dict.get("profile")) \
            or browser_profiles.DEFAULT_PROFILE
        self._ignore_profile_select = True
        try:
            if model_changed:
                self.profile_dropdown.set_model(Gtk.StringList.new(all_names))
            try:
                self.profile_dropdown.set_tooltip_text(
                    "Built-in browser profiles. Each profile keeps separate "
                    "cookies and site data. Incognito is temporary and is "
                    "never saved:\n"
                    + browser_profiles.library_root())
            except Exception:
                pass
            if curr in names:
                self.profile_dropdown.set_selected(names.index(curr))
            elif browser_profiles.DEFAULT_PROFILE in names:
                self.profile_dropdown.set_selected(
                    names.index(browser_profiles.DEFAULT_PROFILE))
            else:
                self.profile_dropdown.set_selected(0)
        finally:
            self._ignore_profile_select = False

        self.profile_dropdown.set_visible(True)

    def select_profile_by_name(self, name):
        """Select ``name`` (or Default) without firing the handler."""
        from webstudio.browser import profiles as browser_profiles
        names = getattr(self, "_profile_names", [])
        if name in names:
            idx = names.index(name)
        elif browser_profiles.DEFAULT_PROFILE in names:
            idx = names.index(browser_profiles.DEFAULT_PROFILE)
        else:
            idx = 0
        self._ignore_profile_select = True
        try:
            self.profile_dropdown.set_selected(idx)
        finally:
            self._ignore_profile_select = False

    def populate_subflow_profile_list(self):
        """Fill the separate-tab profile selector for the open subflow.

        Unlike the project profile selector, this one has no New/Import
        sentinel rows: a subflow's tab profile is only a saved choice, and
        managing profiles belongs to a normal project's Configure page.
        """
        from webstudio.browser import profiles as browser_profiles
        row = getattr(self, "subflow_tab_profile_row", None)
        if row is None:
            return
        names = [record["name"]
                 for record in browser_profiles.list_profile_choices(
                     browser_profiles.BUILTIN_TOKEN)]
        if browser_profiles.DEFAULT_PROFILE not in names:
            index = (1 if names and browser_profiles.is_incognito(names[0])
                     else 0)
            names.insert(index, browser_profiles.DEFAULT_PROFILE)
        model_changed = getattr(self, "_subflow_profile_names", None) != names
        self._subflow_profile_names = names
        current = str(getattr(self, "subflow_tab_profile", "") or
                      browser_profiles.DEFAULT_PROFILE)
        was_loading = getattr(self, "_loading", False)
        self._loading = True
        try:
            if model_changed:
                row.set_model(Gtk.StringList.new(names))
            if current in names:
                row.set_selected(names.index(current))
            elif browser_profiles.DEFAULT_PROFILE in names:
                row.set_selected(
                    names.index(browser_profiles.DEFAULT_PROFILE))
            else:
                row.set_selected(0)
        finally:
            self._loading = was_loading
        self._sync_subflow_tab_profile_sensitivity()

    def select_subflow_profile_by_name(self, name):
        """Select a separate-tab profile without firing the handler."""
        from webstudio.browser import profiles as browser_profiles
        row = getattr(self, "subflow_tab_profile_row", None)
        if row is None:
            return
        names = getattr(self, "_subflow_profile_names", [])
        if name in names:
            idx = names.index(name)
        elif browser_profiles.DEFAULT_PROFILE in names:
            idx = names.index(browser_profiles.DEFAULT_PROFILE)
        else:
            idx = 0
        was_loading = getattr(self, "_loading", False)
        self._loading = True
        try:
            row.set_selected(idx)
        finally:
            self._loading = was_loading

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

    def current_browser_token(self):
        """Library token of the project browser, always the built-in one.

        Preferences and Configure no longer offer a browser selector, so the
        profile library is always read for the embedded browser.
        """
        from webstudio.browser import profiles as browser_profiles
        return browser_profiles.BUILTIN_TOKEN

    def import_profile_from_file(self):
        """Pick a .webstudio profile bundle and add it to the library."""
        _open_profile_bundle(self, self._do_import_profile_file)

    def _do_import_profile_file(self, path):
        from webstudio.browser import profiles as browser_profiles

        def work():
            return browser_profiles.import_from_bundle(path)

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

    def _show_profile_error(self, heading, body):
        report_status_error(self, body, heading=heading)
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
        self.select_profile_by_name(
            self.config_dict.get("builtin_profile") or "Default")
        if item == self.NEW_PROFILE_ITEM:
            self.prompt_new_builtin_profile()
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
                try:
                    created = browser_profiles.create_profile(entry.get_text())
                except ValueError as exc:
                    self._show_profile_error(
                        "Could Not Create Profile", str(exc))
                    return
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
