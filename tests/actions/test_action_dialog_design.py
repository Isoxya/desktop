# -*- coding: utf-8 -*-
"""The action dialogs follow GNOME conventions and keep every function."""

import unittest
from unittest import mock

from tests.support import require_gtk
from isoxya.ui.editor.dialogs.titles import action_title, matches


class TitlesTest(unittest.TestCase):
    def test_identifiers_read_like_words(self):
        self.assertEqual(action_title("Open_URL"), "Open URL")
        self.assertEqual(action_title("Set_Variable"), "Set Variable")
        self.assertEqual(action_title("Wait"), "Wait")
        self.assertEqual(action_title(None), "")

    def test_search_finds_both_spellings_and_descriptions(self):
        self.assertTrue(matches("", "Set_Variable"))
        self.assertTrue(matches("set var", "Set_Variable", "Assign a value"))
        self.assertTrue(matches("set_variable", "Set_Variable"))
        self.assertTrue(matches("assign", "Set_Variable", "Assign a value"))
        self.assertTrue(matches("variable set", "Set_Variable"))
        self.assertFalse(matches("zzz", "Set_Variable", "Assign a value"))


def _parent(**extra):
    from gi.repository import Gtk

    class Parent(Gtk.Window):
        pass

    parent = Parent()
    parent.active_parent_list = []
    parent.actions = parent.active_parent_list
    parent.webdriver_config = {}
    parent.subflows = []
    parent.ai_config = {}
    for key, value in extra.items():
        setattr(parent, key, value)
    return parent


def _widgets(root):
    child = root.get_first_child()
    while child is not None:
        yield child
        yield from _widgets(child)
        child = child.get_next_sibling()


@require_gtk
class ActionDialogDesignTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import gi

        gi.require_version("Adw", "1")
        from gi.repository import Adw

        Adw.init()

    def dialog(self, name, is_new=True, **parent_extra):
        from isoxya.actions.registry import new_action
        from isoxya.ui.editor.dialogs.action_dialog import ActionDialog

        parent = _parent(**parent_extra)
        self.addCleanup(parent.destroy)
        item = new_action(name, parent) if is_new else {"name": name}
        dialog = ActionDialog(parent, item, is_new=is_new)
        self.addCleanup(dialog.destroy)
        return dialog, parent

    def header_buttons(self, dialog):
        from gi.repository import Gtk

        return [w for w in _widgets(dialog)
                if isinstance(w, Gtk.Button) and w.get_label()]

    def test_the_header_holds_cancel_and_the_main_button(self):
        dialog, _parent_window = self.dialog("Wait")
        labels = [b.get_label() for b in self.header_buttons(dialog)]
        self.assertIn("Cancel", labels)
        self.assertIn("Add", labels)
        self.assertTrue(dialog.save_button.has_css_class("suggested-action"))
        # The old pill button and its bottom bar are gone.
        self.assertFalse(dialog.save_button.has_css_class(
            "action-dialog-primary"))
        self.assertIs(dialog.get_default_widget(), dialog.save_button)

    def test_editing_says_apply_instead_of_add(self):
        dialog, _p = self.dialog("Wait", is_new=False)
        self.assertEqual(dialog.save_button.get_label(), "Apply")

    def test_the_title_is_readable_and_the_category_is_the_subtitle(self):
        dialog, _p = self.dialog("Open_URL")
        self.assertEqual(dialog.window_title.get_title(), "Open URL")
        self.assertEqual(dialog.window_title.get_subtitle(), dialog.spec.group)
        self.assertEqual(dialog.get_title(), "Add Open URL")

    def test_the_description_is_plain_text_without_an_accent_label(self):
        from gi.repository import Gtk

        dialog, _p = self.dialog("Wait")
        card = next(
            w for w in _widgets(dialog.content)
            if "action-dialog-description" in w.get_css_classes())
        labels = [w.get_text() for w in _widgets(card)
                  if isinstance(w, Gtk.Label)]
        self.assertEqual(labels, [dialog.spec.summary])

    def test_a_dangerous_action_shows_a_banner_with_a_documentation_button(self):
        from gi.repository import Adw

        dialog, _p = self.dialog("Run_Python_Code")
        self.assertTrue(dialog.spec.danger)
        banners = [w for w in _widgets(dialog) if isinstance(w, Adw.Banner)]
        warning = [b for b in banners if b.get_revealed()
                   and "run code" in b.get_title()]
        self.assertEqual(len(warning), 1)
        self.assertEqual(warning[0].get_button_label(), "Documentation")
        self.assertFalse(dialog.documentation_expander.get_expanded())
        warning[0].emit("button-clicked")
        self.assertTrue(dialog.documentation_expander.get_expanded())

    def test_a_safe_action_has_no_warning(self):
        from gi.repository import Adw

        dialog, _p = self.dialog("Wait")
        banners = [w for w in _widgets(dialog) if isinstance(w, Adw.Banner)
                   and w.get_revealed()]
        self.assertEqual(banners, [])

    def test_saving_runs_the_command_and_closes(self):
        dialog, parent = self.dialog("Wait")
        with mock.patch(
                "isoxya.ui.editor.dialogs.action_dialog.carry_out",
                return_value="") as carry_out:
            closed = []
            dialog.close = lambda: closed.append(1)
            dialog.save_button.emit("clicked")
        line = carry_out.call_args.args[1]
        self.assertTrue(line.startswith("actions\\add\\Wait"))
        self.assertIn("seconds=", line)
        self.assertEqual(closed, [1])

    def test_a_failed_save_shows_the_message_and_keeps_the_dialog(self):
        from isoxya.command_engine.language import CommandError

        dialog, _p = self.dialog("Wait")
        closed = []
        dialog.close = lambda: closed.append(1)
        with mock.patch(
                "isoxya.ui.editor.dialogs.action_dialog.carry_out",
                side_effect=CommandError("Nothing to save.")), \
                mock.patch(
                    "isoxya.ui.editor.dialogs.action_dialog.report_status_error"):
            dialog.save_button.emit("clicked")
        self.assertEqual(closed, [])
        self.assertTrue(dialog.error_banner.get_revealed())
        self.assertEqual(dialog.error_banner.get_title(), "Nothing to save.")
        # Changing a setting clears the message again.
        dialog._on_changed()
        self.assertFalse(dialog.error_banner.get_revealed())

    def test_ctrl_enter_confirms(self):
        from gi.repository import Gtk

        dialog, _p = self.dialog("Wait")
        controllers = [
            c for c in dialog.observe_controllers()
            if isinstance(c, Gtk.ShortcutController)]
        self.assertTrue(controllers)
        with mock.patch.object(dialog, "on_save_clicked") as save:
            shortcuts = controllers[0]
            shortcut = shortcuts.get_item(0)
            self.assertIn("Return", shortcut.get_trigger().to_string())
            shortcut.get_action().activate(
                Gtk.ShortcutActionFlags.EXCLUSIVE, dialog, None)
        save.assert_called_once()

    def test_every_action_still_builds_its_complete_form(self):
        """No setting of any action was lost in the redesign."""
        from isoxya.actions.registry import ACTION_SPECS

        parent = _parent()
        self.addCleanup(parent.destroy)
        for spec in ACTION_SPECS:
            from isoxya.actions.registry import new_action
            from isoxya.ui.editor.dialogs.action_dialog import ActionDialog

            dialog = ActionDialog(
                parent, new_action(spec.name, parent), is_new=True)
            try:
                keys = [param.key for param in spec.params_with_retry]
                self.assertEqual(list(dialog.views), keys, spec.name)
                action = dialog.collect_action()
                for key in keys:
                    self.assertIn(key, action, f"{spec.name}.{key}")
                dialog.command_line()
            finally:
                dialog.destroy()


@require_gtk
class AddActionDialogDesignTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import gi

        gi.require_version("Adw", "1")
        from gi.repository import Adw

        Adw.init()

    def dialog(self):
        from isoxya.ui.editor.dialogs.action_dialogs import AddActionDialog

        parent = _parent()
        self.addCleanup(parent.destroy)
        dialog = AddActionDialog(parent, lambda: None)
        self.addCleanup(dialog.destroy)
        return dialog

    def test_every_catalog_action_is_listed_with_a_readable_title(self):
        from gi.repository import Adw

        dialog = self.dialog()
        total = sum(len(actions) for actions in dialog.catalog.values())
        self.assertEqual(len(dialog._rows), total)
        titles = {row.get_title() for _name, row in dialog._rows}
        self.assertIn("Set Variable", titles)
        self.assertNotIn("Set_Variable", titles)
        categories = [w for w in _widgets(dialog.list_container)
                      if isinstance(w, Adw.ExpanderRow)]
        self.assertEqual(len(categories), len(dialog.catalog))

    def test_categories_start_closed_and_open_while_searching(self):
        dialog = self.dialog()
        self.assertTrue(dialog._categories)
        self.assertFalse(any(c.get_expanded() for c in dialog._categories))
        self.assertIn("actions", dialog._categories[0].get_subtitle())
        dialog.search_entry.set_text("open url")
        dialog.search_entry.emit("activate")
        dialog.populate_catalog_list("open url")
        self.assertTrue(all(c.get_expanded() for c in dialog._categories))
        dialog.populate_catalog_list("")
        self.assertFalse(any(c.get_expanded() for c in dialog._categories))

    def settle(self):
        """Let the search entry report its change, as it does after typing."""
        from gi.repository import GLib

        context = GLib.MainContext.default()
        for _ in range(60):
            while context.pending():
                context.iteration(False)
            GLib.usleep(10000)

    def test_search_matches_names_and_descriptions(self):
        dialog = self.dialog()
        dialog.search_entry.set_text("set var")
        self.settle()
        names = [name for name, _row in dialog._rows]
        self.assertIn("Set_Variable", names)
        self.assertLess(len(names), 10)
        dialog.search_entry.set_text("zzzz nothing")
        self.settle()
        self.assertEqual(dialog._rows, [])
        dialog.search_entry.set_text("")
        self.settle()
        self.assertGreater(len(dialog._rows), 50)

    def test_enter_chooses_the_first_match_even_before_the_list_updates(self):
        dialog = self.dialog()
        chosen = []
        dialog.on_action_chosen = chosen.append
        # No pause between typing and Enter: the entry has not reported the
        # change yet, but Enter must still pick from what was typed.
        dialog.search_entry.set_text("open url")
        dialog.search_entry.emit("activate")
        self.assertEqual(chosen, ["Open_URL"])

    def test_enter_with_nothing_typed_chooses_nothing(self):
        dialog = self.dialog()
        chosen = []
        dialog.on_action_chosen = chosen.append
        dialog.search_entry.emit("activate")
        self.assertEqual(chosen, [])

    def test_enter_with_no_match_does_nothing(self):
        dialog = self.dialog()
        dialog.search_entry.set_text("zzzz nothing")
        chosen = []
        dialog.on_action_chosen = chosen.append
        dialog.search_entry.emit("activate")
        self.assertEqual(chosen, [])

    def test_choosing_a_row_opens_the_editor_for_a_new_action(self):
        dialog = self.dialog()
        opened = []

        class Editor:
            def __init__(self, **kwargs):
                opened.append(kwargs)

            def present(self):
                opened.append("present")

        with mock.patch(
                "isoxya.ui.editor.dialogs.action_dialogs.EditActionDialog",
                Editor), mock.patch(
                "isoxya.ui.editor.dialogs.action_dialogs.restore_host_anchor"):
            dialog.on_action_chosen("Wait")
        self.assertEqual(opened[0]["action_item"]["name"], "Wait")
        self.assertTrue(opened[0]["is_new"])
        self.assertEqual(opened[1], "present")

    def test_the_header_has_a_cancel_button(self):
        from gi.repository import Gtk

        dialog = self.dialog()
        labels = [w.get_label() for w in _widgets(dialog)
                  if isinstance(w, Gtk.Button) and w.get_label()]
        self.assertIn("Cancel", labels)


if __name__ == "__main__":
    unittest.main()
