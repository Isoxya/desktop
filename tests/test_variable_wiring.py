# -*- coding: utf-8 -*-
"""One action output, one destination; variables fan out."""

import unittest

from webstudio.graph.model import IN, OUT, Port
from webstudio.graph import wiring
from webstudio.variables import registry as reg


class FakeTarget:
    def __init__(self, actions, registry=None):
        self.actions = actions
        self.variable_meta = registry if registry is not None else []
        self.variables = {}
        self.view_state = None
        self.undos = 0
        self.changes = 0

    def push_undo_state(self):
        self.undos += 1

    def command_changed(self, variables=False):
        self.changes += 1


def producer():
    return {"id": "a1", "name": "Get_Page_Title", "save_to": ""}


def consumer():
    return {"id": "a2", "name": "Set_Variable", "assignment": "second = @x"}


class WiringTest(unittest.TestCase):
    def test_direct_wire_creates_one_hidden_value(self):
        source, dest = producer(), consumer()
        target = FakeTarget([source, dest])
        out = Port(OUT, "title", (), params=["save_to"], owner="a1")
        inp = Port(IN, "x", (), params=["assignment"], owner="a2")
        name = wiring.connect_action_output(target, "a1", out, "a2", inp)
        self.assertTrue(name.startswith(wiring.HIDDEN_PREFIX))
        self.assertEqual(source["save_to"], name)
        self.assertEqual(dest["assignment"], f"second = @{name}")
        self.assertEqual(len(target.variable_meta), 1)
        self.assertTrue(target.variable_meta[0].hidden)
        self.assertEqual(target.undos, 1)

    def test_stub_output_creates_a_hidden_value(self):
        source = {"id": "a1", "name": "Get_Page_Title", "save_to": ""}
        dest = {"id": "a2", "name": "Set_Variable",
                "assignment": "copy = @x"}
        target = FakeTarget([source, dest])
        out = Port(OUT, "title", (), params=["save_to"], owner="a1",
                   field="save_to", stub=True)
        inp = Port(IN, "x", (), params=["assignment"], owner="a2")
        name = wiring.connect_action_output(target, "a1", out, "a2", inp)
        self.assertEqual(source["save_to"], name)
        self.assertEqual(dest["assignment"], "copy = @" + name)
        self.assertTrue(target.variable_meta[0].hidden)

    def test_implicit_default_output_can_be_wired_directly(self):
        # New actions carry their schema default as a written setting, so a
        # field the user never filled looks bound to the graph builder.  It is
        # not a chosen destination and there is no card to wire from.
        source = {"id": "a1", "name": "Get_Page_Title",
                  "save_to": "page_title"}
        dest = {"id": "a2", "name": "String_Operation",
                "operation": "Length", "text": "", "save_to": ""}
        target = FakeTarget([source, dest])
        out = Port(OUT, "page_title", (), params=["save_to"], owner="a1")
        inp = Port(IN, "text", (), params=["text"], owner="a2")
        name = wiring.connect_action_output(target, "a1", out, "a2", inp)
        self.assertEqual(source["save_to"], name)
        self.assertEqual(dest["text"], "@" + name)

    def test_wire_into_an_empty_assignment_stays_an_assignment(self):
        source = {"id": "a1", "name": "API_Call", "url": "x", "save_to": ""}
        dest = {"id": "a2", "name": "Set_Variable", "assignment": ""}
        target = FakeTarget([source, dest])
        out = Port(OUT, "~a1:save_to", (), params=["save_to"], owner="a1",
                   stub=True)
        inp = Port(IN, "~a2:assignment", (), params=["assignment"], owner="a2",
                   stub=True)
        name = wiring.connect_action_output(target, "a1", out, "a2", inp)
        self.assertEqual(source["save_to"], name)
        self.assertEqual(dest["assignment"], f"{name} = @{name}")
        from webstudio.graph.model import build_graph
        from webstudio.graph.level import build_level
        graph = build_graph(target.actions, {}, target.variable_meta)
        self.assertEqual(len(graph.data_edges), 1)
        self.assertEqual(len(build_level(graph).tokens), 1)

    def test_wire_from_an_empty_assignment_stays_an_assignment(self):
        source = {"id": "a1", "name": "Set_Variable", "assignment": ""}
        dest = {"id": "a2", "name": "String_Operation",
                "operation": "Length", "text": "", "save_to": ""}
        target = FakeTarget([source, dest])
        out = Port(OUT, "~a1:assignment", (), params=["assignment"], owner="a1",
                   stub=True)
        inp = Port(IN, "text", (), params=["text"], owner="a2", stub=True)
        name = wiring.connect_action_output(target, "a1", out, "a2", inp)
        self.assertEqual(source["assignment"], f"{name} = ")
        self.assertEqual(dest["text"], "@" + name)

    def test_assignment_reports_its_target_not_the_value_it_reads(self):
        action = {"id": "a1", "name": "Set_Variable",
                  "assignment": "copy = @source"}
        port = Port(OUT, "copy", (), params=["assignment"], owner="a1")
        self.assertEqual(wiring.output_reference(action, port).root, "copy")

    def test_bare_reference_assignment_is_not_a_bound_output(self):
        # A stale wire can leave ``assignment = @__value_1``: that reads a
        # value, it does not write a variable, and no wire is drawn for it.
        source = {"id": "a1", "name": "Math_Operation",
                  "assignment": "@__value_1", "operation": "Add"}
        dest = {"id": "a2", "name": "String_Operation",
                "operation": "Length", "text": "", "save_to": ""}
        target = FakeTarget([source, dest])
        port = Port(OUT, "~a1:assignment", (), stub=True,
                    params=["assignment"], owner="a1")
        self.assertIsNone(wiring.output_reference(source, port))
        out = Port(OUT, "x", (), params=["assignment"], owner="a1")
        inp = Port(IN, "text", (), params=["text"], owner="a2")
        name = wiring.connect_action_output(target, "a1", out, "a2", inp)
        self.assertEqual(source["assignment"], f"{name} = @__value_1")
        self.assertEqual(dest["text"], "@" + name)

    def test_an_unwritten_hidden_value_is_removed_from_its_reader(self):
        reader = {"id": "a2", "name": "String_Operation",
                  "operation": "Length", "text": "@__value_1",
                  "save_to": ""}
        registry = [reg.Variable("__value_1", hidden=True, generated=True)]
        target = FakeTarget([reader], registry)
        self.assertEqual(wiring.cleanup_orphans(target), ["__value_1"])
        self.assertEqual(reader["text"], "")
        self.assertEqual(target.variable_meta, [])

    def test_an_unread_hidden_value_is_removed_from_its_writer(self):
        source = {"id": "a1", "name": "Get_Page_Title",
                  "save_to": "__value_1"}
        registry = [reg.Variable("__value_1", hidden=True, generated=True)]
        target = FakeTarget([source], registry)
        self.assertEqual(wiring.cleanup_orphans(target), ["__value_1"])
        self.assertEqual(source["save_to"], "")
        self.assertEqual(target.variable_meta, [])

    def test_rewiring_a_written_but_unread_hidden_value(self):
        source = {"id": "a1", "name": "Get_Page_Title",
                  "save_to": "__value_1"}
        dest = {"id": "a2", "name": "String_Operation",
                "operation": "Length", "text": "", "save_to": ""}
        registry = [reg.Variable("__value_1", hidden=True, generated=True)]
        target = FakeTarget([source, dest], registry)
        source_port = Port(OUT, "__value_1", (), params=["save_to"],
                           owner="a1")
        dest_port = Port(IN, "text", (), params=["text"], owner="a2")
        name = wiring.connect_action_output(
            target, "a1", source_port, "a2", dest_port)
        self.assertEqual(source["save_to"], name)
        self.assertEqual(dest["text"], "@" + name)
        self.assertEqual([v.name for v in registry], [name])

    def test_opening_an_old_project_keeps_only_used_hidden_values(self):
        actions = [
            {"id": "a1", "name": "Get_Page_Title", "save_to": "__value_1"},
            {"id": "a2", "name": "Math_Operation",
             "assignment": "__value_2 = @__value_1", "operation": "Add"},
            {"id": "a3", "name": "Prompt_AI", "prompt": "@__value_9",
             "save_to": ""},
        ]
        registry = []
        wiring.restore_hidden_references(actions, registry)
        # __value_1 has a writer and a reader; __value_2 has no reader and
        # __value_9 has no writer, so both half-wires are removed.
        self.assertEqual([item.name for item in registry], ["__value_1"])
        self.assertTrue(registry[0].hidden and registry[0].generated)
        self.assertEqual(actions[1]["assignment"], "")
        self.assertEqual(actions[2]["prompt"], "")

    def test_redrawing_an_existing_wire_is_not_refused(self):
        source = {"id": "a1", "name": "Prompt_AI", "prompt": "@x",
                  "save_to": "__value_1"}
        dest = {"id": "a2", "name": "Math_Operation",
                "assignment": "__value_2 = @__value_1",
                "operation": "Add"}
        target = FakeTarget([source, dest])
        out = Port(OUT, "__value_1", (), params=["save_to"], owner="a1")
        inp = Port(IN, "__value_1", (), params=["assignment"], owner="a2")
        self.assertEqual(
            wiring.connect_action_output(target, "a1", out, "a2", inp),
            "@__value_1")
        self.assertEqual(dest["assignment"], "__value_2 = @__value_1")
        self.assertEqual(target.variable_meta, [])

    def test_second_destination_is_refused(self):
        source, dest = producer(), consumer()
        target = FakeTarget([source, dest])
        out = Port(OUT, "title", (), params=["save_to"], owner="a1")
        inp = Port(IN, "x", (), params=["assignment"], owner="a2")
        wiring.connect_action_output(target, "a1", out, "a2", inp)
        third = {"id": "a3", "name": "Set_Variable",
                 "assignment": "third = @y"}
        target.actions.append(third)
        third_in = Port(IN, "y", (), params=["assignment"], owner="a3")
        with self.assertRaises(wiring.WiringError):
            wiring.connect_action_output(target, "a1", out, "a3", third_in)

    def test_variable_output_can_fan_out(self):
        source = {"id": "a1", "name": "Open_URL", "url": ""}
        first = {"id": "a2", "name": "Set_Variable",
                 "assignment": "a = @site"}
        second = {"id": "a3", "name": "Set_Variable",
                  "assignment": "b = @site"}
        target = FakeTarget([source, first, second])
        inp1 = Port(IN, "site", (), params=["url"], owner="a2")
        inp2 = Port(IN, "site", (), params=["url"], owner="a3")
        wiring.bind_variable_output_to_input(target, "site", "a2", inp1)
        wiring.bind_variable_output_to_input(target, "site", "a3", inp2)
        self.assertEqual(first["assignment"], "a = @site")
        self.assertEqual(second["assignment"], "b = @site")

    def test_validation_refuses_an_output_with_two_destinations(self):
        action = {"id": "a1", "name": "Get_Page_Title",
                  "save_to": "@a @b"}
        problems = wiring.validate_bindings([action])
        self.assertTrue(any("one" in problem for problem in problems))

    def test_multiple_writers_are_allowed(self):
        first = {"id": "a1", "name": "Set_Variable",
                 "assignment": "first = 1"}
        second = {"id": "a2", "name": "Set_Variable",
                  "assignment": "first = 2"}
        target = FakeTarget([first, second])
        out1 = Port(OUT, "first", (), params=["assignment"], owner="a1")
        out2 = Port(OUT, "first", (), params=["assignment"], owner="a2")
        wiring.bind_output_to_variable(target, "a1", out1, "first")
        wiring.bind_output_to_variable(target, "a2", out2, "first")
        self.assertEqual(first["assignment"], "first = 1")
        self.assertEqual(second["assignment"], "first = 2")


if __name__ == "__main__":
    unittest.main()
