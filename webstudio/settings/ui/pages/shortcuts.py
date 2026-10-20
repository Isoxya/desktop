# -*- coding: utf-8 -*-
"""Keyboard shortcuts settings page: every shortcut can be changed here."""

import weakref

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gtk

from webstudio.app import shortcut_registry as registry
from webstudio.ui.key_handling import close_on_escape, event_accel

from webstudio.ui.icons import Icon


def _shortcut_label(accels):
    """The keys of a shortcut as drawn keycaps, or a quiet "Not set"."""
    if not accels:
        label = Gtk.Label(label="Not set")
        label.add_css_class("dim-label")
        return label
    widget = Gtk.ShortcutLabel(accelerator=" ".join(accels))
    widget.set_valign(Gtk.Align.CENTER)
    return widget


class ShortcutCaptureDialog(Adw.Dialog):
    """Waits for a key combination and gives it to one shortcut.

    Esc cancels, Backspace removes the keys, and a combination another
    shortcut uses is only taken after the user agrees to replace it.
    """

    def __init__(self, shortcut, on_changed=None):
        super().__init__()
        self.shortcut = shortcut
        self.on_changed = on_changed
        self._pending = None
        self.set_title("Set Shortcut")
        self.set_content_width(420)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.set_margin_top(20)
        box.set_margin_bottom(20)
        box.set_margin_start(24)
        box.set_margin_end(24)

        heading = Gtk.Label(label=shortcut.title)
        heading.add_css_class("title-3")
        heading.set_wrap(True)
        box.append(heading)

        prompt = Gtk.Label(label="Press the keys you want to use.")
        prompt.add_css_class("dim-label")
        box.append(prompt)

        self.current = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        self.current.set_halign(Gtk.Align.CENTER)
        self.current.set_size_request(-1, 40)
        box.append(self.current)
        self._show_current(registry.accels_for(shortcut.id))

        self.message = Gtk.Label()
        self.message.set_wrap(True)
        self.message.set_justify(Gtk.Justification.CENTER)
        self.message.add_css_class("error")
        self.message.set_visible(False)
        box.append(self.message)

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        buttons.set_halign(Gtk.Align.CENTER)
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda *_args: self.close())
        buttons.append(cancel)
        clear = Gtk.Button(label="Remove Keys")
        clear.set_tooltip_text("Leave this shortcut without a key (Backspace)")
        clear.connect("clicked", lambda *_args: self._apply([]))
        buttons.append(clear)
        restore = Gtk.Button(label="Default")
        restore.set_tooltip_text("Go back to the standard key")
        restore.connect("clicked", lambda *_args: self._restore_default())
        buttons.append(restore)
        self.replace_btn = Gtk.Button(label="Replace")
        self.replace_btn.add_css_class("destructive-action")
        self.replace_btn.set_visible(False)
        self.replace_btn.connect("clicked", lambda *_args: self._replace())
        buttons.append(self.replace_btn)
        box.append(buttons)

        self.set_child(box)
        # Capture phase: the combination must reach this dialog before any
        # button inside it can react to Enter or Space.
        keys = Gtk.EventControllerKey.new()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key)
        self.add_controller(keys)

    def _show_current(self, accels):
        child = self.current.get_first_child()
        while child is not None:
            following = child.get_next_sibling()
            self.current.remove(child)
            child = following
        self.current.append(_shortcut_label(accels))

    def _problem(self, text, replace=False):
        self.message.set_label(text)
        self.message.set_visible(bool(text))
        self.replace_btn.set_visible(replace)

    def _on_key(self, _controller, keyval, _keycode, state):
        mask = Gtk.accelerator_get_default_mod_mask()
        bare = not (state & mask)
        if keyval == Gdk.KEY_Escape and bare:
            self.close()
            return True
        if keyval in (Gdk.KEY_BackSpace, Gdk.KEY_KP_Delete) and bare:
            self._apply([])
            return True
        accel = event_accel(keyval, state)
        if accel is None:
            return True
        problem = registry.accel_problem(accel)
        if problem:
            self._pending = None
            self._problem(problem)
            return True
        clashes = registry.conflicts(accel, exclude=self.shortcut.id)
        self._show_current([accel])
        if clashes:
            names = ", ".join(registry.BY_ID[other].title for other in clashes)
            self._pending = accel
            self._problem(
                f"{registry.accel_label(accel)} is already used by {names}. "
                "Replace it?", replace=True)
            return True
        self._apply([accel])
        return True

    def _replace(self):
        if self._pending:
            self._apply([self._pending], replace=True)

    def _restore_default(self):
        self._apply(
            [registry.normalize_accel(a) for a in self.shortcut.accels],
            replace=True)

    def _apply(self, accels, replace=False):
        try:
            registry.assign(
                self.shortcut.id, accels, replace_conflicts=replace)
        except registry.ShortcutError as exc:
            self._problem(str(exc))
            return
        if callable(self.on_changed):
            self.on_changed()
        self.close()


class KeyboardShortcutsDialog(Adw.Window):
    def __init__(self, parent):
        super().__init__(transient_for=parent, modal=True)
        close_on_escape(self)
        self.set_default_size(560, 640)
        self.set_title("Keyboard Shortcuts")

        toolbar_view = Adw.ToolbarView()
        self.set_content(toolbar_view)

        header_bar = Adw.HeaderBar()
        toolbar_view.add_top_bar(header_bar)

        toolbar_view.set_content(self.build_page())

    def build_page(self):
        """The shortcuts list, reusable by the Settings window."""
        page = Adw.PreferencesPage()
        self._rows = {}

        intro = Adw.PreferencesGroup()
        intro.set_title("Keyboard Shortcuts")
        intro.set_description(
            "Choose a row to press a new key combination for it. A shortcut "
            "marked as working everywhere also works while you type in a "
            "text field.")
        restore_row = Adw.ActionRow(
            title="Restore Default Shortcuts",
            subtitle="Every shortcut goes back to its standard keys.")
        restore = Gtk.Button(label="Restore")
        restore.set_valign(Gtk.Align.CENTER)
        restore.connect("clicked", lambda *_args: registry.reset_all())
        restore_row.add_suffix(restore)
        intro.add(restore_row)
        page.add(intro)

        for group_name in registry.GROUPS:
            group = Adw.PreferencesGroup()
            group.set_title(group_name)
            for shortcut in registry.SHORTCUTS:
                if shortcut.group == group_name:
                    group.add(self._build_row(page, shortcut))
            page.add(group)

        always = Adw.PreferencesGroup()
        always.set_title("Always Available")
        close_row = Adw.ActionRow(
            title="Close the open dialog, popup or palette")
        close_row.add_suffix(Gtk.ShortcutLabel(accelerator="Escape"))
        always.add(close_row)
        page.add(always)

        # Keep the page current when a shortcut is changed from anywhere.
        reference = weakref.ref(self)

        def changed():
            dialog = reference()
            if dialog is None:
                return False
            return dialog._refresh_rows()

        registry.add_listener(changed)
        return page

    def _build_row(self, page, shortcut):
        row = Adw.ActionRow(title=shortcut.title)
        if shortcut.description:
            row.set_subtitle(shortcut.description)
        row.set_activatable(True)
        row.set_tooltip_text("Choose to set a new key combination")
        holder = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        holder.set_valign(Gtk.Align.CENTER)
        row.add_suffix(holder)
        reset = Gtk.Button(icon_name=Icon.UNDO)
        reset.add_css_class("flat")
        reset.set_valign(Gtk.Align.CENTER)
        reset.set_tooltip_text("Reset to the standard keys")
        reset.connect(
            "clicked", lambda *_args: registry.reset(shortcut.id))
        row.add_suffix(reset)
        row.connect(
            "activated", lambda *_args: self._capture(row, shortcut))
        self._rows[shortcut.id] = (holder, reset)
        self._fill_row(shortcut.id)
        return row

    def _fill_row(self, shortcut_id):
        holder, reset = self._rows[shortcut_id]
        child = holder.get_first_child()
        while child is not None:
            following = child.get_next_sibling()
            holder.remove(child)
            child = following
        holder.append(_shortcut_label(registry.accels_for(shortcut_id)))
        reset.set_visible(registry.is_customized(shortcut_id))

    def _refresh_rows(self):
        for shortcut_id in list(self._rows):
            try:
                self._fill_row(shortcut_id)
            except Exception:
                return False
        return True

    def _capture(self, row, shortcut):
        ShortcutCaptureDialog(shortcut).present(row)
