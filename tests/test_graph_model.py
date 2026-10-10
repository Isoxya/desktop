# -*- coding: utf-8 -*-
"""The graph of a project: what each action reads and writes, how the
variables travel between cards, and where the cards go."""

import unittest

from webstudio.graph import ports
from webstudio.graph.model import IN, OUT, build_graph
from webstudio.graph.refs import (
    DYNAMIC, parse_access, path_label, scan_expression, scan_text,
)


def setv(assignment):
    return {"name": "Set_Variable", "assignment": assignment}


def wires(graph, root=None):
    """``[(writer id, reader id)]`` for the data edges, by variable."""
    return sorted(
        (edge.src, edge.dst) for edge in graph.data_edges
        if root is None or edge.root == root)


class ReferencesTest(unittest.TestCase):
    def test_paths_are_split_into_a_root_and_parts(self):
        access = parse_access("@user.name")
        self.assertEqual((access.root, access.path), ("user", ("name",)))
        access = parse_access("items[0].title")
        self.assertEqual((access.root, access.path), ("items", (0, "title")))
        self.assertEqual(access.label, "items[0].title")

    def test_a_variable_inside_a_subscript_is_dynamic_and_also_read(self):
        access = parse_access("@items[@i]")
        self.assertEqual(access.path, (DYNAMIC,))
        self.assertTrue(access.dynamic)
        labels = [a.label for a in scan_text("@items[@i].x and @n")]
        self.assertEqual(labels, ["items[…].x", "i", "n"])

    def test_expressions_use_the_real_parser(self):
        labels = [a.label for a in scan_expression(
            '@a.b == "@not_a_variable" and len(@items[2]) > @limit')]
        self.assertEqual(labels, ["a.b", "items[2]", "limit"])

    def test_labels(self):
        self.assertEqual(path_label("user", ("name",)), "user.name")
        self.assertEqual(path_label("d", ("a b",)), 'd["a b"]')
        self.assertIsNone(parse_access(""))
        self.assertIsNone(parse_access("@"))


class PortsTest(unittest.TestCase):
    def io(self, action):
        return ports.analyze(action)

    def names(self, accesses):
        return [a.label for a in accesses]

    def test_set_variable_reads_the_right_side_and_writes_the_left(self):
        io = self.io(setv("total = @price * @qty"))
        self.assertEqual(self.names(io.reads), ["price", "qty"])
        self.assertEqual([w.access.label for w in io.writes], ["total"])

    def test_a_write_into_a_key_reads_a_dynamic_index(self):
        io = self.io(setv("items[@i] = @x"))
        self.assertEqual(self.names(io.reads), ["i", "x"])
        self.assertEqual([w.access.label for w in io.writes], ["items[…]"])

    def test_the_kind_of_a_typed_in_value_is_guessed(self):
        kinds = {
            'a = {"k": 1}': ports.DICT, "a = [1, 2]": ports.LIST,
            "a = 5": ports.NUMBER, "a = true": ports.BOOL,
            'a = "text"': ports.TEXT, "a = @b": ports.ANY,
        }
        for text, kind in kinds.items():
            self.assertEqual(self.io(setv(text)).writes[0].kind, kind, text)

    def test_save_to_is_an_output_and_other_settings_are_inputs(self):
        io = self.io({"name": "Open_URL", "url": "https://x/@page"})
        self.assertEqual(self.names(io.reads), ["page"])
        io = self.io({"name": "List_Operation", "list": "@rows",
                      "operation": "Length", "save_to": ""})
        self.assertEqual(self.names(io.reads), ["rows"])
        # An empty name falls back to the action's default.
        self.assertEqual([w.access.label for w in io.writes], ["list_result"])
        self.assertEqual(io.writes[0].kind, ports.NUMBER)

    def test_what_a_list_or_dictionary_operation_makes_depends_on_it(self):
        def kind(name, operation, key="save_to"):
            return self.io({"name": name, "operation": operation,
                            "list": "@a", "dictionary": "@a"}).writes[0].kind

        self.assertEqual(kind("List_Operation", "Sort"), ports.LIST)
        self.assertEqual(kind("List_Operation", "Contains"), ports.BOOL)
        self.assertEqual(kind("Dictionary_Operation", "Keys"), ports.LIST)
        self.assertEqual(kind("Dictionary_Operation", "Merge"), ports.DICT)

    def test_loop_variables_and_try_variables_are_outputs(self):
        io = self.io({"name": "For_Each", "source": "@rows",
                      "item_var": "row", "index_var": "i"})
        self.assertEqual(self.names(io.reads), ["rows"])
        self.assertEqual([w.access.label for w in io.writes], ["row", "i"])
        self.assertEqual(io.writes[1].kind, ports.NUMBER)

    def test_copy_move_and_delete(self):
        io = self.io({"name": "Copy_Variable", "source": "@a.b",
                      "destination": "@c"})
        self.assertEqual(self.names(io.reads), ["a.b"])
        self.assertEqual([w.access.label for w in io.writes], ["c"])
        io = self.io({"name": "Move_Variable", "source": "@a",
                      "destination": "@c"})
        self.assertEqual([(w.access.label, w.mode) for w in io.writes],
                         [("c", "set"), ("a", "delete")])
        io = self.io({"name": "Delete_Variable", "variable": "@a"})
        self.assertEqual([(w.access.label, w.mode) for w in io.writes],
                         [("a", "delete")])

    def test_subflow_arguments_and_return_lines(self):
        io = self.io({"name": "Call_Subflow", "subflow": "s",
                      "arguments": "url=@u\n# note\nn=3", "save_to": "res"})
        self.assertEqual(self.names(io.reads), ["u"])
        self.assertEqual([w.access.label for w in io.writes], ["res"])
        io = self.io({"name": "Return", "variables": "a\nb.c"})
        self.assertEqual(self.names(io.reads), ["a", "b.c"])

    def test_python_code_cannot_be_read_so_the_card_says_so(self):
        io = self.io({"name": "Run_Python_Code", "code": "x = 1"})
        self.assertEqual((io.reads, io.writes), ([], []))
        self.assertTrue(io.notes)

    def test_a_computed_output_path_is_noted(self):
        io = self.io({"name": "Evaluate_Expression", "expression": "1",
                      "save_to": '="out_" + @i'})
        self.assertEqual(self.names(io.reads), ["i"])
        self.assertEqual(io.writes, [])
        self.assertTrue(io.notes)


class GraphFlowTest(unittest.TestCase):
    def test_actions_get_ids_and_flow_in_order(self):
        graph = build_graph([setv("a = 1"), setv("b = 2"), setv("c = 3")])
        self.assertEqual([n.id for n in graph.node_list()],
                         ["a1", "a2", "a3"])
        self.assertEqual(
            [(e.src, e.dst, e.kind) for e in graph.flow_edges],
            [("a1", "a2", "next"), ("a2", "a3", "next")])

    def test_a_block_flows_into_its_children_and_a_loop_repeats(self):
        graph = build_graph([
            {"name": "For_Each", "source": "@rows", "item_var": "r",
             "children": [setv("a = 1"), setv("b = 2")]},
            setv("after = 1"),
        ], {"rows": [1]})
        edges = {(e.src, e.dst, e.kind) for e in graph.flow_edges}
        self.assertIn(("a1", "a2", "body"), edges)
        self.assertIn(("a2", "a3", "next"), edges)
        self.assertIn(("a3", "a1", "repeat"), edges)
        self.assertIn(("a1", "a4", "next"), edges)
        self.assertEqual(graph.nodes["a1"].kind, "block")
        self.assertEqual(graph.nodes["a2"].depth, 1)

    def test_comments_are_notes_outside_the_flow(self):
        graph = build_graph([
            setv("a = 1"),
            {"name": "Comment", "note": "remember"},
            setv("b = 2")])
        self.assertEqual(graph.nodes["a2"].kind, "note")
        self.assertEqual([(e.src, e.dst) for e in graph.flow_edges],
                         [("a1", "a3")])

    def test_if_else_chain_follows_the_list_order(self):
        graph = build_graph([
            setv("x = 1"),
            {"name": "If_Condition", "condition": "@x == 1",
             "children": [setv("y = 1")]},
            {"name": "Else_Block", "children": [setv("y = 2")]},
            setv("z = @y")])
        edges = {(e.src, e.dst, e.kind) for e in graph.flow_edges}
        self.assertIn(("a2", "a4", "next"), edges)
        self.assertIn(("a4", "a6", "next"), edges)
        self.assertEqual(sum(1 for e in graph.flow_edges
                             if e.kind == "next"), 3)


class GraphVariablesTest(unittest.TestCase):
    def test_a_reader_is_wired_to_the_last_writer_only(self):
        graph = build_graph([
            setv("x = 1"), setv("x = 2"), setv("y = @x")])
        self.assertEqual(wires(graph, "x"), [("a2", "a3")])

    def test_a_dictionary_fans_out_into_the_parts_that_are_read(self):
        graph = build_graph([
            setv('user = {"name": "a", "age": 3}'),
            setv("n = @user.name"), setv("a = @user.age"),
            setv("whole = @user")])
        writer = graph.nodes["a1"]
        port = writer.outputs[0]
        self.assertEqual(port.kind, ports.DICT)
        self.assertEqual([c.label for c in port.children],
                         [".name", ".age"])
        edges = {(e.dst, e.src_key[2], e.dst_key[2]) for e in graph.data_edges}
        self.assertEqual(edges, {
            ("a2", ("name",), ("name",)),
            ("a3", ("age",), ("age",)),
            ("a4", (), ()),
        })

    def test_writing_one_key_leaves_the_rest_with_the_whole_writer(self):
        graph = build_graph([
            setv('user = {"name": "a", "age": 3}'),
            setv('user.name = "b"'),
            setv("n = @user.name"), setv("a = @user.age"),
            setv("whole = @user")])
        by_reader = {}
        for edge in graph.data_edges:
            by_reader.setdefault(edge.dst, set()).add(edge.src)
        # The name comes from the later write, the age from the first.
        self.assertEqual(by_reader["a3"], {"a2"})
        self.assertEqual(by_reader["a4"], {"a1"})
        # Reading the whole thing needs both writers.
        self.assertEqual(by_reader["a5"], {"a1", "a2"})
        self.assertEqual(
            [c.label for c in graph.nodes["a2"].outputs[0].children], [])
        self.assertEqual(graph.nodes["a2"].outputs[0].label, "user.name")

    def test_the_two_sides_of_an_if_both_reach_the_reader(self):
        graph = build_graph([
            setv("f = 0"),
            {"name": "If_Condition", "condition": "@f == 0",
             "children": [setv("f = 1")]},
            {"name": "Else_Block", "children": [setv("f = 2")]},
            setv("r = @f")])
        self.assertEqual(wires(graph, "f"),
                         [("a1", "a2"), ("a3", "a6"), ("a5", "a6")])

    def test_an_if_without_else_also_lets_the_earlier_value_through(self):
        graph = build_graph([
            setv("f = 0"),
            {"name": "If_Condition", "condition": "@f == 0",
             "children": [setv("f = 1")]},
            setv("r = @f")])
        self.assertEqual(wires(graph, "f"),
                         [("a1", "a2"), ("a1", "a4"), ("a3", "a4")])

    def test_a_loop_variable_comes_from_the_loop_and_the_body_carries_on(self):
        graph = build_graph([
            {"name": "For_Each", "source": "@rows", "item_var": "row",
             "children": [setv("acc = @acc + @row")]},
        ], {"rows": [1, 2]})
        by = {(e.src, e.dst, e.root, e.carried) for e in graph.data_edges}
        self.assertIn(("@variables", "a1", "rows", False), by)
        self.assertIn(("a1", "a2", "row", False), by)
        # The accumulator is read before anything set it, and again from the
        # previous trip around the loop.
        self.assertIn(("a2", "a2", "acc", True), by)
        self.assertTrue(graph.nodes["a2"].inputs[0].unresolved)
        self.assertEqual(graph.unresolved, 1)

    def test_what_a_try_sets_is_visible_in_its_catch(self):
        graph = build_graph([
            {"name": "Try_Catch", "save_to": "err", "children": [
                {"name": "Wait", "seconds": "1"}]},
            {"name": "Catch_Block", "children": [
                setv("shown = @err")]},
            setv("after = @err")])
        self.assertEqual(wires(graph, "err"), [("a1", "a4"), ("a1", "a5")])

    def test_project_variables_are_a_source_card(self):
        graph = build_graph(
            [setv("n = @rows[0]"), setv("m = @settings.url")],
            {"rows": [1, 2, 3], "settings": {"url": "x", "limit": 3},
             "unused": 5})
        source = graph.source
        self.assertIsNotNone(source)
        self.assertEqual(source.kind, "source")
        labels = {p.label: (p.kind, p.size) for p in source.outputs}
        self.assertEqual(labels, {"rows": (ports.LIST, "[3]"),
                                  "settings": (ports.DICT, "{2}")})
        self.assertEqual([c.label for c in source.outputs[0].children],
                         ["[0]"])
        self.assertEqual(graph.unresolved, 0)

    def test_a_variable_nothing_sets_is_flagged(self):
        graph = build_graph([setv("a = @ghost")])
        self.assertTrue(graph.nodes["a1"].inputs[0].unresolved)
        self.assertEqual(graph.data_edges, [])
        self.assertIsNone(graph.source)

    def test_deleting_a_variable_ends_its_wires(self):
        graph = build_graph([
            setv("a = 1"),
            {"name": "Delete_Variable", "variable": "@a"},
            setv("b = @a")])
        self.assertEqual(wires(graph, "a"), [("a1", "a2")])
        self.assertTrue(graph.nodes["a3"].inputs[0].unresolved)

    def test_moving_a_variable_hands_it_to_the_new_name(self):
        graph = build_graph([
            setv("a = 1"),
            {"name": "Move_Variable", "source": "@a", "destination": "@c"},
            setv("d = @c"), setv("e = @a")])
        self.assertEqual(wires(graph, "c"), [("a2", "a3")])
        self.assertTrue(graph.nodes["a4"].inputs[0].unresolved)

    def test_a_dynamic_index_reads_the_index_and_the_list(self):
        graph = build_graph([setv("i = 1"), setv("l = [1, 2]"),
                             setv("x = @l[@i]")])
        self.assertEqual(wires(graph), [("a1", "a3"), ("a2", "a3")])

    def test_the_kind_of_an_input_follows_its_writer(self):
        graph = build_graph([
            {"name": "Get_Page_Title", "save_to": "title"},
            setv("t = @title")])
        self.assertEqual(graph.nodes["a1"].outputs[0].kind, ports.TEXT)
        self.assertEqual(graph.nodes["a2"].inputs[0].kind, ports.TEXT)

    def test_a_card_does_not_wire_to_itself_on_the_first_trip(self):
        graph = build_graph([setv("x = 1"), setv("x = @x + 1")])
        self.assertEqual(wires(graph, "x"), [("a1", "a2")])

    def test_ports_can_be_found_by_key(self):
        graph = build_graph([setv('u = {"n": 1}'), setv("v = @u.n")])
        self.assertIsNotNone(graph.nodes["a1"].port(OUT, "u", ()))
        self.assertIsNotNone(graph.nodes["a1"].port(OUT, "u", ("n",)))
        self.assertIsNotNone(graph.nodes["a2"].port(IN, "u", ("n",)))
        self.assertIsNone(graph.nodes["a2"].port(IN, "zzz", ()))

    def test_a_long_project_builds_quickly(self):
        import time

        actions = [setv(f"v{i} = @v{i - 1}") for i in range(1, 3000)]
        actions.insert(0, setv("v0 = 1"))
        start = time.perf_counter()
        graph = build_graph(actions)
        self.assertLess(time.perf_counter() - start, 3.0)
        self.assertEqual(len(graph.data_edges), 2999)


if __name__ == "__main__":
    unittest.main()
