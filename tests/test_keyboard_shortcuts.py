# -*- coding: utf-8 -*-
"""Key events become shortcuts, shortcuts do their job, Esc closes dialogs."""

import copy
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.support import require_gtk


class _StoredSettings:
    """Keep the user's shortcut choices in memory for one test."""

    def setUp(self):
        from webstudio.app import shortcut_registry

        self.registry = shortcut_registry
        self.data = {}

        def read():
            return copy.deepcopy(self.data)

        def write(value):
            self.data = copy.deepcopy(value)
            return True

        for name, side in (("read_app_settings", read),
                           ("write_app_settings", write)):
            patcher = mock.patch.object(
                shortcut_registry, name, side_effect=side)
            patcher.start()
            self.addCleanup(patcher.stop)
        shortcut_registry.reload()
        self.addCleanup(shortcut_registry.reload)


@require_gtk
class EventAccelTest(unittest.TestCase):
    def test_key_events_are_written_like_registry_accelerators(self):
        from gi.repository import Gdk

        from webstudio.ui.key_handling import event_accel

        ctrl = Gdk.ModifierType.CONTROL_MASK
        shift = Gdk.ModifierType.SHIFT_MASK
        alt = Gdk.ModifierType.ALT_MASK
        self.assertEqual(event_accel(Gdk.KEY_k, ctrl), "<Control>k")
        self.assertEqual(event_accel(Gdk.KEY_K, ctrl | shift),
                         "<Control><Shift>k")
        self.assertEqual(event_accel(Gdk.KEY_F5, 0), "F5")
        self.assertEqual(event_accel(Gdk.KEY_F5, shift), "<Shift>F5")
        self.assertEqual(event_accel(Gdk.KEY_1, alt), "<Alt>1")
        self.assertEqual(event_accel(Gdk.KEY_comma, ctrl), "<Control>comma")
        # Caps Lock and Num Lock are not part of a shortcut.
        self.assertEqual(
            event_accel(Gdk.KEY_k, ctrl | Gdk.ModifierType.LOCK_MASK),
            "<Control>k")

    def test_a_bare_modifier_is_not_a_shortcut(self):
        from gi.repository import Gdk

        from webstudio.ui.key_handling import event_accel

        self.assertIsNone(event_accel(Gdk.KEY_Control_L, 0))
        self.assertIsNone(event_accel(Gdk.KEY_Shift_L, 0))


@require_gtk
class ShortcutControllerTest(_StoredSettings, unittest.TestCase):
    def controller(self, handlers, ids=None):
        from gi.repository import Gtk

        from webstudio.ui.key_handling import ShortcutController

        window = Gtk.Window()
        self.addCleanup(window.destroy)
        return window, ShortcutController(window, handlers, ids)

    def press(self, controller, key, state, scope):
        return controller._on_key(None, key, 0, state, scope)

    def test_a_global_shortcut_runs_its_handler(self):
        from gi.repository import Gdk

        calls = []
        window, controller = self.controller(
            {"command_palette": lambda w: calls.append(w)})
        handled = self.press(controller, Gdk.KEY_k,
                             Gdk.ModifierType.CONTROL_MASK, "global")
        self.assertTrue(handled)
        self.assertEqual(calls, [window])

    def test_editing_shortcuts_wait_for_the_bubble_phase(self):
        from gi.repository import Gdk

        calls = []
        _window, controller = self.controller(
            {"undo": lambda w: calls.append("undo")})
        ctrl = Gdk.ModifierType.CONTROL_MASK
        # A text field has not taken Ctrl+Z in the capture phase.
        self.assertFalse(self.press(controller, Gdk.KEY_z, ctrl, "global"))
        self.assertEqual(calls, [])
        self.assertTrue(self.press(controller, Gdk.KEY_z, ctrl, "editor"))
        self.assertEqual(calls, ["undo"])

    def test_a_handler_that_did_nothing_lets_the_key_through(self):
        from gi.repository import Gdk

        _window, controller = self.controller({"undo": lambda w: False})
        self.assertFalse(self.press(
            controller, Gdk.KEY_z, Gdk.ModifierType.CONTROL_MASK, "editor"))

    def test_other_keys_and_unhandled_shortcuts_are_ignored(self):
        from gi.repository import Gdk

        _window, controller = self.controller(
            {"command_palette": lambda w: True})
        ctrl = Gdk.ModifierType.CONTROL_MASK
        self.assertFalse(self.press(controller, Gdk.KEY_q, ctrl, "global"))
        self.assertFalse(self.press(controller, Gdk.KEY_k, 0, "global"))
        # Ctrl+S is a registered shortcut, but this window carries no handler.
        self.assertFalse(self.press(controller, Gdk.KEY_s, ctrl, "global"))

    def test_a_window_can_carry_only_some_shortcuts(self):
        from gi.repository import Gdk

        calls = []
        _window, controller = self.controller(
            {"open_settings": lambda w: calls.append("s"),
             "command_palette": lambda w: calls.append("p")},
            ids={"open_settings"})
        ctrl = Gdk.ModifierType.CONTROL_MASK
        self.assertTrue(self.press(controller, Gdk.KEY_comma, ctrl, "global"))
        self.assertFalse(self.press(controller, Gdk.KEY_k, ctrl, "global"))
        self.assertEqual(calls, ["s"])

    def test_a_changed_shortcut_takes_effect_at_once(self):
        from gi.repository import Gdk

        calls = []
        _window, controller = self.controller(
            {"run": lambda w: calls.append("run")})
        self.registry.assign("run", ["<Control>Return"])
        self.assertFalse(self.press(controller, Gdk.KEY_F5, 0, "global"))
        self.assertTrue(self.press(
            controller, Gdk.KEY_Return, Gdk.ModifierType.CONTROL_MASK,
            "global"))
        self.assertEqual(calls, ["run"])

    def test_a_failing_handler_does_not_break_the_window(self):
        from gi.repository import Gdk

        def boom(_window):
            raise RuntimeError("broken")

        _window, controller = self.controller({"undo": boom})
        with mock.patch("builtins.print"):
            self.assertFalse(self.press(
                controller, Gdk.KEY_z, Gdk.ModifierType.CONTROL_MASK,
                "editor"))


@require_gtk
class EscapeTest(unittest.TestCase):
    def test_escape_closes_the_window_and_other_keys_do_not(self):
        from gi.repository import Gdk, Gtk

        from webstudio.ui.key_handling import close_on_escape

        window = Gtk.Window()
        window.present()
        self.addCleanup(window.destroy)
        closed = []
        window.connect("close-request", lambda _w: closed.append(1) or True)
        controller = close_on_escape(window)
        self.assertFalse(
            controller.emit("key-pressed", Gdk.KEY_a, 0, Gdk.ModifierType(0)))
        self.assertEqual(closed, [])
        self.assertFalse(controller.emit(
            "key-pressed", Gdk.KEY_Escape, 0, Gdk.ModifierType.CONTROL_MASK))
        self.assertEqual(closed, [])
        self.assertTrue(controller.emit(
            "key-pressed", Gdk.KEY_Escape, 0, Gdk.ModifierType(0)))
        self.assertEqual(closed, [1])

    def test_a_guard_can_keep_the_window_open(self):
        from gi.repository import Gdk, Gtk

        from webstudio.ui.key_handling import close_on_escape

        window = Gtk.Window()
        window.present()
        self.addCleanup(window.destroy)
        closed = []
        window.connect("close-request", lambda _w: closed.append(1) or True)
        state = {"busy": True}
        controller = close_on_escape(window, guard=lambda: not state["busy"])
        self.assertFalse(controller.emit(
            "key-pressed", Gdk.KEY_Escape, 0, Gdk.ModifierType(0)))
        self.assertEqual(closed, [])
        state["busy"] = False
        self.assertTrue(controller.emit(
            "key-pressed", Gdk.KEY_Escape, 0, Gdk.ModifierType(0)))
        self.assertEqual(closed, [1])


class ShortcutActionsTest(unittest.TestCase):
    """The handlers do the right thing on a stand-in window."""

    def window(self, **extra):
        calls = []
        values = dict(
            calls=calls, is_running=False, run_complete=False,
            run_failed_pending=False, debug_paused_path=None,
            last_focused_action=None, active_parent_list=None, actions=[],
            run_edit_command=lambda line, context=None: calls.append(
                ("command", line, context)),
            on_play_stop_clicked=lambda b: calls.append("play_stop"),
            on_play_again_clicked=lambda b: calls.append("play_again"),
            _debug_step=lambda mode: calls.append(("step", mode)),
            show_center_view=lambda name: calls.append(("view", name)),
            open_settings_window=lambda *a: calls.append(("settings", a)),
        )
        values.update(extra)
        return SimpleNamespace(**values)

    def actions(self):
        from webstudio.ui.shell import shortcut_actions

        return shortcut_actions

    def test_every_registered_shortcut_has_a_handler(self):
        from webstudio.app import shortcut_registry

        handlers = self.actions().HANDLERS
        self.assertEqual(
            sorted(handlers),
            sorted(shortcut.id for shortcut in shortcut_registry.SHORTCUTS))

    def test_run_starts_continues_or_restarts(self):
        run = self.actions().run
        window = self.window()
        self.assertTrue(run(window))
        self.assertEqual(window.calls, ["play_stop"])
        paused = self.window(is_running=True, debug_paused_path="0")
        self.assertTrue(run(paused))
        self.assertEqual(paused.calls, [("step", "continue")])
        running = self.window(is_running=True)
        self.assertFalse(run(running))
        self.assertEqual(running.calls, [])
        done = self.window(run_complete=True)
        run(done)
        self.assertEqual(done.calls, ["play_again"])

    def test_stop_only_acts_while_running(self):
        stop = self.actions().stop
        idle = self.window()
        self.assertFalse(stop(idle))
        self.assertEqual(idle.calls, [])
        running = self.window(is_running=True)
        self.assertTrue(stop(running))
        self.assertEqual(running.calls, ["play_stop"])

    def test_debug_steps_need_a_paused_run(self):
        handlers = self.actions().HANDLERS
        idle = self.window()
        self.assertFalse(handlers["debug_over"](idle))
        paused = self.window(is_running=True, debug_paused_path="1")
        self.assertTrue(handlers["debug_into"](paused))
        self.assertTrue(handlers["debug_out"](paused))
        self.assertEqual(paused.calls, [("step", "into"), ("step", "out")])

    def test_editing_shortcuts_do_nothing_during_a_run(self):
        handlers = self.actions().HANDLERS
        running = self.window(is_running=True)
        for name in ("undo", "redo", "copy_action", "paste_action",
                     "add_action", "delete_action"):
            self.assertFalse(handlers[name](running), name)
        self.assertEqual(running.calls, [])

    def test_undo_redo_save_and_copy_paste_use_edit_commands(self):
        handlers = self.actions().HANDLERS
        action = {"id": "a1"}
        window = self.window(last_focused_action=action)
        handlers["undo"](window)
        handlers["redo"](window)
        handlers["save"](window)
        handlers["copy_action"](window)
        handlers["paste_action"](window)
        lines = [call[1] for call in window.calls]
        self.assertEqual(lines[:3], ["edit\\undo", "edit\\redo", "edit\\save"])
        self.assertIn("a1", lines[3])
        self.assertEqual(lines[4], "edit\\paste")
        self.assertEqual(window.calls[4][2], {"target_list": window.actions})

    def test_delete_removes_the_focused_action(self):
        handlers = self.actions().HANDLERS
        action = {"id": "a1"}
        removed = []
        window = self.window(
            last_focused_action=action,
            _find_action_location=lambda a: ([action], 0, None, 0),
            delete_action=lambda lst, a: removed.append((lst, a)))
        self.assertTrue(handlers["delete_action"](window))
        self.assertEqual(removed, [([action], action)])
        none = self.window()
        self.assertFalse(handlers["delete_action"](none))

    def test_settings_shortcut_opens_then_closes(self):
        open_settings = self.actions().open_settings
        window = self.window()
        open_settings(window)
        self.assertEqual(window.calls, [("settings", ())])
        closed = []
        showing = SimpleNamespace(
            get_visible=lambda: True, close=lambda: closed.append(1))
        window = self.window(_settings_window=showing)
        open_settings(window)
        self.assertEqual(closed, [1])
        self.assertEqual(window.calls, [])

    def test_view_shortcuts_switch_views(self):
        handlers = self.actions().HANDLERS
        window = self.window()
        handlers["view_configure"](window)
        handlers["view_edit"](window)
        handlers["view_prompt"](window)
        self.assertEqual(
            window.calls,
            [("view", "configure"), ("view", "actions"), ("view", "ai")])

    def test_focus_prompt_shows_the_view_and_focuses_the_field(self):
        focused = []
        field = SimpleNamespace(grab_focus=lambda: focused.append(1))
        window = self.window(ai_input=field)
        self.assertTrue(self.actions().focus_prompt(window))
        self.assertEqual(window.calls, [("view", "ai")])
        self.assertEqual(focused, [1])

    def test_panel_record_and_journal_shortcuts_press_their_buttons(self):
        handlers = self.actions().HANDLERS
        calls = []
        button = object()
        window = self.window(
            record_btn=button, expand_journal_btn=button, history_btn=button,
            on_record_clicked=lambda b: calls.append(("record", b)),
            on_expand_journal_clicked=lambda b: calls.append(("journal", b)),
            on_command_history_clicked=lambda b: calls.append(("history", b)),
            on_toggle_var_sidebar=lambda b: calls.append("library"),
            on_toggle_browser_sidebar=lambda b: calls.append("browser"))
        for name in ("record", "toggle_journal", "toggle_history",
                     "toggle_library", "toggle_browser"):
            self.assertTrue(handlers[name](window), name)
        self.assertEqual(
            calls, [("record", button), ("journal", button),
                    ("history", button), "library", "browser"])
        bare = self.window()
        for name in ("record", "toggle_journal", "toggle_history"):
            self.assertFalse(handlers[name](bare), name)


@require_gtk
class TooltipTest(_StoredSettings, unittest.TestCase):
    def test_tooltips_name_the_current_key_and_follow_changes(self):
        from gi.repository import Gtk

        from webstudio.ui.shell import shortcut_actions

        class Window:
            pass

        button = Gtk.Button()
        window = Window()
        window.search_btn = button
        shortcut_actions.watch_tooltips(window)
        self.assertEqual(button.get_tooltip_text(),
                         "Search Commands (Ctrl + K)")
        self.registry.assign("command_palette", ["<Control>p"])
        self.assertEqual(button.get_tooltip_text(),
                         "Search Commands (Ctrl + P)")
        self.registry.assign("command_palette", [])
        self.assertEqual(button.get_tooltip_text(), "Search Commands")


@require_gtk
class ShortcutsPageTest(_StoredSettings, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import gi

        gi.require_version("Adw", "1")
        from gi.repository import Adw

        Adw.init()

    def page(self):
        from webstudio.settings.ui.pages.shortcuts import (
            KeyboardShortcutsDialog,
        )

        dialog = KeyboardShortcutsDialog(None)
        self.addCleanup(dialog.destroy)
        dialog.build_page()
        return dialog

    def label_text(self, dialog, shortcut_id):
        holder, _reset = dialog._rows[shortcut_id]
        child = holder.get_first_child()
        if hasattr(child, "get_accelerator"):
            return child.get_accelerator()
        return child.get_label()

    def test_every_shortcut_has_a_row_with_its_keys(self):
        dialog = self.page()
        self.assertEqual(set(dialog._rows),
                         {s.id for s in self.registry.SHORTCUTS})
        self.assertEqual(self.label_text(dialog, "command_palette"),
                         "<Control>k")
        self.assertEqual(self.label_text(dialog, "redo"),
                         "<Control>y <Control><Shift>z")

    def test_a_change_is_shown_with_a_reset_button(self):
        dialog = self.page()
        _holder, reset = dialog._rows["run"]
        self.assertFalse(reset.get_visible())
        self.registry.assign("run", ["<Control>Return"])
        self.assertEqual(self.label_text(dialog, "run"), "<Control>Return")
        self.assertTrue(reset.get_visible())
        reset.emit("clicked")
        self.assertEqual(self.label_text(dialog, "run"), "F5")
        self.assertFalse(reset.get_visible())

    def test_a_removed_key_reads_not_set(self):
        dialog = self.page()
        self.registry.assign("record", [])
        self.assertEqual(self.label_text(dialog, "record"), "Not set")

    def capture(self, shortcut_id):
        from webstudio.settings.ui.pages.shortcuts import (
            ShortcutCaptureDialog,
        )

        changed = []
        dialog = ShortcutCaptureDialog(
            self.registry.BY_ID[shortcut_id],
            on_changed=lambda: changed.append(1))
        return dialog, changed

    def test_pressing_keys_in_the_capture_dialog_sets_the_shortcut(self):
        from gi.repository import Gdk

        dialog, changed = self.capture("run")
        self.assertTrue(dialog._on_key(
            None, Gdk.KEY_F6, 0, Gdk.ModifierType(0)))
        self.assertEqual(self.registry.accels_for("run"), ("F6",))
        self.assertEqual(changed, [1])

    def test_a_bare_modifier_waits_and_a_plain_letter_is_refused(self):
        from gi.repository import Gdk

        dialog, changed = self.capture("run")
        dialog._on_key(None, Gdk.KEY_Control_L, 0, Gdk.ModifierType(0))
        self.assertEqual(self.registry.accels_for("run"), ("F5",))
        dialog._on_key(None, Gdk.KEY_a, 0, Gdk.ModifierType(0))
        self.assertEqual(self.registry.accels_for("run"), ("F5",))
        self.assertTrue(dialog.message.get_visible())
        self.assertEqual(changed, [])

    def test_a_clash_asks_before_replacing(self):
        from gi.repository import Gdk

        dialog, changed = self.capture("record")
        dialog._on_key(None, Gdk.KEY_k, 0, Gdk.ModifierType.CONTROL_MASK)
        self.assertEqual(self.registry.accels_for("record"),
                         ("<Control><Shift>r",))
        self.assertTrue(dialog.replace_btn.get_visible())
        self.assertIn("Command palette", dialog.message.get_label())
        dialog.replace_btn.emit("clicked")
        self.assertEqual(self.registry.accels_for("record"), ("<Control>k",))
        self.assertEqual(self.registry.accels_for("command_palette"), ())
        self.assertEqual(changed, [1])

    def test_backspace_removes_the_keys_and_escape_changes_nothing(self):
        from gi.repository import Gdk

        dialog, _changed = self.capture("run")
        dialog._on_key(None, Gdk.KEY_Escape, 0, Gdk.ModifierType(0))
        self.assertEqual(self.registry.accels_for("run"), ("F5",))
        dialog, _changed = self.capture("run")
        dialog._on_key(None, Gdk.KEY_BackSpace, 0, Gdk.ModifierType(0))
        self.assertEqual(self.registry.accels_for("run"), ())

    def test_restore_defaults_resets_everything(self):
        self.registry.assign("run", ["<Control>Return"])
        self.registry.assign("undo", ["<Control>u"])
        self.registry.reset_all()
        self.assertEqual(self.registry.accels_for("run"), ("F5",))
        self.assertEqual(self.registry.accels_for("undo"), ("<Control>z",))


if __name__ == "__main__":
    unittest.main()
