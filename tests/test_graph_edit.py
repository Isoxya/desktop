# -*- coding: utf-8 -*-
"""Graph edits keep related actions together and stay linear."""

import unittest

from webstudio.actions.tree import (
    MAX_ACTION_DEPTH, ActionTreeError, ensure_action_ids,
)
from webstudio.graph import edit
from webstudio.graph.edit import GraphEditError
from webstudio.graph.model import build_graph


class FakeTarget:
    def __init__(self, actions, view_state=None):
        self.actions = actions
        self.view_state = view_state
        self.undos = 0
        self.changes = 0
        self.is_running = False
        ensure_action_ids(self.actions)

    def edits_locked(self):
        return False

    def push_undo_state(self):
        self.undos += 1

    def command_changed(self, variables=False):
        self.changes += 1


def try_action(name, role=None):
    return {"id": name, "name": name}


class EditTest(unittest.TestCase):
    def test_moving_a_card_writes_the_position_the_canvas_reads(self):
        from webstudio.graph import view_state as vs
        state = vs.empty_document()
        state["actions"]["positions"] = {"a1": [10, 20]}
        actions = [{"id": "a1", "name": "Set_Variable", "assignment": "x = 1"}]
        target = FakeTarget(actions, state)
        self.assertTrue(edit.set_position(target, "a1", 80, 60))
        self.assertEqual(state["actions"]["positions"]["a1"], [80, 60])
        self.assertTrue(edit.clear_positions(target, ["a1"]))
        self.assertEqual(state["actions"]["positions"], {})

    def test_freezing_the_layout_keeps_every_card_in_place(self):
        from webstudio.graph import view_state as vs
        state = vs.empty_document()
        target = FakeTarget([], state)
        changed = edit.freeze_layout(target, {
            "a1": (10.4, 20.6), "a2": (30, 40), "a3": (None, 1)})
        self.assertEqual(changed, 2)
        positions = state["actions"]["positions"]
        self.assertEqual(positions["a1"], [10, 21])
        self.assertEqual(positions["a2"], [30, 40])
        self.assertNotIn("a3", positions)
        # Freezing is cosmetic: one redraw, no undo step.
        self.assertEqual(target.changes, 1)
        self.assertEqual(target.undos, 0)

    def test_filling_an_empty_assignment_keeps_target_and_value(self):
        actions = [{"id": "a1", "name": "Set_Variable", "assignment": ""}]
        target = FakeTarget(actions)
        edit.fill_input(target, "a1", "assignment", "source")
        self.assertEqual(actions[0]["assignment"], "source = @source")
        graph = build_graph(actions, {}, [])
        self.assertEqual(graph.nodes["a1"].outputs[0].root, "source")

    def test_filling_an_assignment_replaces_only_its_value(self):
        actions = [{"id": "a1", "name": "Set_Variable",
                    "assignment": "copy = old"}]
        target = FakeTarget(actions)
        edit.fill_input(target, "a1", "assignment", "source")
        self.assertEqual(actions[0]["assignment"], "copy = @source")

    def test_delete_try_takes_its_catch_and_finally(self):
        actions = [
            {"id": "a1", "name": "Try_Catch"},
            {"id": "a2", "name": "Catch_Block"},
            {"id": "a3", "name": "Finally_Block"},
        ]
        target = FakeTarget(actions)
        self.assertEqual(edit.delete_card(target, "a1"), 3)
        self.assertEqual(actions, [])

    def test_standalone_catch_is_refused(self):
        target = FakeTarget([{"id": "a1", "name": "Catch_Block"}])
        with self.assertRaises(GraphEditError):
            edit.delete_card(target, "a1")

    def test_clear_all_positions_walks_once(self):
        nested = {"id": "a2", "name": "Comment", "graph_pos": [1, 2]}
        target = FakeTarget([
            {"id": "a1", "name": "Set_Variable", "assignment": "a = 1",
             "graph_pos": [3, 4], "children": [nested]},
        ])
        self.assertEqual(edit.clear_all_positions(target), 2)
        self.assertNotIn("graph_pos", target.actions[0])
        self.assertNotIn("graph_pos", nested)
        # Positions are cosmetic: no command, no undo step.
        self.assertEqual(target.undos, 0)

    def test_variable_cards_move_and_delete_without_touching_data(self):
        from webstudio.graph import view_state as vs
        target = FakeTarget([])
        target.view_state = vs.empty_document()
        target.view_state["graph"]["variable_cards"][""] = [{
            "id": "user_copy", "variable": "user", "x": 0, "y": 0,
            "expanded_paths": [],
        }]
        self.assertTrue(edit.set_variable_card_position(
            target, "user_copy", 10, 20))
        card = vs.cards_for(target.view_state)[0]
        self.assertEqual((card["x"], card["y"]), (10, 20))
        self.assertTrue(edit.delete_variable_card(target, "user_copy"))
        self.assertEqual(vs.cards_for(target.view_state), [])

    def test_deleting_a_primary_card_hides_it_for_that_level(self):
        from webstudio.graph import view_state as vs

        target = FakeTarget([])
        target.view_state = vs.empty_document()
        self.assertTrue(edit.delete_variable_card(target, "v:user", "block_1"))
        self.assertEqual(vs.hidden_cards_for(target.view_state, "block_1"),
                         ["v:user"])
        self.assertEqual(vs.hidden_cards_for(target.view_state, ""), [])
        self.assertEqual(target.undos, 0)
        self.assertEqual(target.changes, 1)

    def test_hidden_primary_cards_survive_view_state_cleaning(self):
        from webstudio.graph import view_state as vs

        state = vs.empty_document()
        state["graph"]["hidden_cards"][""] = ["v:user"]
        cleaned = vs.clean_document(state, {"user": "Alice"})
        self.assertEqual(vs.hidden_cards_for(cleaned, ""), ["v:user"])

    def test_a_port_binding_is_cosmetic_and_leaves_the_data_alone(self):
        from webstudio.graph import view_state as vs
        state = vs.empty_document()
        state["graph"]["variable_cards"][""] = [{
            "id": "user_copy", "variable": "user", "x": 0, "y": 0,
            "expanded_paths": [],
        }]
        actions = [{"id": "a1", "name": "Set_Variable",
                    "assignment": "user = 1"}]
        target = FakeTarget(actions, state)
        self.assertTrue(edit.set_port_binding(
            target, "user_copy", "in", "user", (), ""))
        self.assertEqual(vs.bindings_for(state), {"in:user": "user_copy"})
        self.assertEqual(actions[0]["assignment"], "user = 1")
        # A different instance of the same variable is a view-only change:
        # no command and no undo step.
        self.assertEqual(target.undos, 0)
        self.assertEqual(target.changes, 1)
        self.assertFalse(edit.set_port_binding(
            target, "user_copy", "in", "user", (), ""))

    def test_a_wire_binding_survives_cleaning_and_can_use_primary(self):
        from webstudio.graph import view_state as vs
        from webstudio.graph.level import wire_binding_key

        state = vs.empty_document()
        state["graph"]["variable_cards"][""] = [{
            "id": "user_copy", "variable": "user", "x": 0, "y": 0,
            "expanded_paths": [],
        }]
        target = FakeTarget([], state)
        key = wire_binding_key("in", "user", (), "a1",
                               ("out", "user", ()))
        self.assertTrue(edit.set_port_binding(
            target, "user_copy", "in", "user", (), "", "a1",
            ("out", "user", ())))
        cleaned = vs.clean_document(state, {"user": "Alice"})
        self.assertEqual(vs.bindings_for(cleaned), {key: "user_copy"})
        # Moving it back to the primary card overrides any older variable-wide
        # binding for this wire without moving the other wires.
        self.assertTrue(edit.set_port_binding(
            target, "v:user", "in", "user", (), "", "a1",
            ("out", "user", ())))
        self.assertEqual(vs.bindings_for(state), {key: "v:user"})
        self.assertEqual(vs.bindings_for(vs.clean_document(
            state, {"user": "Alice"})), {key: "v:user"})

    def test_dropping_on_another_instance_only_rebinds_the_wire(self):
        from types import SimpleNamespace

        from webstudio.graph import view_state as vs
        from webstudio.ui.graph.interaction import GraphInput

        state = vs.empty_document()
        target = FakeTarget([
            {"id": "a1", "name": "Set_Variable", "assignment": "user = 1"},
        ], state)
        out_record = SimpleNamespace(kind="action", id="a1")
        out_port = SimpleNamespace(
            stub=False, root="user", path=(), owner="a1",
            key=("out", "user", ()))
        in_record = SimpleNamespace(
            kind="variable", id="user_copy", variable="user")
        in_port = SimpleNamespace(
            stub=False, root="user", path=(), owner="", key=("in", "user", ()))

        class Harness:
            def __init__(self):
                self.refreshed = False

            def _try(self, operation, *args):
                return operation(target, *args)

            def refresh(self):
                self.refreshed = True

        harness = Harness()
        self.assertTrue(GraphInput._rebind_same_variable(
            harness, out_record, out_port, in_record, in_port, ""))
        self.assertTrue(harness.refreshed)
        from webstudio.graph.level import wire_binding_key
        self.assertEqual(vs.bindings_for(state), {
            wire_binding_key("in", "user", (), "a1",
                             ("out", "user", ())): "user_copy",
        })
        self.assertEqual(target.undos, 0)
        self.assertEqual(target.actions[0]["assignment"], "user = 1")

    def test_a_wire_binding_only_moves_that_wire(self):
        from types import SimpleNamespace

        from webstudio.graph import view_state as vs
        from webstudio.ui.graph.interaction import GraphInput

        state = vs.empty_document()
        target = FakeTarget([], state)
        variable_record = SimpleNamespace(
            kind="variable", id="user_copy", variable="user")
        variable_port = SimpleNamespace(
            stub=False, root="user", path=(), owner="",
            key=("out", "user", ()))

        class Harness:
            def _try(self, operation, *args):
                return operation(target, *args)

            def refresh(self):
                pass

        def reader(action_id):
            return (SimpleNamespace(kind="action", id=action_id),
                    SimpleNamespace(
                        stub=False, root="user", path=(), owner=action_id,
                        key=("in", "user", (), "text")))

        for action_id in ("a2", "a3"):
            record, port = reader(action_id)
            self.assertTrue(GraphInput._rebind_same_variable(
                Harness(), variable_record, variable_port,
                record, port, ""))
        keys = set(vs.bindings_for(state))
        self.assertEqual(len(keys), 2)
        self.assertEqual({vs.bindings_for(state)[key] for key in keys},
                         {"user_copy"})

    def test_the_pop_menu_item_sends_the_command(self):
        from types import SimpleNamespace

        from webstudio.ui.graph.interaction import GraphInput

        actions = [{"id": "a1", "name": "Set_Variable",
                    "assignment": "x = 1"}]
        target = FakeTarget(actions)
        card = SimpleNamespace(action=actions[0])
        level = SimpleNamespace(cards={"a1": card})

        class Harness:
            def __init__(self):
                self.target = target
                self.level = level
                self.refreshed = False

            def _try(self, operation, *args, **kwargs):
                return operation(self.target, *args, **kwargs)

            def refresh(self):
                self.refreshed = True

        harness = Harness()
        # The menu may outlive the scene it was opened from; the captured
        # card still names the live action.
        harness.level = SimpleNamespace(cards={})
        GraphInput._pop_out(harness, card)
        self.assertTrue(actions[0].get("out_of_tree"))
        self.assertEqual(target.undos, 1)
        self.assertTrue(harness.refreshed)

    def test_depth_limit_is_enforced(self):
        root = []
        cursor = root
        for index in range(MAX_ACTION_DEPTH + 1):
            item = {"id": f"a{index + 1}", "name": "Action_Group",
                    "children": []}
            cursor.append(item)
            cursor = item["children"]
        with self.assertRaises(ActionTreeError):
            build_graph(root)


if __name__ == "__main__":
    unittest.main()
