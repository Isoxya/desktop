# -*- coding: utf-8 -*-
"""Local subflows in the real editor window.  Opt in with
WEBSTUDIO_GTK_TESTS=1."""

import os
import tempfile
import unittest

from tests.support import require_gtk
from tests.test_graph_view import _run_in_window, _setv, _spin


def _calc(text):
    return {"name": "Math_Operation", "assignment": text}


@unittest.skipUnless(os.environ.get("WEBSTUDIO_GTK_TESTS") == "1",
                     "opt-in GTK test")
class LocalSubflowWindowTest(unittest.TestCase):
    @require_gtk
    def test_extract_open_edit_save_and_reload(self):
        with tempfile.TemporaryDirectory() as directory:
            _run_in_window(lambda window: self._checks(window, directory))

    def _checks(self, window, directory):
        from gi.repository import Gtk

        from webstudio.actions.tree import ensure_action_ids

        path = os.path.join(directory, "p.webstudio")
        window.state_file_path = path
        window.actions[:] = [
            _setv("a = 2"), _calc("b = @a + 1"), _calc("c = @b * 10"),
            _setv("d = @c")]
        ensure_action_ids(window.actions)
        window.rebuild_list_box()
        window.show_center_view("graph")
        _spin(600)
        view = window.graph_view
        view.refresh()
        _spin(300)

        # Ctrl+click picks several cards, and the menu offers to extract them.
        def card_hit(card_id):
            box = view.layout.boxes[card_id]
            x = (box.x + box.w / 2) * view.scale + view.tx
            y = (box.y + 14) * view.scale + view.ty
            return view.hit_at(x, y)

        view._extend = False
        view._click(card_hit("a2"))
        view._extend = True
        view._click(card_hit("a3"))
        view._extend = False
        self.assertEqual(view.selection, {"a2", "a3"})
        card = view.level.cards["a3"]
        self.assertEqual(view.picked_ids(card), ["a2", "a3"])
        labels = [label for label, _run in view.extract_menu_items(card)]
        self.assertEqual(labels, ["Extract 2 Cards to Subflow…"])
        view._extend = True
        view._click(card_hit("a3"))
        view._extend = False
        self.assertEqual(view.selection, {"a2"})
        view._click(None)
        self.assertEqual(view.selection, set())

        # Extract two cards into a subflow of the project.
        from webstudio.app.session import command_target
        from webstudio.graph import extract
        extract.extract_to_local(
            command_target(window), ["a2", "a3"], "Scale")
        _spin(400)
        self.assertEqual([a["name"] for a in window.actions],
                         ["Set_Variable", "Call_Subflow", "Set_Variable",
                          "Set_Variable"])
        self.assertEqual([r["name"] for r in window.local_subflows],
                         ["Scale"])
        self.assertEqual(
            [s["name"] for s in window.subflows if s.get("local")], ["Scale"])
        call_id = window.actions[1]["id"]
        card = view.level.cards[call_id]
        self.assertEqual(card.calls, "Scale")
        self.assertTrue(card.openable)

        # Undo takes the subflow back out together with the call.
        window.perform_undo()
        _spin(300)
        self.assertEqual(window.local_subflows, [])
        self.assertEqual(len(window.actions), 4)
        window.perform_redo()
        _spin(300)
        self.assertEqual([r["name"] for r in window.local_subflows],
                         ["Scale"])

        def texts(widget, found=None):
            found = [] if found is None else found
            if isinstance(widget, (Gtk.Button, Gtk.Label)):
                label = widget.get_label() if isinstance(
                    widget, Gtk.Button) else widget.get_text()
                if label:
                    found.append(label)
            child = widget.get_first_child()
            while child is not None:
                texts(child, found)
                child = child.get_next_sibling()
            return found

        def menu_button(widget):
            if isinstance(widget, Gtk.MenuButton) \
                    and hasattr(widget, "fill_menu"):
                return widget
            child = widget.get_first_child()
            while child is not None:
                found = menu_button(child)
                if found is not None:
                    return found
                child = child.get_next_sibling()
            return None

        # The left panel has a Library and a Subflows view, and the header has
        # no subflows button any more.
        self.assertFalse(hasattr(window, "subflows_btn"))
        self.assertEqual(set(window.library_buttons), {"library", "subflows"})
        self.assertEqual(window.library_stack.get_visible_child_name(),
                         "library")
        from webstudio.ui.shell import shortcut_actions
        self.assertTrue(shortcut_actions.HANDLERS["view_subflows"](window))
        _spin(300)
        self.assertEqual(window.library_stack.get_visible_child_name(),
                         "subflows")
        self.assertTrue(window.library_buttons["subflows"].get_active())
        self.assertTrue(window._vars_shown)
        self.assertEqual(list(window._subflow_rows), ["Scale"])
        scale_row = window._subflow_rows["Scale"]
        self.assertEqual(scale_row.get_title(), "Scale")
        self.assertIn("Called 1\u00d7", scale_row.get_subtitle())
        self.assertIn("Inputs: a", scale_row.get_subtitle())
        self.assertFalse(window.subflow_clean_btn.get_visible())
        self.assertFalse(window.subflow_back_btn.get_visible())
        self.assertFalse(window.subflow_empty.get_visible())
        self.assertTrue(window.subflow_add_btn.get_sensitive())
        self.assertFalse(window.subflow_banner.get_revealed())
        window.subflow_search.set_text("zzz")
        self.assertFalse(window._subflow_row_visible(scale_row))
        window.subflow_search.set_text("sca")
        self.assertTrue(window._subflow_row_visible(scale_row))
        window.subflow_search.set_text("")
        # A subflow that is called cannot be deleted from the panel.
        said = []
        window._subflow_toast = lambda message: said.append(str(message))
        window.delete_subflow_dialog("Scale")
        self.assertTrue(said and "still called" in said[0])
        self.assertEqual(len(window.local_subflows), 1)
        self.assertTrue(shortcut_actions.HANDLERS["view_library"](window))
        self.assertEqual(window.library_stack.get_visible_child_name(),
                         "library")
        window.show_center_view("actions")
        _spin(400)
        row = window.action_row_widgets[id(window.actions[1])][0]
        more = menu_button(row)
        self.assertIsNotNone(more)
        more.fill_menu()
        menu = more.get_popover().get_child()
        row_labels = texts(menu)
        self.assertIn("Open Subflow", row_labels)
        self.assertIn("Extract to Subflow\u2026", row_labels)
        plain = menu_button(window.action_row_widgets[
            id(window.actions[0])][0])
        plain.fill_menu()
        plain_labels = texts(plain.get_popover().get_child())
        self.assertNotIn("Open Subflow", plain_labels)
        self.assertIn("Extract to Subflow\u2026", plain_labels)
        window.show_center_view("graph")
        _spin(300)

        # Open it from its call card; the workflow waits.
        main_actions = window.actions
        view.refresh()
        view.open_card(window.actions[1]["id"])
        _spin(400)
        self.assertTrue(window.subflow_banner.get_revealed())
        self.assertIn("Scale", window.subflow_banner.get_title())
        window.show_library_view("subflows", reveal=False)
        window.refresh_subflow_panel()
        self.assertTrue(window.subflow_back_btn.get_visible())
        open_row = window._subflow_rows["Scale"]
        self.assertFalse(open_row.get_activatable())
        crumbs = view._crumbs()
        self.assertEqual([c[1] for c in crumbs], ["Project", "Scale"])
        self.assertEqual(window.undo_stack, [])

        # Change it, and save while it is open: both documents are written.
        window.actions.append(_setv("note = hello"))
        ensure_action_ids(window.actions)
        window.save_app_state()
        from webstudio.project import load_app_state
        saved = load_app_state(
            path, {}, {}, include_local_subflows=True)
        self.assertEqual([a["name"] for a in saved[0]],
                         ["Set_Variable", "Call_Subflow", "Set_Variable",
                          "Set_Variable"])
        record = saved[-1][0]
        self.assertEqual(len(record["actions"]), 4)

        # Back to the project: its workflow and history are as they were.
        self.assertTrue(window.back_from_subflow())
        _spin(300)
        self.assertEqual(window.active_local_subflow, "")
        self.assertFalse(window.subflow_banner.get_revealed())
        window.refresh_subflow_panel()
        self.assertFalse(window.subflow_back_btn.get_visible())
        self.assertIs(window.actions, main_actions)
        self.assertFalse(window.editing_subflow())
        self.assertEqual(view._crumbs()[0][1], "Project")
        self.assertTrue(window.undo_stack)

        # Reopening the file brings the subflow back, ready to run.
        self.assertTrue(window.load_project_from_path(path))
        _spin(600)
        self.assertEqual([r["name"] for r in window.local_subflows],
                         ["Scale"])
        self.assertEqual(len(window.local_subflows[0]["actions"]), 4)
        from webstudio.project.subflows import find_subflow
        self.assertIs(find_subflow(window.subflows, "scale"),
                      window.local_subflows[0])

        # Opening a library subflow from inside a local one is refused
        # cleanly (there is none), and a missing name does not break.
        self.assertFalse(window.open_subflow("Nothing here"))


if __name__ == "__main__":
    unittest.main()
