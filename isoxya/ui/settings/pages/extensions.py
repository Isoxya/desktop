# -*- coding: utf-8 -*-
"""Settings page for extensions: custom actions from ``.isy`` files."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk

from isoxya.extensions.authoring import slug, write_extension
from isoxya.extensions.manifest import ExtensionError
from isoxya.extensions.store import get_store
from isoxya.ui import file_dialogs
from isoxya.ui.dialog_helpers import toast_to_parent
from isoxya.ui.key_handling import close_on_escape
from isoxya.ui.settings.pages.extension_store import ExtensionStorePage

from isoxya.ui.icons import Icon


class ExtensionsPage:
    """List installed extensions and browse the catalog from one page."""

    PAGE_INSTALLED = "installed"
    PAGE_BROWSE = "browse"

    def __init__(self, parent_window, settings_window=None):
        self.parent_window = parent_window
        self.settings_window = settings_window
        self.page = None
        self.stack = None
        self.header_widget = None
        self.installed_view = None
        self.browse_page = None
        self.group = None
        self.problems_group = None
        self._rows = []
        self._problem_rows = []
        self._view_buttons = {}
        self._count_badge = None
        self._browse_loaded = False
        self.store = get_store()

    # -- the page ------------------------------------------------------------- #
    def build_page(self):
        if self.page is not None:
            return self.page
        self.stack = Gtk.Stack()
        self.stack.set_vexpand(True)
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(180)
        self.installed_view = self._build_installed_view()
        self.stack.add_named(self.installed_view, self.PAGE_INSTALLED)
        self.browse_page = ExtensionStorePage(
            self.parent_window, self.settings_window, auto_refresh=False)
        self.stack.add_named(self.browse_page.build_page(), self.PAGE_BROWSE)
        self.stack.set_visible_child_name(self.PAGE_INSTALLED)
        self.stack.connect(
            "notify::visible-child-name", lambda *_: self._sync_view())
        self.header_widget = self._build_view_switcher()
        self.page = self.stack
        self._sync_view()
        return self.page

    def _build_installed_view(self):
        page = Adw.PreferencesPage()
        self.group = Adw.PreferencesGroup()
        self.group.set_title("Installed Extensions")
        self.group.set_description(
            "An extension adds custom actions to the Add Action list. It is "
            "a .isy file whose actions are built from ordinary "
            "actions, so it can only do what you can see in them. Actions "
            "that run code are marked.")
        page.add(self.group)
        self.problems_group = Adw.PreferencesGroup()
        self.problems_group.set_title("Could Not Load")
        self.problems_group.set_description(
            "These files are in the extensions folder but were not loaded.")
        page.add(self.problems_group)
        self.refresh()
        return page

    def _build_view_switcher(self):
        switcher = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        switcher.add_css_class("view-switcher")
        switcher.set_halign(Gtk.Align.CENTER)
        switcher.set_valign(Gtk.Align.CENTER)

        installed = Gtk.ToggleButton()
        installed.add_css_class("flat")
        installed.set_tooltip_text("Installed extensions")
        installed.set_child(self._installed_button_content())
        installed.connect(
            "toggled",
            lambda button: self._on_view_toggled(
                button, self.PAGE_INSTALLED))

        browse = Gtk.ToggleButton()
        browse.add_css_class("flat")
        browse.set_tooltip_text("Browse the extension catalog")
        browse.set_child(self._button_content(Icon.BROWSER, "Browse"))
        browse.connect(
            "toggled",
            lambda button: self._on_view_toggled(button, self.PAGE_BROWSE))

        browse.set_group(installed)
        installed.set_active(True)
        switcher.append(installed)
        switcher.append(browse)
        self._view_buttons = {
            self.PAGE_INSTALLED: installed,
            self.PAGE_BROWSE: browse,
        }
        return switcher

    def _button_content(self, icon_name, label):
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        box.append(Gtk.Image.new_from_icon_name(icon_name))
        box.append(Gtk.Label(label=label))
        return box

    def _installed_button_content(self):
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        overlay = Gtk.Overlay()
        icon = Gtk.Image.new_from_icon_name(Icon.EXTENSIONS)
        overlay.set_child(icon)
        badge = Gtk.Label()
        badge.add_css_class("count-badge")
        badge.set_halign(Gtk.Align.START)
        badge.set_valign(Gtk.Align.START)
        overlay.add_overlay(badge)
        self._count_badge = badge
        box.append(overlay)
        box.append(Gtk.Label(label="Installed"))
        self._sync_count_badge()
        return box

    def _sync_count_badge(self):
        if self._count_badge is None:
            return
        count = len(self.store.listed())
        self._count_badge.set_label(str(count))
        self._count_badge.set_visible(count > 0)

    def _on_view_toggled(self, button, name):
        if not button.get_active():
            return
        if self.stack is not None:
            self.stack.set_visible_child_name(name)
        self._sync_view()

    def _sync_view(self):
        name = (self.stack.get_visible_child_name()
                if self.stack is not None else self.PAGE_INSTALLED)
        installed = name == self.PAGE_INSTALLED
        bar = getattr(self, "_bottom_bar", None)
        if bar is not None:
            bar.set_visible(installed)
        if not installed and not self._browse_loaded:
            self._browse_loaded = True
            if self.browse_page is not None:
                self.browse_page.refresh()

    def build_bottom_bar(self):
        existing = getattr(self, "_bottom_bar", None)
        if existing is not None:
            return existing
        add = Gtk.Button(label="Add Extension…")
        add.add_css_class("suggested-action")
        add.add_css_class("pill")
        add.add_css_class("large-pill-btn")
        add.set_tooltip_text("Install an extension from a .isy file")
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
        self._sync_view()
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
        self._sync_count_badge()
        self._sync_sensitive()
        self._clear(self.group, self._rows)
        self._clear(self.problems_group, self._problem_rows)
        extensions = self.store.listed()
        if not extensions:
            empty = Adw.ActionRow(
                title="No extensions installed",
                subtitle="Add a .isy extension file to get its actions.")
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
        running = bool(getattr(self.parent_window, "is_running", False))
        enabled.set_sensitive(not running)
        enabled.set_tooltip_text(
            "Stop the run to change extensions" if running
            else "Turn the actions of this extension on or off")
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
        toast_to_parent(self, message)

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
                "Extensions (*.isy)"),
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
        if getattr(self.parent_window, "is_running", False):
            self.refresh()
            return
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
            if not path.lower().endswith(".isy"):
                path += ".isy"
            if self.page.publish(path, *details) is not None:
                self.close()

        file_dialogs.save_file(
            self, "Publish Extension",
            filters=file_dialogs.project_filter("Extensions (*.isy)"),
            initial_name=slug(name) + ".isy", on_picked=picked,
            on_error=lambda exc: self.page._show_error(
                "Could Not Choose a File", str(exc)))
