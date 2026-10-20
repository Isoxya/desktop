# -*- coding: utf-8 -*-
"""Variable cards are movable aliases, not data copies."""

import unittest

from webstudio.graph.layout import layout_level
from webstudio.graph.level import build_level
from webstudio.graph.model import build_graph
from webstudio.graph import view_state as vs
from webstudio.variables import registry as reg


def scene(variables, instances=()):
    actions = [{"id": "a1", "name": "Set_Variable",
                "assignment": "user = 'Alice'"}]
    graph = build_graph(actions, variables,
                        reg.from_values(variables))
    level = build_level(graph, "", (), instances)
    return level, layout_level(level)


class VariableCardTest(unittest.TestCase):
    def test_one_card_per_variable(self):
        level, layout = scene({"user": "Alice", "count": 2})
        cards = [card for card in level.cards.values()
                 if card.kind == "variable"]
        self.assertEqual({card.variable for card in cards}, {"user", "count"})
        self.assertTrue(all(card.copyable for card in cards))
        self.assertTrue(all(card.id in layout.boxes for card in cards))
        self.assertNotIn("@variables", level.cards)

    def test_every_variable_card_has_both_pins(self):
        level, _layout = scene({"user": "Alice", "count": 2, "empty": None})
        for card in level.cards.values():
            if card.kind != "variable":
                continue
            self.assertTrue(card.port("in", getattr(card, "variable"), ()),
                            card.id)
            self.assertTrue(card.port("out", getattr(card, "variable"), ()),
                            card.id)

    def test_cards_are_movable_and_deletable(self):
        level, _layout = scene({"user": "Alice"})
        card = level.cards["v:user"]
        self.assertTrue(card.movable)
        self.assertTrue(card.deletable)

    def test_duplicate_is_another_instance_of_same_variable(self):
        instance = {"id": "user_copy", "variable": "user",
                    "x": 100, "y": 200, "expanded_paths": []}
        level, layout = scene({"user": "Alice"}, [instance])
        aliases = [card for card in level.cards.values()
                   if getattr(card, "variable", "") == "user"]
        self.assertEqual(len(aliases), 2)
        self.assertEqual(layout.boxes["user_copy"].x, 100)
        self.assertEqual(layout.boxes["user_copy"].y, 200)
        # Wires attach to the primary instance, never to every alias.
        self.assertFalse(any(edge.src == "user_copy" or edge.dst == "user_copy"
                             for edge in level.data_edges))

    def test_auto_arrange_clears_variable_card_positions(self):
        from webstudio.graph import edit

        state = vs.empty_document()
        state["actions"]["positions"] = {
            "a1": [1, 2], "v:user": [3, 4], "auto:user:r0:c1": [5, 6]}
        state["graph"]["variable_cards"][""] = [{
            "id": "user_copy", "variable": "user", "x": 99, "y": 88,
            "expanded_paths": []}]

        class Target:
            actions = [{"id": "a1", "name": "Set_Variable",
                        "assignment": "user = 'Alice'"}]
            view_state = state
            is_running = False

            def edits_locked(self):
                return False

            def command_changed(self):
                pass

        self.assertEqual(edit.clear_all_positions(Target()), 4)
        self.assertEqual(state["actions"]["positions"], {})
        instance = state["graph"]["variable_cards"][""][0]
        self.assertNotIn("x", instance)
        self.assertNotIn("y", instance)

    def test_adjacent_writer_and_reader_share_a_variable_column(self):
        variables = {"user": "Alice"}
        actions = [
            {"id": "a1", "name": "Set_Variable",
             "assignment": "user = 'Alice'"},
            {"id": "a2", "name": "Open_URL", "url": "@user"},
            {"id": "a3", "name": "Open_URL", "url": "@user"},
        ]
        graph = build_graph(actions, variables, reg.from_values(variables))
        level = build_level(graph, "", (), variable_cards=True)
        layout = layout_level(level)
        cards = [card for card in level.cards.values()
                 if card.kind == "variable" and card.variable == "user"]
        self.assertEqual(len(cards), 2)
        shared = next(card for card in cards if card.grid_col == 1)
        self.assertEqual((shared.grid_row, shared.grid_col), (0, 1))
        edges = [edge for edge in level.data_edges if edge.root == "user"]
        self.assertIn(("a1", shared.id, "in"),
                      {(edge.src, edge.dst, edge.dst_key[0])
                       for edge in edges})
        self.assertIn((shared.id, "a2", "out"),
                      {(edge.src, edge.dst, edge.src_key[0])
                       for edge in edges})
        box = layout.boxes[shared.id]
        self.assertGreater(box.x, layout.boxes["a1"].right)
        self.assertLess(box.x, layout.boxes["a2"].x)
        self.assertEqual(layout.boxes["a1"].y, layout.boxes["a2"].y)
        later = next(card for card in cards if card.grid_col == 2)
        self.assertTrue(later.auto)
        self.assertIn((later.id, "a3"), {(edge.src, edge.dst)
                                        for edge in edges})

    def test_four_actions_and_five_variable_columns_in_a_row(self):
        variables = {"seed": 1, "x": 1, "mid": 1, "y": 1,
                     "tail": 1, "z": 1}
        actions = [
            {"id": "a1", "name": "Set_Variable", "assignment": "x = @seed"},
            {"id": "a2", "name": "Set_Variable", "assignment": "mid = @x"},
            {"id": "a3", "name": "Set_Variable", "assignment": "y = @mid"},
            {"id": "a4", "name": "Set_Variable", "assignment": "tail = @y"},
            {"id": "a5", "name": "Set_Variable", "assignment": "z = 'c'"},
        ]
        graph = build_graph(actions, variables, reg.from_values(variables))
        level = build_level(graph, "", (), variable_cards=True)
        layout = layout_level(level)
        cards = [card for card in level.cards.values()
                 if card.kind == "variable" and card.grid_row == 0]
        by_column = {card.grid_col: card for card in cards}
        self.assertEqual(set(by_column), {0, 1, 2, 3, 4})
        for column in range(4):
            action = layout.boxes[f"a{column + 1}"]
            self.assertEqual(action.y, layout.boxes["a1"].y)
            self.assertLess(layout.boxes[by_column[column].id].x,
                            action.x)
            self.assertGreater(layout.boxes[by_column[column + 1].id].x,
                               action.right)
        self.assertGreater(layout.boxes["a5"].y, layout.boxes["a4"].bottom)
        self.assertGreater(layout.boxes["a5"].y, layout.boxes["a4"].y)

    def test_actions_inside_a_branch_get_their_own_variable_cards(self):
        variables = {"x": 1, "y": 2}
        actions = [
            {"id": "a1", "name": "Set_Variable", "assignment": "x = 1"},
            {"id": "a2", "name": "If_Condition", "condition": "@x == 1",
             "children": [
                 {"id": "a3", "name": "Set_Variable",
                  "assignment": "y = @x"},
                 {"id": "a4", "name": "Set_Variable",
                  "assignment": "x = @y"},
             ]},
            {"id": "a5", "name": "Else_Block", "children": []},
        ]
        graph = build_graph(actions, variables, reg.from_values(variables))
        level = build_level(graph, "", (), variable_cards=True)
        layout = layout_level(level)
        edge = next(edge for edge in level.data_edges
                    if edge.dst == "a3" and edge.root == "x")
        card = level.cards[edge.src]
        self.assertEqual(card.kind, "variable")
        self.assertNotEqual(card.id, "v:x")
        self.assertEqual((card.grid_row, card.grid_col), (0, 2))
        self.assertLess(abs(layout.boxes[card.id].x
                            - layout.boxes["a3"].x),
                        layout.boxes["a3"].w + 100)

    def test_a_branch_never_makes_a_row_wider_than_four_actions(self):
        variables = {"x": 1}
        actions = [
            {"id": "a1", "name": "Set_Variable", "assignment": "x = 1"},
            {"id": "a2", "name": "If_Condition", "condition": "@x",
             "children": [
                 {"id": "a3", "name": "Set_Variable", "assignment": "x = 2"},
                 {"id": "a4", "name": "Set_Variable", "assignment": "x = 3"},
                 {"id": "a5", "name": "Set_Variable", "assignment": "x = 4"},
             ]},
            {"id": "a6", "name": "Else_Block", "children": [
                {"id": "a7", "name": "Set_Variable", "assignment": "x = 5"},
            ]},
            {"id": "a8", "name": "Set_Variable", "assignment": "x = 6"},
            {"id": "a9", "name": "Set_Variable", "assignment": "x = 7"},
            {"id": "a10", "name": "Set_Variable", "assignment": "x = 8"},
        ]
        graph = build_graph(actions, variables, reg.from_values(variables))
        level = build_level(graph, "", (), variable_cards=True)
        layout = layout_level(level)
        rows = {}
        for card in level.cards.values():
            if card.kind not in ("action", "block", "branch"):
                continue
            box = layout.boxes[card.id]
            rows.setdefault(round(box.y), set()).add(round(box.x))
        self.assertLessEqual(max(len(columns) for columns in rows.values()), 4)

    def test_variable_cards_stack_with_three_pixel_gaps(self):
        variables = {"x": 1, "y": 2, "z": 3, "total": 0}
        actions = [{"id": "a1", "name": "Set_Variable",
                    "assignment": "total = @x + @y + @z"}]
        graph = build_graph(actions, variables, reg.from_values(variables))
        level = build_level(graph, "", (), variable_cards=True)
        layout = layout_level(level)
        cards = [card for card in level.cards.values()
                 if card.kind == "variable" and card.grid_row == 0
                 and card.grid_col == 0]
        self.assertEqual(len(cards), 3)
        boxes = sorted((layout.boxes[card.id] for card in cards),
                       key=lambda box: box.y)
        self.assertEqual(len({round(box.x + box.w / 2, 6)
                              for box in boxes}), 1)
        for first, second in zip(boxes, boxes[1:]):
            self.assertEqual(round(second.y - first.bottom), 3)
        action = layout.boxes["a1"]
        stack_centre = (boxes[0].y + boxes[-1].bottom) / 2
        self.assertAlmostEqual(stack_centre, action.y + action.h / 2)

    def test_variable_column_follows_the_order_of_its_wire_ends(self):
        variables = {"alpha": 1, "beta": 2, "gamma": 3, "total": 0}
        actions = [{"id": "a1", "name": "Set_Variable",
                    "assignment": "total = @gamma + @beta + @alpha"}]
        graph = build_graph(actions, variables, reg.from_values(variables))
        level = build_level(graph, "", (), variable_cards=True)
        layout = layout_level(level)
        pairs = []
        for edge in level.data_edges:
            if edge.dst != "a1" or edge.root not in variables:
                continue
            target_y = layout.anchors[(edge.dst, edge.dst_key)][1]
            source = layout.boxes[level.cards[edge.src].id]
            pairs.append((target_y, source.y))
        pairs.sort()
        self.assertEqual([source_y for _target_y, source_y in pairs],
                         sorted(source_y for _target_y, source_y in pairs))

    def test_moving_a_variable_card_does_not_reflow_the_layout(self):
        variables = {"user": "Alice", "count": 2, "total": 0}
        actions = [
            {"id": "a1", "name": "Set_Variable",
             "assignment": "user = 'Alice'"},
            {"id": "a2", "name": "Open_URL", "url": "@user"},
            {"id": "a3", "name": "Set_Variable", "assignment": "count = 2"},
            {"id": "a4", "name": "Set_Variable", "assignment": "total = @count"},
        ]
        graph = build_graph(actions, variables, reg.from_values(variables))
        level = build_level(graph, "", (), variable_cards=True)
        before = layout_level(level)
        card = next(card for card in level.cards.values()
                    if card.kind == "variable"
                    and card.grid_row == 0 and card.grid_col == 1)
        after = layout_level(level, positions={card.id: [1200, 900]})
        moved = after.boxes[card.id]
        self.assertEqual((moved.x, moved.y), (1200, 900))
        for card_id, box in before.boxes.items():
            if card_id == card.id:
                continue
            other = after.boxes[card_id]
            self.assertEqual(
                (other.x, other.y, other.w, other.h),
                (box.x, box.y, box.w, box.h), card_id)

    def test_child_rows_are_capped(self):
        value = {f"key{index}": index for index in range(40)}
        level, _layout = scene({"user": value})
        rows = [row for row in _layout.rows["v:user"]
                if row.output is not None]
        self.assertLessEqual(len(rows), 13)

    def test_expanded_child_rows_are_capped(self):
        value = {f"key{index}": index for index in range(40)}
        graph = build_graph([], {"user": value},
                            reg.from_values({"user": value}))
        level = build_level(graph, "", ("user",))
        layout = layout_level(level)
        rows = [row for row in layout.rows["v:user"]
                if row.output is not None]
        self.assertLessEqual(len(rows), 14)
        self.assertTrue(any(row.more for row in layout.rows["v:user"]))

    def test_an_expanded_dictionary_shows_every_entry(self):
        variables = {"user": {"name": "Alice", "age": 30}}
        actions = [
            {"id": "a1", "name": "Set_Variable",
             "assignment": "user = {'name': 'Alice', 'age': 30}"},
            {"id": "a2", "name": "Open_URL", "url": "@user.name"},
        ]
        graph = build_graph(actions, variables,
                            reg.from_values(variables))
        level = build_level(graph, "", ("user",))
        card = level.cards["v:user"]
        self.assertTrue(card.inputs[0].expanded)
        self.assertEqual([child.path for child in card.inputs[0].children],
                         [("name",), ("age",)])
        self.assertEqual([child.path for child in card.outputs[0].children],
                         [("name",), ("age",)])
        # A wire that names one entry ends at that entry's own pin.
        self.assertTrue(any(edge.dst_key[2] == ("name",)
                            for edge in level.data_edges
                            if edge.root == "user"))

    def test_a_collapsed_dictionary_keeps_the_whole_value_pin(self):
        variables = {"user": {"name": "Alice", "age": 30}}
        graph = build_graph([], variables, reg.from_values(variables))
        level = build_level(graph, "")
        card = level.cards["v:user"]
        self.assertFalse(card.inputs[0].expanded)
        self.assertEqual(card.inputs[0].children, [])
        self.assertEqual(card.inputs[0].parts, 2)

    def test_naming_a_variable_expands_every_instance_of_its_card(self):
        variables = {"user": {"name": "Alice", "age": 30}}
        instance = {"id": "user_copy", "variable": "user",
                    "x": 100, "y": 200, "expanded_paths": []}
        graph = build_graph([], variables, reg.from_values(variables))
        level = build_level(graph, "", ("user",), [instance])
        for card_id in ("v:user", "user_copy"):
            card = level.cards[card_id]
            # The whole-value parent pin stays, next to the child pins.
            self.assertIsNotNone(card.port("in", "user", ()))
            self.assertIsNotNone(card.port("out", "user", ()))
            self.assertTrue(card.inputs[0].expanded, card_id)
            self.assertEqual(
                [child.path for child in card.inputs[0].children],
                [("name",), ("age",)])
            self.assertEqual(
                [child.path for child in card.outputs[0].children],
                [("name",), ("age",)])

    def test_only_the_named_card_instance_expands(self):
        variables = {"user": {"name": "Alice", "age": 30}}
        instance = {"id": "user_copy", "variable": "user",
                    "x": 100, "y": 200, "expanded_paths": []}
        graph = build_graph([], variables, reg.from_values(variables))
        for open_id, closed_id in (("v:user", "user_copy"),
                                   ("user_copy", "v:user")):
            with self.subTest(open=open_id):
                level = build_level(
                    graph, "", (), [instance], expanded_cards=(open_id,))
                opened = level.cards[open_id]
                closed = level.cards[closed_id]
                self.assertTrue(opened.inputs[0].expanded)
                self.assertTrue(opened.outputs[0].expanded)
                self.assertEqual(
                    [child.path for child in opened.inputs[0].children],
                    [("name",), ("age",)])
                self.assertFalse(closed.inputs[0].expanded)
                self.assertFalse(closed.outputs[0].expanded)
                self.assertEqual(closed.inputs[0].children, [])
                self.assertEqual(closed.outputs[0].children, [])

    def test_an_alias_does_not_expand_until_asked(self):
        variables = {"user": {"name": "Alice", "age": 30}}
        instance = {"id": "user_copy", "variable": "user",
                    "x": 100, "y": 200, "expanded_paths": []}
        graph = build_graph([], variables, reg.from_values(variables))
        level = build_level(graph, "", (), [instance])
        card = level.cards["user_copy"]
        self.assertEqual(card.inputs[0].parts, 2)
        self.assertEqual(card.inputs[0].children, [])

    def test_a_hidden_primary_card_leaves_its_saved_alias(self):
        variables = {"user": "Alice"}
        instance = {"id": "user_copy", "variable": "user",
                    "x": 100, "y": 200, "expanded_paths": []}
        graph = build_graph([], variables, reg.from_values(variables))
        level = build_level(graph, "", (), [instance], hidden_cards=["v:user"],
                            variable_cards=True)
        self.assertNotIn("v:user", level.cards)
        self.assertIn("user_copy", level.cards)

    def test_a_port_binding_draws_a_wire_on_the_chosen_instance(self):
        variables = {"user": "Alice"}
        actions = [
            {"id": "a1", "name": "Set_Variable",
             "assignment": "user = 'Alice'"},
            {"id": "a2", "name": "Open_URL", "url": "@user"},
        ]
        graph = build_graph(actions, variables,
                            reg.from_values(variables))
        instances = [{"id": "user_copy", "variable": "user",
                      "x": 300, "y": 40, "expanded_paths": []}]
        bindings = {"in:user": "user_copy", "out:user": "user_copy"}
        level = build_level(graph, "", (), instances, bindings,
                            variable_cards=True)
        edges = [(edge.src, edge.dst) for edge in level.data_edges
                 if edge.root == "user"]
        self.assertIn(("a1", "user_copy"), edges)
        self.assertIn(("user_copy", "a2"), edges)
        self.assertNotIn(("a1", "v:user"), edges)
        self.assertNotIn(("v:user", "a2"), edges)

    def test_each_wire_can_use_its_own_instance(self):
        from webstudio.graph.level import wire_binding_key
        from webstudio.graph.model import IN

        variables = {"user": "Alice"}
        actions = [
            {"id": "a1", "name": "Set_Variable",
             "assignment": "user = 'Alice'"},
            {"id": "a2", "name": "Open_URL", "url": "@user"},
            {"id": "a3", "name": "Open_URL", "url": "@user"},
        ]
        graph = build_graph(actions, variables, reg.from_values(variables))
        writer_edge = next(edge for edge in graph.data_edges
                           if edge.src == "a1" and edge.dst == "@variables")
        reader_edge = next(edge for edge in graph.data_edges
                           if edge.dst == "a2")
        bindings = {
            wire_binding_key(IN, "user", (),
                             writer_edge.src, writer_edge.src_key): "user_copy",
            wire_binding_key("out", "user", (),
                             reader_edge.dst, reader_edge.dst_key): "user_other",
        }
        instances = [
            {"id": "user_copy", "variable": "user", "x": 0, "y": 0,
             "expanded_paths": []},
            {"id": "user_other", "variable": "user", "x": 0, "y": 0,
             "expanded_paths": []},
        ]
        level = build_level(graph, "", (), instances, bindings,
                            variable_cards=True)
        edges = {(edge.src, edge.dst) for edge in level.data_edges
                 if edge.root == "user"}
        self.assertIn(("a1", "user_copy"), edges)
        self.assertIn(("user_other", "a2"), edges)
        self.assertIn(("auto:user:r0:c2", "a3"), edges)
        self.assertNotIn(("a1", "user_other"), edges)
        self.assertNotIn(("v:user", "a2"), edges)

    def test_a_saved_card_for_a_transient_is_not_rebuilt(self):
        from webstudio.variables import library

        actions = [{"id": "a1", "name": "Assert_Value",
                    "expression": "@typed > 0"}]
        registry = library.reconcile(actions, [], {})
        graph = build_graph(actions, {}, registry)
        instance = {"id": "typed_copy", "variable": "typed",
                    "x": 1, "y": 2, "expanded_paths": []}
        level = build_level(graph, "", (), [instance])
        self.assertNotIn("typed_copy", level.cards)
        self.assertFalse(any(
            getattr(card, "variable", "") == "typed"
            for card in level.cards.values()))

    def test_cards_round_trip_through_view_state(self):
        state = vs.empty_document()
        state["graph"]["variable_cards"][""] = [{
            "id": "user_copy", "variable": "user", "x": 5, "y": 6,
            "expanded_paths": [],
        }]
        level, _layout = scene({"user": "Alice"},
                               vs.cards_for(state))
        self.assertIn("user_copy", level.cards)


if __name__ == "__main__":
    unittest.main()
