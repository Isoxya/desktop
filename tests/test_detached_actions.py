# -*- coding: utf-8 -*-
"""Out-of-tree actions stay in the tree, tagged and without flow links."""

import unittest

from webstudio.actions.tree import (
    OUT_OF_TREE, STRUCTURAL_KEYS, is_out_of_tree,
)
from webstudio.command_engine.engine import carry_out
from webstudio.graph.scene import build_scene
from webstudio.project.persistence.project_file import (
    load_app_state, save_app_state,
)
from webstudio.settings.defaults import DEFAULT_PROJECT_CONFIG
from webstudio.actions.registry import normalize_action


class Target:
    def __init__(self):
        self.actions = [
            {"id": "a1", "name": "Get_Page_Title", "save_to": "t"},
            {"id": "a2", "name": "Open_URL", "url": "x"},
            {"id": "a3", "name": "Set_Variable", "assignment": "x = 1"},
        ]
        self.variables = {}
        self.variable_meta = []
        self.view_state = None
        self.undo_stack = []
        self.is_running = False
        self.undos = 0
        self.history = []

    def push_undo_state(self):
        self.undos += 1

    def command_changed(self, variables=False):
        pass

    def edits_locked(self):
        return False

    def record_command_history(self, *args):
        self.history.append(args[1])


class DetachedActionTest(unittest.TestCase):
    def test_pop_tags_the_action_without_moving_it(self):
        target = Target()
        carry_out(target, "actions\\pop\\a2")
        self.assertEqual([a["id"] for a in target.actions],
                         ["a1", "a2", "a3"])
        self.assertTrue(is_out_of_tree(target.actions[1]))
        self.assertEqual(target.actions[1]["id"], "a2")
        self.assertIn("out_of_tree", STRUCTURAL_KEYS)
        self.assertEqual(target.undos, 1)

    def test_add_action_can_start_out_of_tree_in_one_command(self):
        from webstudio.command_engine.handlers.actions import add_action

        target = Target()
        add_action(target, "Wait",
                   context={"target_list": target.actions,
                            OUT_OF_TREE: True})
        added = target.actions[-1]
        self.assertTrue(is_out_of_tree(added))
        self.assertEqual(target.undos, 1)

    def test_tagged_action_has_a_card_but_no_links(self):
        target = Target()
        carry_out(target, "actions\\pop\\a2")
        scene = build_scene(target.actions, {}, registry=target.variable_meta)
        self.assertIn("a2", scene.level.cards)
        ends = {edge.src for edge in scene.graph.flow_edges} | {
            edge.dst for edge in scene.graph.flow_edges}
        self.assertNotIn("a2", ends)

    def test_library_rows_are_created_for_tagged_actions(self):
        import gi
        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        from gi.repository import Gtk
        from webstudio.ui.shell.library_panel import WindowLibraryPanelMixin

        class Window(WindowLibraryPanelMixin):
            def __init__(self, actions):
                self.actions = actions
                self.detached_box = Gtk.Box(
                    orientation=Gtk.Orientation.VERTICAL)
                self.is_running = False
                self.current_running_action = None

            def edits_locked(self):
                return False

        try:
            Gtk.init()
        except Exception:
            pass
        actions = Target().actions
        actions[1]["out_of_tree"] = True
        window = Window(actions)
        window.refresh_detached_actions()
        count = 0
        child = window.detached_box.get_first_child()
        while child is not None:
            count += 1
            child = child.get_next_sibling()
        self.assertEqual(count, 1)  # the action row

    def test_empty_subflow_and_detached_pages_offer_labelled_adds(self):
        import gi
        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        from gi.repository import Adw, Gtk
        from webstudio.ui.shell.library_panel import WindowLibraryPanelMixin

        class Window(WindowLibraryPanelMixin):
            def __init__(self):
                self.actions = []
                self.is_running = False
                self.local_subflows = []
                self.active_local_subflow = None

        try:
            Gtk.init()
        except Exception:
            pass
        window = Window()
        window.build_subflow_panel()
        self.assertIsInstance(window.subflow_empty, Adw.StatusPage)
        self.assertIsNotNone(window.subflow_empty_add_btn)
        self.assertIsNotNone(window.subflow_add_btn)
        self.assertIsNotNone(window.subflow_stack)

        window.build_detached_panel()
        self.assertIsInstance(window.detached_empty_page, Adw.StatusPage)
        self.assertIsNotNone(window.detached_empty_add_btn)
        self.assertIsNotNone(window.detached_add_btn)
        self.assertIsNotNone(window.detached_stack)

        from webstudio.actions.ui import action_dialogs
        captured = {}

        class FakeDialog:
            def __init__(self, parent, on_action_selected, context=None):
                captured["context"] = context
                captured["target"] = parent.active_parent_list
                captured["insert_index"] = parent.active_insert_index

            def present(self):
                captured["presented"] = True

        original = action_dialogs.AddActionDialog
        action_dialogs.AddActionDialog = FakeDialog
        try:
            window.on_add_detached_action()
        finally:
            action_dialogs.AddActionDialog = original
        self.assertEqual(captured["context"], {OUT_OF_TREE: True})
        self.assertIs(captured["target"], window.actions)
        self.assertIsNone(captured["insert_index"])
        self.assertTrue(captured["presented"])

    def test_tagged_action_keeps_only_its_incoming_flow_pin(self):
        from webstudio.graph.layout import FLOW_IN

        target = Target()
        carry_out(target, "actions\\pop\\a2")
        scene = build_scene(target.actions, {},
                            registry=target.variable_meta)
        card = scene.level.cards["a2"]
        self.assertTrue(card.out_of_tree)
        # The input stays so the card can be wired back into the order, but
        # nothing can be shown as running after an out-of-tree card.
        self.assertTrue(card.flows)
        self.assertEqual(card.pins, [])
        self.assertIsNotNone(scene.layout.anchor("a2", FLOW_IN))
        ends = {edge.src for edge in scene.graph.flow_edges} | {
            edge.dst for edge in scene.graph.flow_edges}
        self.assertNotIn("a2", ends)
        # It parks on a shelf below the workflow instead of sitting between
        # the actions, where the arrow would run through it.
        layout = scene.layout
        self.assertGreater(layout.boxes["a2"].y,
                           layout.boxes["a1"].y)

    def test_tagged_action_keeps_its_value_wires(self):
        target = Target()
        target.actions[1]["url"] = "@t"
        target.variables = {"t": "https://example"}
        carry_out(target, "actions\\pop\\a2")
        scene = build_scene(target.actions, target.variables,
                            registry=target.variable_meta)
        self.assertTrue(any("a2" in (edge.src, edge.dst)
                            for edge in scene.graph.data_edges))

    def test_tagged_action_can_be_edited_by_its_id(self):
        target = Target()
        carry_out(target, "actions\\pop\\a2")
        carry_out(target, "actions\\edit\\a2\\url=y")
        self.assertEqual(target.actions[1]["url"], "y")
        self.assertTrue(is_out_of_tree(target.actions[1]))

    def test_graph_edits_find_a_tagged_action(self):
        from webstudio.graph import commands
        target = Target()
        carry_out(target, "actions\\pop\\a2")
        self.assertTrue(
            commands.set_setting(target, "a2", "url", "https://example"))
        self.assertEqual(target.actions[1]["url"], "https://example")
        self.assertIn("actions\\edit\\a2\\url=https://example",
                      target.history)

    def test_move_under_clears_the_tag(self):
        target = Target()
        carry_out(target, "actions\\pop\\a2")
        carry_out(target, "actions\\move_under\\a2\\a3")
        self.assertEqual([a["id"] for a in target.actions],
                         ["a1", "a3", "a2"])
        self.assertFalse(is_out_of_tree(target.actions[2]))
        scene = build_scene(target.actions, {}, registry=target.variable_meta)
        ends = {edge.src for edge in scene.graph.flow_edges} | {
            edge.dst for edge in scene.graph.flow_edges}
        self.assertIn("a2", ends)

    def test_wiring_a_tagged_action_back_clears_the_tag(self):
        from webstudio.graph import edit
        from webstudio.graph.level import NEXT

        target = Target()
        carry_out(target, "actions\\pop\\a2")
        # It is already right after a1; connecting the flow arrow must still
        # bring it back into the order.
        self.assertTrue(edit.connect_flow(target, "a1", NEXT, "a2"))
        self.assertFalse(is_out_of_tree(target.actions[1]))
        scene = build_scene(target.actions, {},
                            registry=target.variable_meta)
        ends = {edge.src for edge in scene.graph.flow_edges} | {
            edge.dst for edge in scene.graph.flow_edges}
        self.assertIn("a2", ends)

    def test_tag_survives_a_save_and_load(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "hidden.webstudio")
            actions = [normalize_action(a) for a in Target().actions]
            actions[1]["out_of_tree"] = True
            self.assertTrue(save_app_state(
                path, actions, {}, DEFAULT_PROJECT_CONFIG,
                view_state={"actions": {"positions": {}},
                            "graph": {"variable_cards": {}}}))
            loaded = load_app_state(
                path, {}, DEFAULT_PROJECT_CONFIG,
                include_view_state=True)
            saved_actions = loaded[0]
            self.assertTrue(is_out_of_tree(
                next(a for a in saved_actions if a["id"] == "a2")))

    def test_old_separate_section_is_migrated_on_load(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "old.webstudio")
            actions = [normalize_action(a) for a in Target().actions[:1]
                       + Target().actions[2:]]
            self.assertTrue(save_app_state(
                path, actions, {}, DEFAULT_PROJECT_CONFIG))
            loaded = load_app_state(
                path, {}, DEFAULT_PROJECT_CONFIG,
                include_view_state=True, include_detached=True)
            # A file written before the tag existed had no detached section;
            # the migration only runs for files that actually have one.
            self.assertEqual([a["id"] for a in loaded[0]], ["a1", "a3"])


class DetachedHistoryRefreshTest(unittest.TestCase):
    def test_undo_and_redo_refresh_the_out_of_tree_list(self):
        from webstudio.ui.shell.history import WindowHistoryMixin

        class Stack:
            def set_visible_child_name(self, _name):
                pass

        class Window(WindowHistoryMixin):
            def __init__(self):
                self.actions = [
                    {"id": "a1", "name": "Get_Page_Title", "save_to": "t"},
                    {"id": "a2", "name": "Open_URL", "url": "x"},
                ]
                self.variables = {}
                self.variable_meta = []
                self.project_inputs = []
                self.project_outputs = []
                self.view_state = None
                self.undo_stack = []
                self.redo_stack = []
                self.command_history = []
                self.runtime_variables = {}
                self.main_stack = Stack()
                self.detached_refreshes = 0

            def refuse_edit(self):
                return False

            def local_subflow_snapshot(self):
                return []

            def restore_local_subflows(self, _snapshot):
                pass

            def rebuild_var_list(self, animate=False):
                pass

            def rebuild_list_box(self):
                pass

            def save_app_state(self):
                pass

            def _update_command_status(self, entry=None):
                pass

            def _refresh_command_history_console(self):
                pass

            def refresh_detached_actions(self):
                self.detached_refreshes += 1

        window = Window()
        window.push_undo_state()
        window.actions = [window.actions[0]]
        self.assertTrue(window.perform_undo())
        self.assertEqual(window.detached_refreshes, 1)
        self.assertTrue(window.perform_redo())
        self.assertEqual(window.detached_refreshes, 2)


if __name__ == "__main__":
    unittest.main()
