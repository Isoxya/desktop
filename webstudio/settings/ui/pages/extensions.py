# -*- coding: utf-8 -*-
"""Settings page for extensions: custom actions from ``.webstudio`` files."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk

from webstudio.extensions.authoring import slug, write_extension
from webstudio.extensions.manifest import ExtensionError
from webstudio.extensions.store import get_store
from webstudio.ui import file_dialogs
from webstudio.ui.key_handling import close_on_escape

from webstudio.ui.icons import Icon


class ExtensionsPage:
    """List the installed extensions and manage them."""

    def __init__(self, parent_window, settings_window=None):
        self.parent_window = parent_window
        self.settings_window = settings_window
        self.page = None
        self.group = None
        self.problems_group = None
        self._rows = []
        self._problem_rows = []
        self.store = get_store()

    # -- the page ------------------------------------------------------------- #
    def build_page(self):
        self.page = Adw.PreferencesPage()
        self.group = Adw.PreferencesGroup()
        self.group.set_title("Installed Extensions")
        self.group.set_description(
            "An extension adds custom actions to the Add Action list. It is "
            "a .webstudio file whose actions are built from ordinary "
            "actions, so it can only do what you can see in them. Actions "
            "that run code are marked.")
        self.page.add(self.group)
        self.problems_group = Adw.PreferencesGroup()
        self.problems_group.set_title("Could Not Load")
        self.problems_group.set_description(
            "These files are in the extensions folder but were not loaded.")
        self.page.add(self.problems_group)
        self.refresh()
        return self.page

    def build_bottom_bar(self):
        existing = getattr(self, "_bottom_bar", None)
        if existing is not None:
            return existing
        add = Gtk.Button(label="Add Extension…")
        add.add_css_class("suggested-action")
        add.add_css_class("pill")
        add.add_css_class("large-pill-btn")
        add.set_tooltip_text("Install an extension from a .webstudio file")
        add.connect("clicked", self._on_add)
        create = Gtk.Button(label="Publish from Open Project…")
        create.add_css_class("pill")
        create.add_css_class("large-pill-btn")
        create.set_tooltip_text(
            "Make an extension from the subflows of the open project")
        create.connect("clicked", self._on_publish)
        inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        inner.set_halign(Gtk.Align.CENTER)
        inner.append(add)
        inner.append(create)
        wrap = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        wrap.set_halign(Gtk.Align.CENTER)
        wrap.set_margin_top(10)
        wrap.set_margin_bottom(10)
        wrap.set_margin_start(12)
        wrap.set_margin_end(12)
        wrap.append(inner)
        bar = Gtk.ActionBar()
        bar.set_center_widget(wrap)
        self.add_button, self.publish_button = add, create
        self._bottom_bar = bar
        self._sync_sensitive()
        return bar

    def _sync_sensitive(self):
        running = bool(getattr(self.parent_window, "is_running", False))
        for button in (getattr(self, "add_button", None),
                       getattr(self, "publish_button", None)):
            if button is not None:
                button.set_sensitive(not running)

    # -- rows ------------------------------------------------------------------- #
    @staticmethod
    def _clear(group, rows):
        for row in list(rows):
            try:
                group.remove(row)
            except Exception:
                pass
        rows.clear()

    def refresh(self):
        if self.group is None:
            return
        self._sync_sensitive()
        self._clear(self.group, self._rows)
        self._clear(self.problems_group, self._problem_rows)
        extensions = self.store.listed()
        if not extensions:
            empty = Adw.ActionRow(
                title="No extensions installed",
                subtitle="Add a .webstudio extension file to get its actions.")
            empty.set_activatable(False)
            self.group.add(empty)
            self._rows.append(empty)
        for extension in extensions:
            row = self._extension_row(extension)
            self.group.add(row)
            self._rows.append(row)
        self.problems_group.set_visible(bool(self.store.problems))
        for name, message in self.store.problems:
            row = Adw.ActionRow(title=name, subtitle=message)
            row.set_subtitle_lines(4)
            row.set_activatable(False)
            self.problems_group.add(row)
            self._problem_rows.append(row)

    def _extension_row(self, extension):
        details = [part for part in (
            f"v{extension.version}" if extension.version else "",
            extension.author,
            f"{len(extension.actions)} action"
            f"{'s' if len(extension.actions) != 1 else ''}") if part]
        row = Adw.ExpanderRow(
            title=extension.name, subtitle=" · ".join(details))
        if extension.description:
            text = Adw.ActionRow(title=extension.description)
            text.set_title_lines(0)
            text.set_activatable(False)
            row.add_row(text)
        for action in extension.actions:
            line = Adw.ActionRow(title=action.title, subtitle=action.summary)
            line.set_subtitle_lines(2)
            line.set_activatable(False)
            if action.danger:
                note = Gtk.Label(label="Runs code")
                note.add_css_class("warning")
                note.set_valign(Gtk.Align.CENTER)
                note.set_tooltip_text(
                    "A step inside this action runs code on your computer.")
                line.add_suffix(note)
            row.add_row(line)
        enabled = Gtk.Switch()
        enabled.set_active(extension.enabled)
        enabled.set_valign(Gtk.Align.CENTER)
        enabled.set_tooltip_text("Turn the actions of this extension on or off")
        enabled.connect(
            "notify::active",
            lambda switch, _p, ext=extension: self._on_toggle(
                ext, switch.get_active()))
        row.add_suffix(enabled)
        remove = Gtk.Button(icon_name=Icon.DELETE)
        remove.add_css_class("flat")
        remove.add_css_class("error")
        remove.set_valign(Gtk.Align.CENTER)
        remove.set_tooltip_text("Remove this extension")
        remove.connect("clicked", lambda _b, ext=extension: self._on_remove(ext))
        remove.set_sensitive(not getattr(self.parent_window, "is_running",
                                         False))
        row.add_suffix(remove)
        return row

    # -- what the buttons do ------------------------------------------------------- #
    def _dialog_parent(self):
        return self.settings_window or self.parent_window

    def _toast(self, message):
        overlay = getattr(self.parent_window, "toast_overlay", None)
        if overlay is not None:
            overlay.add_toast(Adw.Toast.new(message))

    def _show_error(self, heading, body):
        show = getattr(self.parent_window, "_show_error_dialog", None)
        if callable(show):
            show(heading, body, transient_for=self._dialog_parent())
        else:
            print(f"{heading}: {body}")

    def _changed(self):
        """Redraw what shows actions: this page and the open workflow, whose
        rows may have gone from missing to known (or back)."""
        self.refresh()
        rebuild = getattr(self.parent_window, "rebuild_list_box", None)
        if callable(rebuild):
            rebuild()

    def _on_add(self, _button):
        if getattr(self.parent_window, "is_running", False):
            return
        file_dialogs.open_file(
            self._dialog_parent(), "Add Extension",
            filters=file_dialogs.project_filter(
                "Extensions (*.webstudio)"),
            on_picked=self.install_path,
            on_error=lambda exc: self._show_error(
                "Could Not Choose a File", str(exc)))

    def install_path(self, path, **_kwargs):
        try:
            extension, previous = self.store.install(path)
        except ExtensionError as exc:
            self._show_error("Could Not Add Extension", str(exc))
            return None
        if previous is None:
            self._toast(f'Added "{extension.name}" '
                        f"({len(extension.actions)} actions).")
        else:
            self._toast(f'Updated "{extension.name}" from '
                        f'{previous.version or "an unnumbered version"} to '
                        f'{extension.version or "an unnumbered version"}.')
        self._changed()
        return extension

    def _on_toggle(self, extension, enabled):
        try:
            self.store.set_enabled(extension.id, enabled)
        except ExtensionError as exc:
            self._show_error("Could Not Change Extension", str(exc))
        self._changed()

    def _on_remove(self, extension):
        if getattr(self.parent_window, "is_running", False):
            return
        dialog = Adw.MessageDialog(
            transient_for=self._dialog_parent(),
            heading="Remove Extension?",
            body=f'Remove "{extension.name}"? Projects that use its actions '
                 "will show them as missing until it is added again.")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("remove", "Remove")
        dialog.set_response_appearance(
            "remove", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_close_response("cancel")

        def answered(_dialog, response):
            if response == "remove":
                self.store.remove(extension.id)
                self._changed()

        dialog.connect("response", answered)
        dialog.present()

    # -- publishing ---------------------------------------------------------------- #
    def _on_publish(self, _button):
        records = list(getattr(self.parent_window, "local_subflows", None)
                       or [])
        if not records:
            self._toast("The open project has no subflows yet. Select cards "
                        "in the Graph and extract them first.")
            return
        PublishDialog(self, records).present()

    def publish(self, path, name, version, author, description, records):
        try:
            extension = write_extension(
                path, name, version, author, description, records)
        except ExtensionError as exc:
            self._show_error("Could Not Make Extension", str(exc))
            return None
        self._toast(f'Wrote "{extension.name}" with '
                    f"{len(extension.actions)} actions.")
        return extension


class PublishDialog(Adw.Window):
    """Choose which subflows of the open project become actions."""

    def __init__(self, page, records):
        super().__init__(transient_for=page._dialog_parent(), modal=True)
        close_on_escape(self)
        self.page = page
        self.records = records
        self.set_default_size(460, 600)
        self.set_title("Publish as Extension")
        toolbar = Adw.ToolbarView()
        self.set_content(toolbar)
        header = Adw.HeaderBar()
        header.set_show_start_title_buttons(False)
        header.set_show_end_title_buttons(False)
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda _b: self.close())
        header.pack_start(cancel)
        self.make = Gtk.Button(label="Publish…")
        self.make.add_css_class("suggested-action")
        self.make.connect("clicked", self._on_make)
        header.pack_end(self.make)
        toolbar.add_top_bar(header)

        form = Adw.PreferencesPage()
        about = Adw.PreferencesGroup(title="About")
        self.name = Adw.EntryRow(title="Name")
        self.version = Adw.EntryRow(title="Version")
        self.version.set_text("1.0.0")
        self.author = Adw.EntryRow(title="Author")
        self.description = Adw.EntryRow(title="Description")
        for row in (self.name, self.version, self.author, self.description):
            about.add(row)
        form.add(about)
        actions = Adw.PreferencesGroup(
            title="Actions",
            description="Each chosen subflow becomes an action. Its inputs "
                        "are the action's settings.")
        self.switches = []
        for record in records:
            switch = Adw.SwitchRow(title=record["name"])
            switch.set_subtitle(
                str(record.get("subflow_description") or "").strip())
            switch.set_active(True)
            actions.add(switch)
            self.switches.append((switch, record))
        form.add(actions)
        toolbar.set_content(form)

    def _on_make(self, _button):
        chosen = [record for switch, record in self.switches
                  if switch.get_active()]
        name = self.name.get_text().strip()
        if not name:
            self.page._toast("Give the extension a name.")
            return
        if not chosen:
            self.page._toast("Choose at least one subflow.")
            return
        details = (name, self.version.get_text(), self.author.get_text(),
                   self.description.get_text(), chosen)

        def picked(path):
            if not path.lower().endswith(".webstudio"):
                path += ".webstudio"
            if self.page.publish(path, *details) is not None:
                self.close()

        file_dialogs.save_file(
            self, "Publish Extension",
            filters=file_dialogs.project_filter("Extensions (*.webstudio)"),
            initial_name=slug(name) + ".webstudio", on_picked=picked,
            on_error=lambda exc: self.page._show_error(
                "Could Not Choose a File", str(exc)))
