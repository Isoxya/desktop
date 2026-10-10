# -*- coding: utf-8 -*-
"""Turning key presses into shortcuts, and Escape into "close".

Shortcuts are looked up by the accelerator string the registry stores, so a
key event is first written the same way.  A window that carries shortcuts
gets a :class:`ShortcutController`; a dialog only needs
:func:`close_on_escape`.
"""

import weakref

import gi

gi.require_version("Gtk", "4.0")

from gi.repository import Gdk, Gtk

from webstudio.app import shortcut_registry as registry

_MODIFIER_TOKENS = (
    (Gdk.ModifierType.CONTROL_MASK, "<Control>"),
    (Gdk.ModifierType.ALT_MASK, "<Alt>"),
    (Gdk.ModifierType.SHIFT_MASK, "<Shift>"),
    (Gdk.ModifierType.SUPER_MASK, "<Super>"),
)


def event_accel(keyval, state):
    """The registry's spelling of a key press, or ``None`` for a bare modifier.

    Caps Lock and Num Lock are not part of a shortcut, and a shifted letter is
    the letter with Shift, so ``Ctrl+Shift+R`` always reads the same.
    """
    name = Gdk.keyval_name(Gdk.keyval_to_lower(keyval))
    if not name or registry.is_modifier_key(name):
        return None
    tokens = [token for mask, token in _MODIFIER_TOKENS if state & mask]
    return registry.accel_from_parts(tokens, name)


class ShortcutController:
    """Carries out the registered shortcuts for one window.

    ``handlers`` maps a shortcut id to a function of the window.  A handler
    that returns ``False`` did nothing, so the key goes on to the widgets;
    anything else counts as handled.  ``ids`` limits the window to some of
    the shortcuts.
    """

    def __init__(self, window, handlers, ids=None):
        self._window = weakref.ref(window)
        self.handlers = dict(handlers)
        self.ids = None if ids is None else frozenset(ids)
        # Global shortcuts come first, even when a text field has the focus.
        capture = Gtk.EventControllerKey.new()
        capture.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        capture.connect("key-pressed", self._on_key, registry.GLOBAL)
        window.add_controller(capture)
        # Editing shortcuts only see keys that no widget used.
        bubble = Gtk.EventControllerKey.new()
        bubble.connect("key-pressed", self._on_key, registry.EDITOR)
        window.add_controller(bubble)

    def shortcut_for(self, keyval, state, scope):
        accel = event_accel(keyval, state)
        if accel is None:
            return None
        shortcut_id = registry.lookup(scope).get(accel)
        if shortcut_id is None or shortcut_id not in self.handlers:
            return None
        if self.ids is not None and shortcut_id not in self.ids:
            return None
        return shortcut_id

    def _on_key(self, _controller, keyval, _keycode, state, scope):
        window = self._window()
        if window is None:
            return False
        shortcut_id = self.shortcut_for(keyval, state, scope)
        if shortcut_id is None:
            return False
        try:
            handled = self.handlers[shortcut_id](window)
        except Exception as exc:
            print(f"Shortcut {shortcut_id} failed: {exc}")
            return False
        return handled is not False


def close_on_escape(window, guard=None):
    """Make Escape close ``window``, the way GNOME dialogs behave.

    The key is taken only after the widgets inside had their turn, so an
    open drop-down or a search field still handles its own Escape first.
    ``guard`` may return ``False`` to keep the window open for now, for
    example while a tour is showing.
    """
    controller = Gtk.EventControllerKey.new()

    def on_key(_controller, keyval, _keycode, state):
        if keyval != Gdk.KEY_Escape:
            return False
        if state & Gtk.accelerator_get_default_mod_mask():
            return False
        if guard is not None and not guard():
            return False
        window.close()
        return True

    controller.connect("key-pressed", on_key)
    window.add_controller(controller)
    return controller
