# -*- coding: utf-8 -*-
"""One canvas of the graph: its cards, the paths of an If, the variables
summed up on a block, where cards go, and every change the graph can make."""

import unittest

from webstudio.actions.tree import ensure_action_ids
from webstudio.graph import edit
from webstudio.graph import ports
from webstudio.graph import view_state as vs
from webstudio.graph.edit import GraphEditError
from webstudio.graph.layout import (
    FLOW_IN, H_GAP, MARGIN, hit_test, layout_level, menu_rect,
    pin_anchor_key,
)
from webstudio.graph.level import (
    END, IMPLICIT_ELSE, INPUTS, NEXT, OUTPUTS, SOURCE, START, build_level,
)
from webstudio.graph.model import build_graph
from webstudio.graph.refs import Access
from webstudio.graph.rewire import (
    RewireError, fill_param, fillable_params, reference_text,
    replace_in_expression, replace_in_text, rewrite_param,
)
from webstudio.variables import registry as reg


def setv(assignment):
    return {"name": "Set_Variable", "assignment": assignment}


def iff(condition, *children):
    return {"name": "If_Condition", "condition": condition,
            "children": list(children)}


def elsewhere(*children):
    return {"name": "Else_Block", "children": list(children)}


def elseif(condition, *children):
    return {"name": "Else_If", "condition": condition,
            "children": list(children)}


def loop(*children, source="@rows"):
    return {"name": "For_Each", "source": source, "item_var": "row",
            "children": list(children)}


def level_of(actions, container="", variables=None):
    return build_level(build_graph(actions, variables), container)


def flow(level):
    return sorted((e.src, e.dst, e.kind) for e in level.flow_edges)


def wires(level, root=None):
    return sorted((e.src, e.dst) for e in level.data_edges
                  if root is None or e.root == root)


class IfCardTest(unittest.TestCase):
    def build(self, *middle):
        return level_of([setv("x = 1"), *middle, setv("z = @f")])

    def test_if_and_else_are_one_card_with_a_path_for_each(self):
        level = self.build(iff("@x == 1", setv("f = 1")),
                           elsewhere(setv("f = 2")))
        self.assertEqual([c.kind for c in level.cards.values()],
                         ["start", "action", "branch", "action", "action",
                          "action", "end"])
        card = level.cards["a2"]
        self.assertEqual([p.label for p in card.pins], ["then", "else"])
        self.assertEqual([m.name for m in card.members],
                         ["If_Condition", "Else_Block"])

    def test_an_if_without_else_still_has_two_paths(self):
        level = self.build(iff("@x == 1", setv("f = 1")))
        pins = level.cards["a2"].pins
        self.assertEqual([p.label for p in pins], ["then", "else"])
        self.assertEqual(pins[1].key, IMPLICIT_ELSE)

    def test_else_if_gets_its_own_path_in_the_middle(self):
        level = self.build(iff("@x == 1"), elseif("@x == 2"), elsewhere())
        self.assertEqual([p.label for p in level.cards["a2"].pins],
                         ["then", "else if", "else"])

    def test_each_path_leads_to_what_it_holds_and_they_join_afterwards(self):
        level = self.build(iff("@x == 1", setv("f = 1")),
                           elsewhere(setv("f = 2")))
        self.assertEqual(flow(level), sorted([
            (START, "a1", NEXT), ("a1", "a2", NEXT),
            ("a2", "a3", "a2"), ("a2", "a5", "a4"),
            ("a3", "a6", NEXT), ("a5", "a6", NEXT),
            ("a6", END, NEXT)]))

    def test_an_empty_path_goes_straight_on(self):
        level = self.build(iff("@x == 1", setv("f = 1")))
        self.assertIn(("a2", "a4", IMPLICIT_ELSE), flow(level))
        self.assertIn(("a3", "a4", NEXT), flow(level))

    def test_the_conditions_of_every_path_are_read_by_the_card(self):
        level = self.build(iff("@x == 1"), elseif("@y == 2"))
        self.assertEqual([p.label for p in level.cards["a2"].inputs],
                         ["x", "y"])

    def test_else_blocks_are_not_cards_of_their_own(self):
        level = self.build(iff("@x == 1"), elsewhere())
        self.assertNotIn("a3", level.cards)

    def test_a_block_inside_a_path_is_still_a_block_card(self):
        level = self.build(iff("@x == 1", loop(setv("f = @row"))))
        self.assertEqual(level.cards["a3"].kind, "block")
        self.assertTrue(level.cards["a3"].openable)
        self.assertEqual(level.card_for("a4"), "a3")


class ActionGroupCardTest(unittest.TestCase):
    def test_a_group_is_a_block_card_with_an_open_button(self):
        level = level_of([
            {"name": "Action_Group", "note": "Login",
             "children": [setv("a = 1")]}])
        card = level.cards["a1"]
        self.assertEqual(card.kind, "block")
        self.assertTrue(card.openable)
        self.assertEqual(level.card_for("a2"), "a1")

    def test_a_group_without_children_is_still_a_block(self):
        level = level_of([{"name": "Action_Group", "note": "Empty"}])
        card = level.cards["a1"]
        self.assertEqual(card.kind, "block")
        self.assertTrue(card.openable)

    def test_a_group_between_try_and_catch_is_a_card(self):
        level = level_of([
            {"name": "Try_Catch", "children": [setv("a = 1")]},
            {"name": "Action_Group", "note": "Between",
             "children": [setv("b = 2")]},
            {"name": "Catch_Block", "children": []}])
        self.assertEqual([c.kind for c in level.cards.values()],
                         ["start", "block", "block", "block", "end"])
        self.assertEqual(flow(level), sorted([
            (START, "a1", NEXT), ("a1", "a3", NEXT),
            ("a3", "a5", NEXT), ("a5", END, NEXT)]))
        self.assertTrue(level.cards["a3"].openable)
        self.assertEqual(level.card_for("a4"), "a3")
        inside = level_of([
            {"name": "Try_Catch", "children": [setv("a = 1")]},
            {"name": "Action_Group", "note": "Between",
             "children": [setv("b = 2")]},
            {"name": "Catch_Block", "children": []}], "a3")
        self.assertIn("a4", inside.cards)


class BlockCardTest(unittest.TestCase):
    ACTIONS = [setv('user = {"n": 1}'),
               loop(setv("acc = @acc + @row"),
                    {"name": "Open_URL", "url": "@user.n"}),
               setv("z = @acc")]

    def test_a_block_is_one_card_with_an_open_button(self):
        level = level_of(self.ACTIONS, variables={"rows": [1]})
        card = level.cards["a2"]
        self.assertEqual((card.kind, card.openable), ("block", True))
        self.assertNotIn("a3", level.cards)
        self.assertEqual(level.card_for("a4"), "a2")

    def test_what_the_inside_uses_and_gives_is_summed_on_the_card(self):
        level = level_of(self.ACTIONS, variables={"rows": [1]})
        card = level.cards["a2"]
        # One pin for each variable, not for each part of it.
        self.assertEqual({p.label for p in card.inputs},
                         {"rows", "user", "acc"})
        self.assertIn("acc", {p.label for p in card.outputs})
        self.assertEqual(wires(level, "acc"), [("a2", "a5")])
        self.assertEqual(wires(level, "user"), [("a1", "a2")])
        self.assertEqual(wires(level, "rows"), [(SOURCE, "a2")])

    def test_a_variable_set_only_inside_is_unresolved_on_the_card(self):
        level = level_of(self.ACTIONS, variables={"rows": [1]})
        acc = [p for p in level.cards["a2"].inputs if p.root == "acc"][0]
        self.assertTrue(acc.unresolved)
        self.assertGreaterEqual(level.unresolved, 1)

    def test_an_opened_block_shows_its_inside_with_boundary_cards(self):
        level = level_of(self.ACTIONS, "a2", {"rows": [1]})
        self.assertEqual(level.crumbs, [("", "Project"), ("a2", "For Each")])
        self.assertEqual(set(level.cards),
                         {START, END, INPUTS, OUTPUTS, "a3", "a4"})
        self.assertEqual({p.label for p in level.cards[INPUTS].outputs},
                         {"row", "user"})
        self.assertEqual([p.label for p in level.cards[OUTPUTS].inputs],
                         ["acc"])
        self.assertEqual(flow(level), sorted([
            (START, "a3", NEXT), ("a3", "a4", NEXT),
            ("a4", END, NEXT)]))
        self.assertEqual(wires(level, "row"), [(INPUTS, "a3")])
        self.assertEqual(wires(level, "acc"), [("a3", OUTPUTS), ("a3", "a3")])

    def test_a_block_shows_values_that_cross_its_border_on_cards(self):
        variables = {"state": {"cursor": 0}, "settings": {"url": ""}}
        actions = [{"name": "While_Loop",
                    "condition": "@state.cursor < 3", "children": [
                        setv("state.cursor = @settings.url")]}]
        graph = build_graph(actions, variables, reg.from_values(variables))
        level = build_level(graph, "", (), variable_cards=True)
        card = level.cards["a1"]
        self.assertIn("settings", {port.root for port in card.inputs})
        self.assertIn("state", {port.root for port in card.outputs})
        layout = layout_level(level)
        self.assertIsNotNone(layout.anchor("a1", ("out", "state", ())))
        for edge in level.data_edges:
            self.assertIsNotNone(layout.anchor(edge.src, edge.src_key), edge)
            self.assertIsNotNone(layout.anchor(edge.dst, edge.dst_key), edge)

    def test_the_project_variables_card_is_only_on_the_top_canvas(self):
        top = level_of(self.ACTIONS, "", {"rows": [1]})
        inside = level_of(self.ACTIONS, "a2", {"rows": [1]})
        self.assertIn(SOURCE, top.cards)
        self.assertNotIn(SOURCE, inside.cards)

    def test_a_boundary_card_nothing_uses_is_left_out(self):
        level = level_of([loop(setv("a = 1"))], "a1", {"rows": [1]})
        self.assertNotIn(OUTPUTS, level.cards)

    def test_a_block_that_cannot_be_opened_gives_the_top_canvas(self):
        level = level_of(self.ACTIONS, "a1")
        self.assertEqual(level.crumbs, [("", "Project")])

    def test_crumbs_follow_nested_blocks(self):
        level = level_of([loop(loop(setv("a = 1")))], "a2")
        self.assertEqual([c[0] for c in level.crumbs], ["", "a1", "a2"])

    def test_try_catch_finally_are_separate_cards_in_sequence(self):
        level = level_of([
            {"name": "Try_Catch", "children": [setv("a = 1")]},
            {"name": "Catch_Block", "children": []},
            {"name": "Finally_Block", "children": []}])
        self.assertEqual([c.kind for c in level.cards.values()],
                         ["start", "block", "block", "block", "end"])
        self.assertEqual(flow(level), sorted([
            (START, "a1", NEXT), ("a1", "a3", NEXT),
            ("a3", "a4", NEXT), ("a4", END, NEXT)]))

    def test_only_real_actions_have_an_action(self):
        level = level_of([setv("a = @rows")], variables={"rows": [1]})
        self.assertIsNone(level.cards[SOURCE].action)
        self.assertIsNone(level.cards[START].action)
        self.assertEqual(level.cards["a1"].action["name"], "Set_Variable")

    def test_comments_are_cards_without_a_sequence(self):
        level = level_of([setv("a = 1"), {"name": "Comment", "note": "hi"},
                          setv("b = 2")])
        self.assertEqual(level.cards["a2"].kind, "note")
        self.assertFalse(level.cards["a2"].flows)
        self.assertEqual(flow(level), sorted([
            (START, "a1", NEXT), ("a1", "a3", NEXT),
            ("a3", END, NEXT)]))


class SharedReadTest(unittest.TestCase):
    def test_each_setting_that_reads_a_variable_gets_its_own_wire(self):
        actions = [
            {"id": "a1", "name": "Set_Variable", "assignment": "d = text"},
            {"id": "a2", "name": "String_Operation", "operation": "Trim",
             "text": "@d", "search": "@d", "replace": "@d",
             "separator": "@d", "save_to": "x"},
        ]
        graph = build_graph(actions, {"d": "abc"})
        card = build_level(graph).cards["a2"]
        ends = {port.key for port in card.inputs if port.root == "d"}
        self.assertEqual(len(ends), 4)
        into_a2 = [edge for edge in graph.data_edges if edge.dst == "a2"]
        self.assertEqual(len(into_a2), 4)
        self.assertEqual({edge.dst_key for edge in into_a2}, ends)
        fields = {field.key: field for field in card.fields}
        for key in ("text", "search", "replace", "separator"):
            self.assertIsNone(fields[key].in_stub)


class VariableCardShapeTest(unittest.TestCase):
    def test_variable_card_width_fits_its_name_type_and_copy_button(self):
        from webstudio.variables import registry as reg
        actions = [{"id": "a1", "name": "Set_Variable", "assignment": "d = 1"}]
        scene = build_graph(actions, {}, [reg.Variable("d", type="string")])
        card = build_level(scene).cards["v:d"]
        from webstudio.graph.layout import CARD_W, card_size
        width, _height = card_size(card)
        self.assertEqual(card.variable_type, "string")
        self.assertLess(width, CARD_W)
        self.assertGreater(width, 60)


class AssignmentOutputTest(unittest.TestCase):
    def test_math_operation_has_an_output_pin(self):
        actions = [{"id": "a1", "name": "Math_Operation",
                    "assignment": "total = @price + 5"}]
        card = build_level(build_graph(actions, {"price": 2})).cards["a1"]
        self.assertTrue(card.outputs, card.title)
        self.assertEqual(card.outputs[0].root, "total")

    def test_blank_assignment_shows_both_input_and_output_stubs(self):
        actions = [{"id": "a1", "name": "Math_Operation", "assignment": ""}]
        card = build_level(build_graph(actions)).cards["a1"]
        row = card.fields[0]
        self.assertIsNotNone(row.in_stub)
        self.assertIsNotNone(row.out_stub)


class ProjectVariableWritesTest(unittest.TestCase):
    PROJECT = {"cfg": {"limit": 1, "name": "x"}, "title": "t", "rows": [1]}

    def test_an_action_that_sets_a_project_variable_wires_into_its_card(self):
        level = level_of([setv("cfg.limit = 5"),
                          {"name": "Get_Page_Title", "save_to": "title"}],
                         variables=self.PROJECT)
        card = level.cards[SOURCE]
        self.assertEqual([p.label for p in card.inputs], ["cfg", "title"])
        self.assertEqual(wires(level), [("a1", SOURCE), ("a2", SOURCE)])
        self.assertEqual(card.inputs[0].side, "in")

    def test_the_parts_of_a_variable_show_when_it_is_opened(self):
        actions = [setv("cfg.limit = 5"), setv("n = @cfg.name")]
        closed = level_of(actions, variables=self.PROJECT).cards[SOURCE]
        self.assertEqual([p.label for p in closed.inputs], ["cfg"])
        self.assertEqual([p.label for p in closed.outputs], ["cfg"])
        self.assertEqual((closed.outputs[0].parts, closed.outputs[0].expanded),
                         (1, False))
        opened = build_level(build_graph(actions, self.PROJECT), "",
                             {"cfg"}).cards[SOURCE]
        self.assertEqual([p.label for p in opened.inputs], ["cfg.limit"])
        self.assertEqual([c.label for c in opened.outputs[0].children],
                         [".name"])
        self.assertTrue(opened.outputs[0].expanded)

    def test_wires_to_variables_are_quiet_and_others_are_not(self):
        level = level_of([setv("cfg.limit = 5"), setv("n = @cfg.name"),
                          setv("m = @n")], variables=self.PROJECT)
        quiet = {(e.src, e.dst) for e in level.quiet}
        self.assertEqual(quiet, {("a1", SOURCE), (SOURCE, "a2")})
        loud = {(e.src, e.dst) for e in level.data_edges} - quiet
        self.assertEqual(loud, {("a2", "a3")})

    def test_a_pin_that_only_reaches_variables_is_marked(self):
        level = level_of([setv("cfg.limit = 5"), setv("n = @cfg.name"),
                          setv("m = @n")], variables=self.PROJECT)
        self.assertTrue(level.cards["a2"].inputs[0].external)
        self.assertTrue(level.cards["a1"].outputs[0].external)
        self.assertFalse(level.cards["a2"].outputs[0].external)
        self.assertFalse(level.cards["a3"].inputs[0].external)

    def test_a_pin_with_a_card_wire_as_well_is_not_marked(self):
        level = level_of([setv("cfg.limit = 5"), setv("n = @cfg.limit")],
                         variables=self.PROJECT)
        self.assertFalse(level.cards["a2"].inputs[0].external)

    def test_the_inputs_of_an_opened_block_are_one_row_each(self):
        actions = [loop(setv("a = @cfg.limit"), setv("b = @cfg.name"))]
        level = level_of(actions, "a1", self.PROJECT)
        self.assertEqual([p.label for p in level.cards[INPUTS].outputs],
                         ["cfg"])
        self.assertEqual(level.cards[INPUTS].outputs[0].parts, 2)
        self.assertEqual(len(level.quiet), 2)

    def test_a_variable_that_is_only_written_is_still_on_the_card(self):
        level = level_of([setv("title = 1")], variables=self.PROJECT)
        card = level.cards[SOURCE]
        self.assertEqual([p.label for p in card.outputs], [])
        self.assertEqual([p.label for p in card.inputs], ["title"])

    def test_a_variable_the_project_does_not_have_gets_no_pin(self):
        level = level_of([setv("local = 1")], variables=self.PROJECT)
        self.assertNotIn(SOURCE, level.cards)

    def test_every_writer_is_wired_and_a_delete_is_not(self):
        level = level_of([
            setv("title = 1"), setv("title = 2"),
            {"name": "Delete_Variable", "variable": "@title"}],
            variables=self.PROJECT)
        into = [w for w in wires(level, "title") if w[1] == SOURCE]
        self.assertEqual(into, [("a1", SOURCE), ("a2", SOURCE)])

    def test_the_loop_card_carries_what_its_inside_writes(self):
        actions = [loop(setv("title = @row"))]
        top = level_of(actions, variables=self.PROJECT)
        self.assertEqual(wires(top, "title"), [("a1", SOURCE)])
        inside = level_of(actions, "a1", self.PROJECT)
        self.assertEqual(wires(inside, "title"), [("a2", OUTPUTS)])
        self.assertEqual([p.label for p in inside.cards[OUTPUTS].inputs],
                         ["title"])

    def test_reads_and_writes_of_one_variable_share_a_line(self):
        level = build_level(
            build_graph([setv("cfg.limit = 5"), setv("n = @cfg.name")],
                        self.PROJECT), "", {"cfg"})
        layout = layout_level(level)
        rows = layout.rows[SOURCE]
        written = [r for r in rows if r.input is not None]
        shown = [r for r in rows if r.output is not None]
        self.assertEqual(len(written), 1)
        self.assertEqual([r.output.label for r in shown],
                         ["cfg", ".name"])
        # The pin where cfg is written sits on the line of cfg itself.
        self.assertEqual(
            layout.anchor(SOURCE, written[0].input.key)[1],
            layout.anchor(SOURCE, shown[0].output.key)[1])
        self.assertEqual(
            layout.anchor(SOURCE, written[0].input.key)[0],
            layout.boxes[SOURCE].x)

    def test_a_variable_shows_what_the_project_holds_not_what_was_written(self):
        level = level_of([{"name": "Get_Page_Title", "save_to": "title"},
                          setv("cfg.limit = 5"), setv("n = @cfg.name")],
                         variables=self.PROJECT)
        card = level.cards[SOURCE]
        by_name = {p.root: p for p in card.inputs + card.outputs}
        self.assertEqual((by_name["cfg"].kind, by_name["cfg"].size),
                         (ports.DICT, "{2}"))
        self.assertEqual((by_name["title"].kind, by_name["title"].size),
                         (ports.TEXT, ""))

    def test_the_parts_of_an_opened_variable_carry_no_size_of_their_own(self):
        level = build_level(
            build_graph([setv("cfg.limit = 5"), setv("cfg.name = 1")],
                        self.PROJECT), "", {"cfg"})
        for port in level.cards[SOURCE].inputs:
            self.assertEqual((port.size, port.parts), ("", 0), port.label)

    def test_variables_are_listed_by_name(self):
        level = level_of([setv("title = 1"), setv("n = @rows[0]"),
                          setv("cfg.limit = 1")], variables=self.PROJECT)
        roots = [r.output.root if r.output else r.input.root
                 for r in layout_level(level).rows[SOURCE]]
        self.assertEqual(roots, ["cfg", "rows", "title"])

    def test_the_card_for_variables_stays_short_for_many_parts(self):
        writes = [setv(f"state.k{i} = 1") for i in range(30)]
        level = level_of(writes, variables={"state": {}})
        self.assertEqual(len(level.cards[SOURCE].inputs), 1)
        height = layout_level(level).boxes[SOURCE].h
        self.assertLess(height, 120)

    def test_hit_testing_finds_the_pin_of_a_variable(self):
        level = level_of([setv("title = 1")], variables=self.PROJECT)
        layout = layout_level(level)
        pin = level.cards[SOURCE].inputs[0]
        x, y = layout.anchor(SOURCE, pin.key)
        hit = hit_test(level, layout, x, y)
        self.assertEqual((hit.kind, hit.near, hit.port.side),
                         ("port", True, "in"))


class SaveIntoTest(unittest.TestCase):
    def test_an_output_remembers_the_setting_that_names_it(self):
        level = level_of([setv("total = 1"),
                          {"name": "Get_Page_Title", "save_to": "title"}])
        self.assertEqual(level.cards["a1"].outputs[0].params, ["assignment"])
        self.assertEqual(level.cards["a2"].outputs[0].params, ["save_to"])

    def test_an_assignment_saves_into_the_new_variable(self):
        actions = [setv("  total = @x * 2")]
        t = Target(actions)
        port = level_of(actions).cards["a1"].outputs[0]
        self.assertEqual(edit.set_output(t, port.owner, port, "cfg",
                                         ("n",)), "cfg.n")
        self.assertEqual(actions[0]["assignment"], "  cfg.n = @x * 2")
        self.assertEqual(len(t.undo), 1)

    def test_a_save_setting_takes_the_name_in_its_own_style(self):
        actions = [{"name": "Get_Page_Title", "save_to": "title"},
                   {"name": "Copy_Variable", "source": "@title",
                    "destination": "@copy"}]
        t = Target(actions)
        level = level_of(actions)
        port = level.cards["a1"].outputs[0]
        edit.set_output(t, port.owner, port, "name")
        self.assertEqual(actions[0]["save_to"], "name")
        port = level.cards["a2"].outputs[0]
        edit.set_output(t, port.owner, port, "other")
        self.assertEqual(actions[1]["destination"], "@other")

    def test_a_default_name_becomes_explicit(self):
        actions = [{"name": "List_Operation", "list": "@rows",
                    "operation": "Length", "save_to": ""}]
        t = Target(actions)
        port = level_of(actions).cards["a1"].outputs[0]
        self.assertEqual(port.root, "list_result")
        edit.set_output(t, port.owner, port, "count")
        self.assertEqual(actions[0]["save_to"], "count")

    def test_saving_into_the_same_variable_or_into_a_summed_pin_is_refused(self):
        actions = [setv("total = 1"), loop(setv("g = 1"))]
        t = Target(actions)
        level = level_of(actions)
        own = level.cards["a1"].outputs[0]
        with self.assertRaises(GraphEditError):
            edit.set_output(t, own.owner, own, "total")
        summed = [p for p in level.cards["a2"].outputs if p.root == "g"]
        for port in summed:
            self.assertEqual(port.owner, "")
            with self.assertRaises(GraphEditError):
                edit.set_output(t, port.owner, port, "other")
        with self.assertRaises(GraphEditError):
            edit.set_output(t, own.owner, own, "items", ("…",))
        self.assertEqual(t.undo, [])

    def test_the_wire_follows_the_new_variable(self):
        actions = [setv("a = 1"), {"name": "Open_URL", "url": "@a"}]
        t = Target(actions)
        level = level_of(actions, variables={"cfg": 1})
        port = level.cards["a1"].outputs[0]
        edit.set_output(t, port.owner, port, "cfg")
        after = level_of(actions, variables={"cfg": 1})
        self.assertEqual(wires(after, "cfg"), [("a1", SOURCE)])


class LayoutLevelTest(unittest.TestCase):
    def overlaps(self, layout):
        boxes = list(layout.boxes.values())
        return any(first.intersects(second)
                   for index, first in enumerate(boxes)
                   for second in boxes[index + 1:])

    def test_start_and_end_are_movable_and_have_no_menu(self):
        level = level_of([setv("a = 1")])
        layout = layout_level(level)
        for card_id in (START, END):
            card = level.cards[card_id]
            self.assertTrue(card.movable)
            self.assertFalse(card.deletable)
            rect = menu_rect(layout.boxes[card_id])
            hit = hit_test(level, layout, rect.x + rect.w / 2,
                           rect.y + rect.h / 2)
            self.assertNotEqual(getattr(hit, "kind", ""), "menu")

    def test_an_empty_workflow_runs_from_start_to_end(self):
        level = level_of([])
        self.assertEqual(flow(level), [(START, END, NEXT)])

    def test_start_and_end_positions_are_saved_like_cards(self):
        level = level_of([setv("a = 1")])
        t = Target([setv("a = 1")])
        t.view_state = vs.empty_document()
        self.assertTrue(edit.set_position(t, START, 10, 20))
        self.assertTrue(edit.set_position(t, END, 30, 40))
        positions = t.view_state["actions"]["positions"]
        self.assertEqual(positions[START], [10, 20])
        self.assertEqual(positions[END], [30, 40])
        layout = layout_level(level, positions=positions)
        self.assertEqual((layout.boxes[START].x, layout.boxes[START].y),
                         (10, 20))
        self.assertEqual((layout.boxes[END].x, layout.boxes[END].y),
                         (30, 40))

    def test_terminals_follow_the_action_rows_they_belong_to(self):
        level = level_of([{"name": "Wait", "seconds": "1"}
                          for _ in range(6)])
        layout = layout_level(level)
        actions = [layout.boxes[card.id] for card in level.cards.values()
                   if card.kind == "action"]
        top = min(box.y for box in actions)
        bottom = max(box.y for box in actions)
        self.assertEqual(layout.boxes[START].y, top)
        self.assertEqual(layout.boxes[END].y, bottom)
        last_row = [box for box in actions if box.y == bottom]
        self.assertEqual(layout.boxes[END].x,
                         max(box.right for box in last_row) + H_GAP)

    def test_the_title_menu_button_is_its_own_hit(self):
        level = level_of([setv("a = 1")])
        layout = layout_level(level)
        box = layout.boxes["a1"]
        rect = menu_rect(box)
        hit = hit_test(level, layout, rect.x + rect.w / 2,
                       rect.y + rect.h / 2)
        self.assertIsNotNone(hit)
        self.assertEqual(hit.kind, "menu")
        self.assertEqual(hit.card, "a1")

    def test_cards_do_not_overlap_and_every_wire_has_its_anchors(self):
        level = level_of([
            setv('u = {"n": 1}'), setv("v = @u.n"),
            iff("@v == 1", setv("f = 1"), loop(setv("g = @row"))),
            elsewhere(setv("f = 2")),
            setv("z = @f")], variables={"rows": [1]})
        layout = layout_level(level)
        self.assertFalse(self.overlaps(layout))
        for edge in level.data_edges:
            self.assertIsNotNone(layout.anchor(edge.src, edge.src_key), edge)
            self.assertIsNotNone(layout.anchor(edge.dst, edge.dst_key), edge)
        for edge in level.flow_edges:
            self.assertIsNotNone(
                layout.anchor(edge.src, pin_anchor_key(edge.kind)), edge)
            self.assertIsNotNone(layout.anchor(edge.dst, FLOW_IN), edge)

    def test_the_paths_of_an_if_sit_beside_it_not_on_top(self):
        level = level_of([iff("@a", setv("f = 1")), elsewhere(setv("f = 2")),
                          setv("z = 1")])
        layout = layout_level(level)
        head = layout.boxes["a1"]
        then, other = layout.boxes["a2"], layout.boxes["a4"]
        self.assertGreater(then.x, head.right)
        self.assertGreater(other.y, then.bottom)
        self.assertGreater(layout.boxes["a5"].x, then.right)

    def test_a_long_list_wraps_instead_of_running_off_to_the_right(self):
        level = level_of([setv(f"v{i} = 1") for i in range(40)])
        layout = layout_level(level, wrap_width=900)
        rows = {round(layout.boxes[c.id].y) for c in level.cards.values()
                if c.kind == "action"}
        self.assertGreater(len(rows), 3)
        self.assertFalse(self.overlaps(layout))

    def test_the_default_width_holds_four_cards_per_row(self):
        level = level_of([setv(f"v{i} = 1") for i in range(10)])
        layout = layout_level(level)
        rows = {}
        for card in level.cards.values():
            if card.kind == "action":
                rows.setdefault(round(layout.boxes[card.id].y), []).append(
                    card.id)
        self.assertEqual([len(row) for _y, row in sorted(rows.items())],
                         [4, 4, 2])
        self.assertFalse(self.overlaps(layout))

    def test_a_card_with_a_stored_position_stays_there(self):
        actions = [setv("a = 1"), setv("b = 2")]
        actions[1]["graph_pos"] = [900, 700]
        ensure_action_ids(actions)
        layout = layout_level(level_of(actions))
        box = layout.boxes["a2"]
        self.assertEqual((box.x, box.y), (900, 700))
        self.assertEqual(layout.anchor("a2", FLOW_IN)[0], 900)

    def test_a_bad_stored_position_is_ignored(self):
        for bad in ("x", [1], [1, "a"], [True, 2], None, {"x": 1}):
            actions = [setv("a = 1")]
            actions[0]["graph_pos"] = bad
            layout = layout_level(level_of(actions))
            self.assertNotEqual(layout.boxes["a1"].x, 1, bad)

    def test_the_canvas_keeps_side_room_for_wires(self):
        level = level_of([setv("a = 1"), setv("b = 2"),
                          setv("c = 3")])
        layout = layout_level(level)
        left = min(box.x for box in layout.boxes.values())
        right = max(box.right for box in layout.boxes.values())
        self.assertGreaterEqual(left, MARGIN)
        self.assertGreaterEqual(layout.width - right, MARGIN)

    def test_boundary_cards_frame_an_opened_block(self):
        level = level_of([loop(setv("a = @row"), setv("b = @a"))], "a1",
                         {"rows": [1]})
        layout = layout_level(level)
        self.assertLess(layout.boxes[INPUTS].x, layout.boxes["a2"].x)
        self.assertGreater(layout.boxes[OUTPUTS].x
                           if OUTPUTS in layout.boxes else 10 ** 9,
                           layout.boxes["a3"].x)

    def test_hit_testing_tells_cards_pins_and_ports_apart(self):
        level = level_of([setv('u = {"n": 1}'), setv("v = @u.n"),
                          loop(setv("q = 1"))], variables={})
        layout = layout_level(level)
        box = layout.boxes["a2"]
        inside = hit_test(level, layout, box.x + 60, box.y + 12)
        self.assertEqual((inside.kind, inside.card), ("card", "a2"))
        pin = layout.anchor("a2", pin_anchor_key(NEXT))
        hit = hit_test(level, layout, pin[0] + 3, pin[1])
        self.assertEqual((hit.kind, hit.key), ("pin", NEXT))
        flow_in = layout.anchor("a2", FLOW_IN)
        self.assertEqual(hit_test(level, layout, *flow_in).kind, "flow_in")
        port = level.cards["a2"].inputs[0]
        anchor = layout.anchor("a2", port.key)
        hit = hit_test(level, layout, anchor[0], anchor[1])
        self.assertEqual((hit.kind, hit.near), ("port", True))
        row = hit_test(level, layout, anchor[0] + 40, anchor[1])
        self.assertEqual((row.kind, row.near), ("port", False))
        block = layout.boxes["a3"]
        from webstudio.graph.layout import open_rect
        button = open_rect(block)
        self.assertEqual(hit_test(level, layout, button.x + 5,
                                  button.y + 5).kind, "open")
        self.assertIsNone(hit_test(level, layout, -500, -500))

    def test_branch_rows_are_hit_by_their_path(self):
        level = level_of([iff("@a"), elseif("@b"), elsewhere()])
        layout = layout_level(level)
        for pin in level.cards["a1"].pins:
            x, y = layout.anchor("a1", pin_anchor_key(pin.key))
            hit = hit_test(level, layout, x - 90, y)
            self.assertEqual((hit.kind, hit.key), ("branch", pin.key))


class Target:
    """The command target the editor gives: a tree, undo and a redraw."""

    def __init__(self, actions):
        self.actions = actions
        self.undo = []
        self.changes = 0
        self.locked = False
        self.is_running = False
        ensure_action_ids(actions)

    def edits_locked(self):
        return self.locked

    def push_undo_state(self):
        import copy
        self.undo.append(copy.deepcopy(self.actions))

    def command_changed(self, variables=False):
        self.changes += 1
        ensure_action_ids(self.actions)


def order(items):
    return [item["id"] for item in items]


class EditTest(unittest.TestCase):
    def target(self, *actions):
        return Target(list(actions))

    def test_connecting_runs_a_card_right_after_another(self):
        t = self.target(setv("a=1"), setv("b=2"), setv("c=3"))
        self.assertTrue(edit.move_after(t, "a1", "a3"))
        self.assertEqual(order(t.actions), ["a2", "a3", "a1"])
        self.assertEqual((len(t.undo), t.changes), (1, 1))

    def test_connecting_from_start_makes_it_first(self):
        t = self.target(setv("a=1"), setv("b=2"), setv("c=3"))
        edit.connect_flow(t, START, NEXT, "a3")
        self.assertEqual(order(t.actions), ["a3", "a1", "a2"])

    def test_nothing_changes_when_it_already_runs_there(self):
        t = self.target(setv("a=1"), setv("b=2"))
        self.assertFalse(edit.move_after(t, "a2", "a1"))
        self.assertFalse(edit.move_to_start(t, "a1"))
        self.assertFalse(edit.move_after(t, "a1", "a1"))
        self.assertEqual((t.undo, t.changes), ([], 0))

    def test_a_card_can_move_into_and_out_of_a_block(self):
        t = self.target(setv("a=1"), loop(setv("b=2")))
        edit.move_after(t, "a1", "a3")
        self.assertEqual(order(t.actions[0]["children"]), ["a3", "a1"])
        edit.move_after(t, "a3", "a2")
        self.assertEqual(order(t.actions), ["a2", "a3"])

    def test_a_block_cannot_go_inside_itself(self):
        t = self.target(loop(setv("b=2")), setv("c=3"))
        with self.assertRaises(GraphEditError):
            edit.move_after(t, "a1", "a2")
        with self.assertRaises(GraphEditError):
            edit.move_to_start(t, "a1", "a1")
        self.assertEqual(t.undo, [])

    def test_moving_an_if_takes_its_else_paths_along(self):
        t = self.target(iff("@a"), elseif("@b"), elsewhere(), setv("z=1"))
        edit.move_after(t, "a1", "a4")
        self.assertEqual(order(t.actions), ["a4", "a1", "a2", "a3"])

    def test_nothing_goes_between_an_if_and_its_else(self):
        t = self.target(iff("@a"), elsewhere(), setv("z=1"))
        edit.move_after(t, "a3", "a1")
        self.assertEqual(order(t.actions), ["a1", "a2", "a3"])
        t = self.target(setv("z=1"), iff("@a"), elsewhere())
        edit.move_after(t, "a1", "a2")
        self.assertEqual(order(t.actions), ["a2", "a3", "a1"])

    def test_else_paths_cannot_be_moved_on_their_own(self):
        t = self.target(iff("@a"), elsewhere(), setv("z=1"))
        with self.assertRaises(GraphEditError):
            edit.move_after(t, "a2", "a3")

    def test_catch_stays_with_its_try(self):
        t = self.target(
            {"name": "Try_Catch", "children": []},
            {"name": "Catch_Block", "children": []}, setv("z=1"))
        with self.assertRaises(GraphEditError):
            edit.move_after(t, "a2", "a3")
        with self.assertRaises(GraphEditError):
            edit.move_after(t, "a3", "a1")
        edit.move_after(t, "a3", "a2")
        self.assertEqual(order(t.actions), ["a1", "a2", "a3"])
        edit.move_after(t, "a1", "a3")
        self.assertEqual(order(t.actions), ["a3", "a1", "a2"])

    def test_dropping_on_a_path_puts_the_card_first_on_that_path(self):
        t = self.target(iff("@a", setv("t=1")), elsewhere(setv("e=1")),
                        setv("z=1"))
        edit.connect_flow(t, "a1", "a1", "a5")
        self.assertEqual(order(t.actions[0]["children"]), ["a5", "a2"])
        edit.connect_flow(t, "a1", "a3", "a2")
        self.assertEqual(order(t.actions[1]["children"]), ["a2", "a4"])

    def test_the_path_of_an_if_without_else_makes_the_else(self):
        t = self.target(iff("@a"), setv("z=1"))
        edit.connect_flow(t, "a1", IMPLICIT_ELSE, "a2")
        self.assertEqual([a["name"] for a in t.actions],
                         ["If_Condition", "Else_Block"])
        self.assertEqual(order(t.actions[1]["children"]), ["a2"])
        self.assertEqual(len(t.undo), 1)

    def test_a_refused_move_into_a_path_leaves_no_else_behind(self):
        t = self.target(loop(iff("@a")), setv("z=1"))
        with self.assertRaises(GraphEditError):
            edit.connect_flow(t, "a2", IMPLICIT_ELSE, "a1")
        self.assertEqual([a["name"] for a in t.actions[0]["children"]],
                         ["If_Condition"])
        self.assertEqual(t.undo, [])

    def test_else_and_else_if_can_be_added(self):
        t = self.target(iff("@a"), elsewhere(), setv("z=1"))
        made = edit.add_branch(t, "a1", "else_if")
        self.assertEqual([a["name"] for a in t.actions],
                         ["If_Condition", "Else_If", "Else_Block",
                          "Set_Variable"])
        self.assertTrue(made["id"])
        with self.assertRaises(GraphEditError):
            edit.add_branch(t, "a1", "else")
        t = self.target(iff("@a"), setv("z=1"))
        edit.add_branch(t, "a1", "else")
        self.assertEqual(t.actions[1]["name"], "Else_Block")
        with self.assertRaises(GraphEditError):
            edit.add_branch(t, "a3", "else")

    def test_insertion_points_for_a_new_action(self):
        t = self.target(iff("@a", setv("t=1")), elsewhere(), setv("z=1"))
        items, index = edit.insertion_after(t, "a1")
        self.assertIs(items, t.actions)
        self.assertEqual(index, 2)
        items, index = edit.insertion_in_branch(t, "a1", "a1")
        self.assertEqual((items, index), (t.actions[0]["children"], 0))
        t = self.target(iff("@a"), setv("z=1"))
        items, index = edit.insertion_in_branch(t, "a1", IMPLICIT_ELSE)
        self.assertIs(items, t.actions[1]["children"])
        self.assertEqual(len(t.undo), 1)

    def test_deleting_an_if_removes_its_else_paths_too(self):
        t = self.target(iff("@a"), elsewhere(), setv("z=1"))
        self.assertEqual(edit.delete_card(t, "a1"), 2)
        self.assertEqual(order(t.actions), ["a3"])
        t = self.target(loop(setv("a=1")), setv("z=1"))
        edit.delete_card(t, "a1")
        self.assertEqual(order(t.actions), ["a3"])

    def test_positions_are_stored_and_cleared(self):
        t = self.target(setv("a=1"), setv("b=2"))
        self.assertTrue(edit.set_position(t, "a1", 10.4, 20.6))
        self.assertEqual(t.actions[0]["graph_pos"], [10, 21])
        self.assertFalse(edit.set_position(t, "a1", 10, 21))
        self.assertEqual(edit.clear_positions(t, ["a1", "a2"]), 1)
        self.assertNotIn("graph_pos", t.actions[0])
        self.assertEqual(edit.clear_positions(t, ["a1"]), 0)

    def test_nothing_changes_while_locked_or_running(self):
        t = self.target(setv("a=1"), setv("b=2"))
        t.locked = True
        with self.assertRaises(GraphEditError):
            edit.move_after(t, "a1", "a2")
        t.locked = False
        t.is_running = True
        with self.assertRaises(GraphEditError):
            edit.delete_card(t, "a1")
        self.assertEqual(t.undo, [])

    def test_unknown_ids_are_refused(self):
        t = self.target(setv("a=1"))
        with self.assertRaises(GraphEditError):
            edit.move_after(t, "a1", "a99")
        with self.assertRaises(GraphEditError):
            edit.delete_card(t, "a99")


class RewireTest(unittest.TestCase):
    old = Access("old", ("x",))

    def test_text_references_are_replaced_exactly(self):
        self.assertEqual(
            replace_in_text("Hi @old.x and @old.y and @items[@old.x]",
                            self.old, "@new"),
            "Hi @new and @old.y and @items[@new]")

    def test_expressions_change_only_real_references(self):
        self.assertEqual(
            replace_in_expression('@old.x + 1 > len(@l[@old.x]) and '
                                  '"@old.x" == @z', self.old, "@n.v"),
            '@n.v + 1 > len(@l[@n.v]) and "@old.x" == @z')

    def test_an_assignment_changes_only_the_right_side_and_subscripts(self):
        action = setv("old.x = @old.x * @i")
        from webstudio.actions.registry import get_spec
        spec = get_spec("Set_Variable").params[0]
        self.assertTrue(rewrite_param(action, spec, self.old, "@q"))
        self.assertEqual(action["assignment"], "old.x = @q * @i")

    def test_a_variable_setting_keeps_its_at_sign(self):
        from webstudio.actions.registry import get_spec
        spec = get_spec("List_Operation").param("list")
        action = {"name": "List_Operation", "list": "@old.x"}
        self.assertTrue(rewrite_param(action, spec, self.old, "@q"))
        self.assertEqual(action["list"], "@q")
        action = {"name": "List_Operation", "list": "old.x"}
        rewrite_param(action, spec, self.old, "@q")
        self.assertEqual(action["list"], "q")
        action = {"name": "List_Operation", "list": "@other"}
        self.assertFalse(rewrite_param(action, spec, self.old, "@q"))

    def test_a_part_of_a_value_is_written_as_a_path(self):
        self.assertEqual(reference_text("user", ("name",)), "@user.name")
        self.assertEqual(reference_text("items", (0, "title")),
                         "@items[0].title")
        with self.assertRaises(RewireError):
            reference_text("items", ("…",))

    def test_empty_settings_take_the_variable_and_text_is_extended(self):
        from webstudio.actions.registry import get_spec
        param = get_spec("Open_URL").param("url")
        action = {"name": "Open_URL", "url": ""}
        fill_param(action, param, "@a")
        self.assertEqual(action["url"], "@a")
        fill_param(action, param, "@b")
        self.assertEqual(action["url"], "@a @b")
        self.assertEqual([p.key for p in fillable_params(
            get_spec("Open_URL"))], ["url"])
        self.assertEqual(fillable_params(get_spec("Set_Variable")), [])

    def test_the_new_input_is_read_from_the_new_variable(self):
        actions = [setv("a = 1"), setv("b = 2"),
                   {"name": "Open_URL", "url": "https://x/@a"}]
        t = Target(actions)
        level = level_of(actions)
        port = level.cards["a3"].inputs[0]
        self.assertEqual(port.owner, "a3")
        self.assertEqual(port.params, ["url"])
        edit.set_input(t, port.owner, port, "b")
        self.assertEqual(actions[2]["url"], "https://x/@b")
        self.assertEqual(wires(level_of(actions)), [("a2", "a3")])
        self.assertEqual(len(t.undo), 1)

    def test_a_dictionary_part_can_be_wired(self):
        actions = [setv('u = {"n": 1, "m": 2}'),
                   {"name": "Open_URL", "url": "@u.n"}]
        t = Target(actions)
        port = level_of(actions).cards["a2"].inputs[0]
        edit.set_input(t, port.owner, port, "u", ("m",))
        self.assertEqual(actions[1]["url"], "@u.m")

    def test_wiring_into_a_summed_input_or_a_dynamic_value_is_refused(self):
        actions = [setv("a = 1"), loop({"name": "Open_URL", "url": "@a"})]
        t = Target(actions)
        level = level_of(actions)
        summed = [p for p in level.cards["a2"].inputs if p.root == "a"][0]
        self.assertEqual(summed.owner, "")
        with self.assertRaises(GraphEditError):
            edit.set_input(t, summed.owner, summed, "b")
        own = Target([setv("a = 1"), {"name": "Open_URL", "url": "@a"}])
        port = level_of(own.actions).cards["a2"].inputs[0]
        with self.assertRaises(GraphEditError):
            edit.set_input(own, port.owner, port, "items", ("…",))
        self.assertEqual(t.undo + own.undo, [])

    def test_filling_a_setting_that_read_nothing(self):
        actions = [setv("a = 1"), {"name": "Open_URL", "url": ""}]
        t = Target(actions)
        edit.fill_input(t, "a2", "url", "a")
        self.assertEqual(actions[1]["url"], "@a")
        with self.assertRaises(GraphEditError):
            edit.fill_input(t, "a2", "nonsense", "a")


class ScrollMotionTest(unittest.TestCase):
    def test_a_wheel_notch_moves_a_step_and_a_touchpad_far_less(self):
        from webstudio.graph.motion import WHEEL_PAN, pan_distance
        self.assertEqual(pan_distance(1, wheel=True), WHEEL_PAN)
        # A touchpad sends many small events; each must move the picture by
        # about the distance of the fingers, not by a whole notch.
        self.assertLess(pan_distance(3, wheel=False), WHEEL_PAN / 4)
        self.assertEqual(pan_distance(-5, wheel=False),
                         -pan_distance(5, wheel=False))
        self.assertEqual(pan_distance(0, wheel=False), 0)

    def test_both_directions_move_by_the_same_rule(self):
        from webstudio.graph.motion import pan_distance
        # No axis is favoured, so a diagonal drag keeps its direction.
        self.assertEqual(pan_distance(4, wheel=False) / 4,
                         pan_distance(9, wheel=False) / 9)

    def test_zooming_in_and_out_cancel_and_stay_gentle_on_a_touchpad(self):
        from webstudio.graph.motion import zoom_factor
        for wheel in (True, False):
            self.assertGreater(zoom_factor(-2, wheel), 1)
            self.assertLess(zoom_factor(2, wheel), 1)
            self.assertAlmostEqual(
                zoom_factor(3, wheel) * zoom_factor(-3, wheel), 1.0)
        # A flick of pixels must not jump the zoom by a whole notch's worth.
        self.assertLess(zoom_factor(-4, wheel=False), 1.12)


class CosmeticKeyTest(unittest.TestCase):
    def test_a_position_is_not_a_setting(self):
        from webstudio.actions.render_state import action_signature
        from webstudio.actions.tree import COSMETIC_KEYS, STRUCTURAL_KEYS
        a = {"name": "Wait", "seconds": "1", "id": "a1"}
        b = dict(a, graph_pos=[5, 6])
        self.assertEqual(action_signature(a), action_signature(b))
        self.assertIn("graph_pos", COSMETIC_KEYS)
        self.assertTrue(set(COSMETIC_KEYS) <= set(STRUCTURAL_KEYS))

    def test_a_position_does_not_change_the_run_journal_fingerprint(self):
        from webstudio.actions.runtime.execution.journal import (
            _canonical_actions,
        )
        a = [{"name": "Wait", "id": "a1", "children": []}]
        b = [{"name": "Wait", "id": "a1", "children": [],
              "graph_pos": [1, 2], "collapsed": True}]
        self.assertEqual(_canonical_actions(a), _canonical_actions(b))

    def test_a_position_cannot_be_set_by_hand_in_a_command(self):
        from webstudio.command_engine.checks.actions import (
            check_action_settings,
        )
        from webstudio.command_engine.language import CommandError
        with self.assertRaises(CommandError):
            check_action_settings("Wait", {"graph_pos": "1"}.items())


if __name__ == "__main__":
    unittest.main()
