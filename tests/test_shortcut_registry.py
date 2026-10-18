# -*- coding: utf-8 -*-
"""The shortcut list, its accelerator spelling and the user's changes."""

import copy
import unittest
from unittest import mock

from webstudio.app import shortcut_registry as registry


class AcceleratorTest(unittest.TestCase):
    def test_spellings_normalize_to_one_form(self):
        for text in ("<Ctrl>k", "<Control>K", "<Primary>k", " <control>k "):
            self.assertEqual(registry.normalize_accel(text), "<Control>k")
        self.assertEqual(registry.normalize_accel("<Shift><Control>r"),
                         "<Control><Shift>r")
        self.assertEqual(registry.normalize_accel("<Alt><Shift><Control>F5"),
                         "<Control><Alt><Shift>F5")
        self.assertEqual(registry.normalize_accel("F5"), "F5")

    def test_nonsense_is_refused(self):
        for text in ("", "<Ctrl>", "<Bogus>k", "<Control", "a<b", None):
            self.assertIsNone(registry.normalize_accel(text), text)

    def test_plain_typing_keys_cannot_be_shortcuts(self):
        for accel in ("k", "<Shift>k", "space", "<Shift>comma", "7"):
            self.assertIsNotNone(registry.accel_problem(accel), accel)
        for accel in ("<Control>k", "<Alt>1", "F5", "<Shift>F5", "Delete",
                      "<Control>comma", "<Super>space"):
            self.assertIsNone(registry.accel_problem(accel), accel)

    def test_escape_and_modifier_keys_are_reserved(self):
        self.assertIn("Esc", registry.accel_problem("Escape"))
        self.assertIsNotNone(registry.accel_problem("<Control>Escape"))
        self.assertIsNotNone(registry.accel_problem("<Control>Shift_L"))

    def test_labels_read_like_the_keyboard(self):
        self.assertEqual(registry.accel_label("<Control><Shift>r"),
                         "Ctrl + Shift + R")
        self.assertEqual(registry.accel_label("<Control>comma"), "Ctrl + ,")
        self.assertEqual(registry.accel_label("F5"), "F5")
        self.assertEqual(registry.accels_label(()), "Not set")
        self.assertEqual(
            registry.accels_label(("<Control>y", "<Control><Shift>z")),
            "Ctrl + Y  ·  Ctrl + Shift + Z")


class DefaultsTest(unittest.TestCase):
    def test_ids_are_unique_and_groups_known(self):
        ids = [shortcut.id for shortcut in registry.SHORTCUTS]
        self.assertEqual(len(ids), len(set(ids)))
        for shortcut in registry.SHORTCUTS:
            self.assertIn(shortcut.group, registry.GROUPS)
            self.assertIn(shortcut.scope, (registry.GLOBAL, registry.EDITOR))
            self.assertTrue(shortcut.title)

    def test_every_default_is_valid_and_no_two_collide(self):
        seen = {}
        for shortcut in registry.SHORTCUTS:
            for accel in shortcut.accels:
                normal = registry.normalize_accel(accel)
                self.assertIsNotNone(normal, (shortcut.id, accel))
                self.assertIsNone(
                    registry.accel_problem(normal), (shortcut.id, accel))
                self.assertNotIn(
                    normal, seen,
                    f"{shortcut.id} and {seen.get(normal)} share {normal}")
                seen[normal] = shortcut.id

    def test_the_shortcuts_the_app_always_had_are_kept(self):
        expected = {
            "undo": "<Control>z", "redo": "<Control>y",
            "save": "<Control>s", "copy_action": "<Control>c",
            "paste_action": "<Control>v", "command_palette": "<Control>k",
            "run": "F5", "debug_over": "F10", "debug_into": "F11",
            "debug_out": "<Shift>F11",
        }
        for shortcut_id, accel in expected.items():
            self.assertIn(accel, registry.BY_ID[shortcut_id].accels)

    def test_things_the_user_asked_for_have_shortcuts(self):
        for shortcut_id in ("run", "stop", "record", "open_settings",
                            "toggle_library", "toggle_browser",
                            "view_prompt", "show_shortcuts"):
            self.assertIn(shortcut_id, registry.BY_ID)


class StoredChoicesTest(unittest.TestCase):
    def setUp(self):
        self.data = {"ui_preferences": {"debug_options": True}}

        def read():
            return copy.deepcopy(self.data)

        def write(value):
            self.data = copy.deepcopy(value)
            return True

        for name, side in (("read_app_settings", read),
                           ("write_app_settings", write)):
            patcher = mock.patch.object(registry, name, side_effect=side)
            patcher.start()
            self.addCleanup(patcher.stop)
        registry.reload()
        self.addCleanup(registry.reload)

    def test_untouched_shortcuts_follow_the_defaults(self):
        self.assertEqual(registry.accels_for("run"), ("F5",))
        self.assertFalse(registry.is_customized("run"))
        self.assertNotIn("shortcuts", self.data)

    def test_a_changed_shortcut_is_stored_alone_and_used(self):
        self.assertTrue(registry.assign("run", ["<Control>Return"]))
        self.assertEqual(registry.accels_for("run"), ("<Control>Return",))
        self.assertEqual(self.data["shortcuts"],
                         {"run": ["<Control>Return"]})
        self.assertEqual(self.data["ui_preferences"], {"debug_options": True})
        self.assertEqual(registry.lookup("global")["<Control>Return"], "run")
        self.assertNotIn("F5", registry.lookup("global"))

    def test_a_shortcut_can_be_cleared(self):
        registry.assign("record", [])
        self.assertEqual(registry.accels_for("record"), ())
        self.assertEqual(self.data["shortcuts"], {"record": []})

    def test_a_clash_is_refused_unless_replacing(self):
        with self.assertRaises(registry.ShortcutError) as caught:
            registry.assign("record", ["<Control>k"])
        self.assertIn("Command palette", str(caught.exception))
        self.assertEqual(registry.conflicts("<Control>K", "record"),
                         ["command_palette"])
        registry.assign("record", ["<Control>k"], replace_conflicts=True)
        self.assertEqual(registry.accels_for("record"), ("<Control>k",))
        self.assertEqual(registry.accels_for("command_palette"), ())

    def test_invalid_accelerators_are_refused(self):
        for accel in ("k", "Escape", "<Control>Shift_L", "nonsense<"):
            with self.assertRaises(registry.ShortcutError):
                registry.assign("run", [accel])
        self.assertFalse(registry.is_customized("run"))

    def test_resetting_restores_the_defaults(self):
        registry.assign("run", ["<Control>Return"])
        registry.reset("run")
        self.assertEqual(registry.accels_for("run"), ("F5",))
        self.assertNotIn("shortcuts", self.data)
        registry.assign("undo", ["<Control>u"])
        registry.assign("redo", ["<Control>r"])
        registry.reset_all()
        self.assertNotIn("shortcuts", self.data)
        self.assertEqual(registry.accels_for("undo"), ("<Control>z",))

    def test_broken_stored_data_falls_back_to_defaults(self):
        self.data["shortcuts"] = {
            "run": ["not a key", "<Control>Return", "k"],
            "ghost": ["<Control>g"], "undo": "nope",
        }
        registry.reload()
        self.assertEqual(registry.accels_for("run"), ("<Control>Return",))
        self.assertEqual(registry.accels_for("undo"), ("<Control>z",))
        self.assertNotIn("ghost", registry.bindings())

    def test_listeners_hear_changes_and_can_unsubscribe(self):
        heard = []
        before = list(registry._listeners)
        self.addCleanup(lambda: registry._listeners.__setitem__(
            slice(None), before))
        registry.add_listener(lambda: heard.append(1))
        registry.add_listener(lambda: False)
        registry.assign("run", ["<Control>Return"])
        registry.reset_all()
        self.assertEqual(heard, [1, 1])
        self.assertEqual(len(registry._listeners), len(before) + 1)

    def test_the_two_keys_of_redo_can_be_reduced(self):
        self.assertEqual(len(registry.accels_for("redo")), 2)
        registry.assign("redo", ["<Control>y"])
        self.assertEqual(registry.accels_for("redo"), ("<Control>y",))
        self.assertNotIn("<Control><Shift>z", registry.lookup("editor"))


if __name__ == "__main__":
    unittest.main()
