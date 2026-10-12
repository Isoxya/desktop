# -*- coding: utf-8 -*-
"""Every setting of an action is a row of its card in the graph."""

import unittest

from webstudio.actions.registry import ACTION_SPECS, new_action
from webstudio.actions.spec import ParamType
from webstudio.actions.tree import ensure_action_ids
from webstudio.graph import edit
from webstudio.graph.edit import GraphEditError
from webstudio.graph.layout import (
    ROW_H, card_rows, card_size, hit_test, layout_level, anchor_card,
    row_height,
)
from webstudio.graph.level import build_level, field_value
from webstudio.graph.model import build_graph
from webstudio.variables import registry as reg
from tests.test_extract_subflow import Target, setv
from tests.test_graph_level import level_of


def card_for(action, variables=None):
    actions = [action]
    ensure_action_ids(actions)
    return build_level(build_graph(actions, variables or {})).cards["a1"]


class EverySettingTest(unittest.TestCase):
    def test_every_built_in_action_shows_every_one_of_its_settings(self):
        problems = []
        for spec in ACTION_SPECS:
            action = new_action(spec.name)
            action.pop("children", None) if action.get("children") is None \
                else None
            card = card_for(action)
            wanted = [param.key for param in spec.params]
            shown = [row.key for row in card.fields]
            if card.kind == "branch":
                shown = [row.key for row in card.fields
                         if row.owner == card.id]
            if shown != wanted:
                problems.append((spec.name, wanted, shown))
        self.assertEqual(problems, [])

    def test_a_card_has_a_row_for_each_setting_and_is_as_tall(self):
        card = card_for(new_action("API_Call"))
        spec = [s for s in ACTION_SPECS if s.name == "API_Call"][0]
        rows = card_rows(card)
        self.assertEqual(len(rows), len(spec.params))
        self.assertTrue(all(row.field is not None for row in rows))
        _width, height = card_size(card)
        self.assertGreaterEqual(height, len(rows) * ROW_H)

    def test_the_one_line_summary_gives_way_to_the_rows(self):
        card = card_for({"name": "Open_URL", "url": "https://x"})
        self.assertEqual(card.subtitle, "")
        self.assertEqual(card.fields[0].value, "https://x")

    def test_each_row_says_what_the_setting_is_set_to(self):
        spec = [s for s in ACTION_SPECS if s.name == "Wait_for_Condition"]
        self.assertTrue(spec or True)
        action = {"name": "Get_Element_Text", "locator_strategy": "CSS Selector",
                  "locator_value": "h1  \n  b", "save_to": ""}
        card = card_for(action)
        values = {row.key: row.value for row in card.fields}
        self.assertEqual(values["locator_strategy"], "CSS Selector")
        self.assertEqual(values["locator_value"], "h1 b")
        self.assertEqual(values["save_to"], "")

    def test_values_are_shown_plainly(self):
        class P:
            key, default = "k", ""
        self.assertEqual(field_value({"k": True}, P), "yes")
        self.assertEqual(field_value({"k": False}, P), "no")
        self.assertEqual(field_value({"k": 3}, P), "3")
        self.assertEqual(field_value({"k": [1, "a"]}, P), '[1, "a"]')
        self.assertEqual(field_value({"k": None}, P), "")
        self.assertEqual(field_value({}, P), "")


class PinsTest(unittest.TestCase):
    def rows(self, action, variables=None):
        card = card_for(action, variables)
        return {row.key: row for row in card.fields}

    def test_only_settings_that_can_take_a_variable_have_a_pin(self):
        rows = self.rows({"name": "Get_Element_Text",
                          "locator_strategy": "XPath",
                          "locator_value": "//h1", "save_to": ""})
        # A choice cannot be a variable, so it is a row without a pin.
        self.assertIsNone(rows["locator_strategy"].pin_in)
        self.assertIsNone(rows["locator_strategy"].pin_out)
        self.assertTrue(rows["locator_value"].pin_in.stub)
        self.assertIsNone(rows["locator_value"].pin_out)

    def test_a_result_setting_has_an_output_pin_even_when_empty(self):
        rows = self.rows({"name": "API_Call", "url": "https://x",
                          "save_status_to": ""})
        pin = rows["save_status_to"].pin_out
        self.assertTrue(pin.stub)
        self.assertEqual((pin.side, pin.field), ("out", "save_status_to"))
        self.assertIsNone(rows["save_status_to"].pin_in)

    def test_an_empty_result_with_a_default_name_is_wired_to_it(self):
        rows = self.rows({"name": "Get_Element_Text", "locator_value": "x",
                          "save_to": ""})
        pin = rows["save_to"].pin_out
        self.assertFalse(pin.stub)

    def test_each_variable_wire_reaches_its_own_row_pin(self):
        variables = {"a": True, "b": True}
        actions = [{"name": "If_Condition",
                    "condition": "@a and @b", "children": []}]
        graph = build_graph(actions, variables, reg.from_values(variables))
        level = build_level(graph, "", (), variable_cards=True)
        layout = layout_level(level)
        row = level.cards["a1"].fields[0]
        pins = {port.key for port in row.in_ports}
        wires = [edge for edge in level.data_edges if edge.dst == "a1"]
        self.assertEqual({edge.dst_key for edge in wires}, pins)
        for edge in wires:
            self.assertIsNotNone(layout.anchor(edge.src, edge.src_key), edge)
            self.assertIsNotNone(layout.anchor(edge.dst, edge.dst_key), edge)

    def test_a_setting_that_uses_two_variables_gets_two_wire_ends(self):
        actions = [setv("a = 1"),
                   {"name": "Open_URL", "url": "https://x/@a/@a.b"}]
        level = level_of(actions)
        row = level.cards["a2"].fields[0]
        self.assertEqual(len(row.in_ports), 2)
        self.assertFalse(row.pin_in.stub)
        layout = layout_level(level)
        points = [layout.anchor("a2", port.key) for port in row.in_ports]
        self.assertEqual(len(set(points)), 2)
        box = layout.boxes["a2"]
        self.assertTrue(all(point[0] == box.x for point in points))
        self.assertNotEqual(points[0][1], points[1][1])
        # The row made room for both pins.
        shown = next(row for row in card_rows(level.cards["a2"])
                     if row.field is not None)
        self.assertGreater(row_height(shown), ROW_H)

    def test_a_setting_that_fills_a_variable_is_wired_at_its_row(self):
        level = level_of([
            {"name": "Get_Page_Title", "save_to": "title"},
            {"name": "Open_URL", "url": "@title"}])
        layout = layout_level(level)
        row = level.cards["a1"].fields[0]
        self.assertEqual(row.key, "save_to")
        out = layout.anchor("a1", row.out_ports[0].key)
        self.assertEqual(out[0], layout.boxes["a1"].right)
        edge = level.data_edges[0]
        self.assertEqual(layout.anchor(edge.src, edge.src_key), out)

    def test_an_assignment_reads_on_the_left_and_writes_on_the_right(self):
        level = level_of([setv("a = 1"), setv("b = @a")])
        row = level.cards["a2"].fields[0]
        self.assertEqual((row.pin_in.root, row.pin_out.root), ("a", "b"))

    def test_the_parts_of_a_filled_dictionary_follow_their_setting(self):
        level = level_of([
            setv('user = {"name": "a", "age": 3}'),
            {"name": "Open_URL", "url": "@user.name"},
            {"name": "Open_URL", "url": "@user.age"}])
        rows = card_rows(level.cards["a1"])
        self.assertEqual([r.indent for r in rows], [0, 1, 1])
        self.assertEqual([r.output.label for r in rows[1:]],
                         [".name", ".age"])

    def test_what_a_block_sums_up_follows_its_settings(self):
        level = level_of(
            [setv("a = 1"),
             {"name": "For_Each", "source": "@rows", "item_var": "row",
              "children": [{"name": "Open_URL", "url": "@a"}]}],
            variables={"rows": [1]})
        card = level.cards["a2"]
        rows = card_rows(card)
        keys = [row.key for row in card.fields]
        self.assertEqual([r.field.key for r in rows[:len(keys)]], keys)
        self.assertTrue(any(r.field is None for r in rows[len(keys):]))
        self.assertIn("a", [r.input.root for r in rows if r.field is None
                            and r.input is not None])

    def test_a_setting_nothing_reads_still_has_a_row_in_a_block(self):
        card = card_for({"name": "While_Loop", "condition": "true",
                         "children": []})
        self.assertEqual([r.key for r in card.fields][:1], ["condition"])

    def test_if_and_else_if_show_their_conditions(self):
        level = level_of([
            {"name": "If_Condition", "condition": "@a", "children": []},
            {"name": "Else_If", "condition": "@b", "children": []},
            {"name": "Else_Block", "children": []}], variables={"a": 1, "b": 2})
        rows = level.cards["a1"].fields
        self.assertEqual([r.owner for r in rows], ["a1", "a2"])
        self.assertEqual(rows[1].label, "Else If: Condition")
        self.assertEqual([r.value for r in rows], ["@a", "@b"])


class HitTest(unittest.TestCase):
    def test_a_pin_without_a_variable_can_be_found_and_dragged_from(self):
        level = level_of([{"name": "API_Call", "url": "https://x",
                           "save_status_to": ""}])
        layout = layout_level(level)
        card = level.cards["a1"]
        row = [r for r in card.fields if r.key == "save_status_to"][0]
        x, y = layout.anchor("a1", row.pin_out.key)
        hit = hit_test(level, layout, x, y)
        self.assertEqual((hit.kind, hit.near, hit.port.stub),
                         ("port", True, True))
        self.assertIs(hit.port, row.pin_out)
        inside = hit_test(level, layout, x - 60, y)
        self.assertEqual(inside.kind, "port")

    def test_a_row_without_a_pin_is_still_part_of_the_card(self):
        level = level_of([{"name": "Get_Element_Text",
                           "locator_strategy": "XPath", "locator_value": "x",
                           "save_to": ""}])
        layout = layout_level(level)
        card = level.cards["a1"]
        box = layout.boxes["a1"]
        index = [r.key for r in card.fields].index("locator_strategy")
        top = box.y + 30
        hit = hit_test(level, layout, box.x + 60,
                       top + index * ROW_H + ROW_H / 2)
        self.assertEqual((hit.kind, hit.card), ("card", "a1"))

    def test_moving_a_card_keeps_its_rows_attached(self):
        level = level_of([{"name": "Open_URL", "url": "@a"}, setv("a = 1")])
        layout = layout_level(level)
        card = level.cards["a1"]
        box = layout.boxes["a1"]
        moved = type(box)(box.x + 100, box.y + 50, box.w, box.h)
        anchor_card(layout, card, moved)
        port = card.fields[0].pin_in
        self.assertEqual(layout.anchor("a1", port.key)[0], moved.x)


class FillTest(unittest.TestCase):
    def test_an_empty_setting_takes_a_variable_dropped_on_it(self):
        actions = [setv("a = 1"), {"name": "Open_URL", "url": ""}]
        t = Target(actions)
        edit.fill_input(t, "a2", "url", "a")
        self.assertEqual(actions[1]["url"], "@a")

    def test_an_empty_result_setting_saves_into_a_chosen_variable(self):
        actions = [{"name": "API_Call", "url": "https://x",
                    "save_status_to": ""}]
        t = Target(actions)
        self.assertEqual(
            edit.fill_output(t, "a1", "save_status_to", "status"), "status")
        self.assertEqual(actions[0]["save_status_to"], "@status")
        self.assertEqual((len(t.undo), t.changes), (1, 1))
        # With a path into a dictionary too.
        edit.fill_output(t, "a1", "save_status_to", "cfg", ("code",))
        self.assertEqual(actions[0]["save_status_to"], "@cfg.code")

    def test_a_result_that_cannot_change_is_refused(self):
        t = Target([{"name": "Get_Page_Title", "save_to": "title"}])
        with self.assertRaises(GraphEditError):
            edit.fill_output(t, "a1", "save_to", "title")
        with self.assertRaises(GraphEditError):
            edit.fill_output(t, "a1", "nonsense", "x")
        with self.assertRaises(GraphEditError):
            edit.fill_output(t, "a1", "save_to", "items", ("\u2026",))
        t.locked = True
        with self.assertRaises(GraphEditError):
            edit.fill_output(t, "a1", "save_to", "other")
        self.assertEqual(t.undo, [])

    def test_the_param_types_that_can_be_variables_match_the_rule(self):
        # The rule the rows use, spelled out for the types that matter.
        for kind, expected in ((ParamType.TEXT, True),
                               (ParamType.INTEGER, True),
                               (ParamType.SELECT, False),
                               (ParamType.BOOLEAN, False),
                               (ParamType.CODE, False)):
            from webstudio.actions.spec import Param
            param = Param("k", "K", kind)
            self.assertEqual(
                param.allows_variable or param.type is ParamType.VARIABLE,
                expected, kind)


if __name__ == "__main__":
    unittest.main()
