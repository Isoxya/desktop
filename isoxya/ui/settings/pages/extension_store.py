# -*- coding: utf-8 -*-
"""The Browse view inside the Extensions settings page."""

import os
import shutil
import tempfile

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk

from isoxya.extensions.catalog import download_extension, fetch_catalog
from isoxya.extensions.manifest import parse_extension
from isoxya.extensions.store import EXTENSION_SUFFIX, get_store
from isoxya.ui.dialog_helpers import (
    _fmt_mtime, _fmt_size, _run_bg, toast_to_parent,
)
from isoxya.ui.icons import Icon


class ExtensionStorePage:
    """Browse the official catalog and install one extension at a time."""

    def __init__(self, parent_window, settings_window=None, *,
                 store=None, catalog_fetcher=None, extension_downloader=None,
                 auto_refresh=False):
        self.parent_window = parent_window
        self.settings_window = settings_window
        self.store = store or get_store()
        self._fetch_catalog = catalog_fetcher or fetch_catalog
        self._download_extension = extension_downloader or download_extension
        self.auto_refresh = bool(auto_refresh)
        self.catalog = None
        self._busy = False
        self._installing = set()
        self._rows = []
        self.page = None
        self.group = None
        self.refresh_button = None
        self.search_entry = None

    # -- the page ------------------------------------------------------------- #
    def build_page(self):
        if self.page is not None:
            return self.page
        self.page = Adw.PreferencesPage()

        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_placeholder_text(
            "Name, author, or description")
        self.search_entry.set_hexpand(True)
        self.search_entry.connect("search-changed", self._on_search_changed)
        self.refresh_button = Gtk.Button(icon_name=Icon.REFRESH)
        self.refresh_button.add_css_class("flat")
        self.refresh_button.set_valign(Gtk.Align.CENTER)
        self.refresh_button.set_tooltip_text(
            "Refresh the official extension catalog")
        self.refresh_button.connect("clicked", lambda *_: self.refresh())
        controls.append(self.search_entry)
        controls.append(self.refresh_button)
        controls_group = Adw.PreferencesGroup()
        controls_group.add(controls)
        self.page.add(controls_group)

        self.group = Adw.PreferencesGroup()
        self.group.set_title("Available Extensions")
        self.page.add(self.group)

        if self.auto_refresh:
            self.refresh()
        else:
            self._render_catalog()
        return self.page

    # -- catalog loading ------------------------------------------------------ #
    def _set_status(self, text):
        if self.refresh_button is not None:
            self.refresh_button.set_tooltip_text(text)

    def _sync_busy(self):
        if self.refresh_button is not None:
            self.refresh_button.set_sensitive(not self._busy)

    def refresh(self):
        """Fetch the official catalog without blocking the settings window."""
        if self._busy:
            return False
        self._busy = True
        self._sync_busy()
        self._set_status("Loading the extension catalog…")
        _run_bg(
            self._fetch_catalog,
            self._on_catalog_loaded,
            self._on_catalog_error)
        return True

    def _on_catalog_loaded(self, catalog):
        self._busy = False
        self.catalog = catalog
        self._sync_busy()
        if catalog.cached:
            self._set_status(
                "Offline. Showing the catalog updated "
                f"{_fmt_mtime(catalog.updated_at)}.")
        elif catalog.updated_at:
            self._set_status(
                f"Updated {_fmt_mtime(catalog.updated_at)}.")
        else:
            self._set_status("Catalog loaded.")
        self._render_catalog()

    def _on_catalog_error(self, exc):
        self._busy = False
        self._sync_busy()
        self._set_status(f"Could not load the catalog: {exc}")
        self._toast(str(exc))
        self._render_catalog()

    # -- rows ----------------------------------------------------------------- #
    @staticmethod
    def _clear(group, rows):
        if group is None:
            return
        for row in list(rows):
            try:
                group.remove(row)
            except Exception:
                pass
        rows.clear()

    def _visible_entries(self):
        if self.catalog is None:
            return []
        query = (self.search_entry.get_text()
                 if self.search_entry is not None else "")
        return [entry for entry in self.catalog.entries
                if entry.matches(query)]

    def _render_catalog(self):
        self._clear(self.group, self._rows)
        if self.group is None:
            return
        if self.catalog is None:
            row = Adw.ActionRow(
                title="Catalog not loaded",
                subtitle="Press Refresh to fetch the extension catalog.")
            row.set_activatable(False)
            self.group.add(row)
            self._rows.append(row)
            return
        entries = self._visible_entries()
        if not entries:
            row = Adw.ActionRow(
                title="No extensions match",
                subtitle="Try a different search or refresh the catalog.")
            row.set_activatable(False)
            self.group.add(row)
            self._rows.append(row)
            return
        for entry in entries:
            row = self._entry_row(entry)
            self.group.add(row)
            self._rows.append(row)

    def _entry_row(self, entry):
        installed = self.store.extensions.get(entry.id)
        details = [f"v{entry.version}"]
        if entry.author:
            details.append(entry.author)
        if entry.size:
            details.append(_fmt_size(entry.size))
        if installed is not None:
            details.append(
                "Installed " + (f"v{installed.version}"
                                if installed.version else "(unnumbered)"))
        row = Adw.ExpanderRow(
            title=entry.name, subtitle=" · ".join(details))
        if entry.description:
            description = Adw.ActionRow(title=entry.description)
            description.set_title_lines(0)
            description.set_activatable(False)
            row.add_row(description)
        if entry.isoxya_version:
            minimum = Adw.ActionRow(
                title="Requires Isoxya",
                subtitle=f"{entry.isoxya_version} or newer")
            minimum.set_activatable(False)
            row.add_row(minimum)
        if entry.homepage:
            homepage = Adw.ActionRow(
                title="Homepage", subtitle=entry.homepage)
            homepage.set_activatable(False)
            row.add_row(homepage)
        if entry.license:
            license_row = Adw.ActionRow(
                title="License", subtitle=entry.license)
            license_row.set_activatable(False)
            row.add_row(license_row)
        button = Gtk.Button(
            label="Installing…" if entry.id in self._installing
            else ("Reinstall" if installed is not None else "Install"))
        button.add_css_class("suggested-action")
        button.set_valign(Gtk.Align.CENTER)
        button.set_sensitive(entry.id not in self._installing)
        button.connect("clicked", lambda *_: self._start_install(entry))
        row.add_suffix(button)
        return row

    def _on_search_changed(self, _entry):
        self._render_catalog()

    # -- installing ----------------------------------------------------------- #
    def _start_install(self, entry):
        if entry.id in self._installing:
            return
        self._installing.add(entry.id)
        self._render_catalog()

        def work():
            directory = tempfile.mkdtemp(prefix="isoxya-extension-store-")
            path = os.path.join(directory, entry.id + EXTENSION_SUFFIX)
            try:
                self._download_extension(entry, path)
                extension = parse_extension(path)
                return directory, path, extension
            except Exception:
                shutil.rmtree(directory, ignore_errors=True)
                raise

        _run_bg(
            work,
            lambda result: self._on_downloaded(entry, result),
            lambda exc: self._on_install_error(entry, exc))

    def _on_downloaded(self, entry, downloaded):
        directory, path, extension = downloaded
        dangerous = any(action.danger for action in extension.actions)
        if not dangerous:
            self._install_downloaded(entry, directory, path)
            return
        dialog = Adw.MessageDialog(
            transient_for=self._dialog_parent(),
            heading="Install an Extension That Runs Code?",
            body=(
                f'"{extension.name}" contains an action that runs code on '
                "this computer. Only install extensions from authors you "
                "trust. The extension is checked against the catalog "
                "checksum, but that does not inspect what the code does."))
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("install", "Install Anyway")
        dialog.set_response_appearance(
            "install", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")

        def answered(_dialog, response):
            if response == "install":
                self._install_downloaded(entry, directory, path)
            else:
                self._discard_download(entry, directory)

        dialog.connect("response", answered)
        dialog.present()

    def _install_downloaded(self, entry, directory, path):
        def work():
            try:
                return self.store.install(path)
            finally:
                shutil.rmtree(directory, ignore_errors=True)

        _run_bg(
            work,
            lambda result: self._on_install_done(entry, result),
            lambda exc: self._on_install_error(entry, exc))

    def _discard_download(self, entry, directory):
        shutil.rmtree(directory, ignore_errors=True)
        self._installing.discard(entry.id)
        self._render_catalog()

    def _on_install_done(self, entry, result):
        extension, previous = result
        self._installing.discard(entry.id)
        if previous is None:
            self._toast(
                f'Installed "{extension.name}" '
                f"({len(extension.actions)} actions).")
        else:
            self._toast(
                f'Updated "{extension.name}" from '
                f'{previous.version or "an unnumbered version"} to '
                f'{extension.version or "an unnumbered version"}.')
        self._render_catalog()
        self._refresh_extension_users()

    def _on_install_error(self, entry, exc):
        self._installing.discard(entry.id)
        self._render_catalog()
        self._show_error("Could Not Install Extension", str(exc))

    def _refresh_extension_users(self):
        """Make the new actions appear in the Extensions page and workflow."""
        page = getattr(self.settings_window, "_extensions_page", None)
        if page is not None:
            page.refresh()
        rebuild = getattr(self.parent_window, "rebuild_list_box", None)
        if callable(rebuild):
            rebuild()

    # -- shared dialogs ------------------------------------------------------- #
    def _dialog_parent(self):
        return self.settings_window or self.parent_window

    def _toast(self, message):
        toast_to_parent(self, message)

    def _show_error(self, heading, body):
        show = getattr(self.parent_window, "_show_error_dialog", None)
        if callable(show):
            show(heading, body, transient_for=self._dialog_parent())
        else:
            print(f"{heading}: {body}")


__all__ = ["ExtensionStorePage"]
