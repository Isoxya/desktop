# -*- coding: utf-8 -*-
"""Renaming, deleting and moving a project's subflows."""

import os
import tempfile
import unittest

from webstudio.graph.edit import GraphEditError
from webstudio.graph.subflow_ops import (
    calls_of, copy_to_project, create_local, delete_local, delete_unused,
    promote_local, rename_local, unused,
)
from webstudio.project.local_subflows import (
    find_local, is_local, local_record, visible_subflows,
)
from webstudio.project.subflows import (
    create_subflow, load_library,
)
from tests.test_extract_subflow import Target, setv


def call(name):
    return {"name": "Call_Subflow", "subflow": name, "arguments": "",
            "save_to": ""}


class OpsTarget(Target):
    """A target that also knows the library, as the editor's does."""

    def __init__(self, actions, locals_=(), library=()):
        super().__init__(actions)
        self.local_subflows = list(locals_)
        self.library = list(library)
        self.active_local_subflow = ""
        self.active_subflow_id = None

    @property
    def subflows(self):
        return visible_subflows(self.local_subflows, self.library)


def helper(name, *actions):
    return local_record(name, list(actions) or [setv("a = 1")])


class CreateTest(unittest.TestCase):
    def test_a_new_subflow_is_empty_and_one_undo_step(self):
        t = OpsTarget([setv("a = 1")])
        record = create_local(t, "  My   helper ")
        self.assertEqual((record["name"], record["actions"],
                          record["variables"]), ("My helper", [], {}))
        self.assertTrue(is_local(record))
        self.assertIs(find_local(t.local_subflows, "my helper"), record)
        self.assertEqual((len(t.undo), t.changes), (1, 1))

    def test_bad_taken_and_library_names_are_refused(self):
        t = OpsTarget([], [helper("Taken")],
                      [{"name": "Lib", "id": "Lib", "path": "/x"}])
        for bad in ("", "a=b", "taken", "LIB"):
            with self.assertRaises(GraphEditError, msg=bad):
                create_local(t, bad)
        t.locked = True
        with self.assertRaises(GraphEditError):
            create_local(t, "Fine")
        self.assertEqual((t.undo, len(t.local_subflows)), ([], 1))


class RenameTest(unittest.TestCase):
    def test_every_caller_follows_the_new_name(self):
        outer = helper("Outer", call("Inner"))
        t = OpsTarget([call("Inner"), call("inner"), call("Other")],
                      [helper("Inner"), outer])
        self.assertEqual(rename_local(t, "Inner", "Renamed"), 3)
        self.assertEqual([a["subflow"] for a in t.actions],
                         ["Renamed", "Renamed", "Other"])
        self.assertEqual(outer["actions"][0]["subflow"], "Renamed")
        self.assertEqual(find_local(t.local_subflows, "Renamed")["id"],
                         "Renamed")
        self.assertEqual(len(t.undo), 1)

    def test_refused_names_change_nothing(self):
        t = OpsTarget([call("A")], [helper("A"), helper("B")],
                      [{"name": "Lib", "id": "Lib", "path": "/x"}])
        for bad in ("", "a=b", "b", "lib"):
            with self.assertRaises(GraphEditError, msg=bad):
                rename_local(t, "A", bad)
        with self.assertRaises(GraphEditError):
            rename_local(t, "Nope", "C")
        self.assertEqual((t.undo, t.actions[0]["subflow"]), ([], "A"))

    def test_the_same_name_or_a_new_case_is_allowed(self):
        t = OpsTarget([call("a")], [helper("a")])
        self.assertEqual(rename_local(t, "a", "a"), 0)
        self.assertEqual(rename_local(t, "a", "A"), 1)
        self.assertEqual(t.local_subflows[0]["name"], "A")

    def test_the_subflow_being_edited_keeps_its_place(self):
        t = OpsTarget([call("A")], [helper("A")])
        t.active_local_subflow = "A"
        t.renamed = None
        t.rename_active_local = lambda name: setattr(t, "renamed", name)
        rename_local(t, "A", "B")
        self.assertEqual((t.renamed, t.active_subflow_id), ("B", "B"))


class DeleteTest(unittest.TestCase):
    def test_a_called_subflow_stays_and_an_unused_one_goes(self):
        t = OpsTarget([call("Used")], [helper("Used"), helper("Spare")])
        self.assertEqual([r["name"] for r in unused(t)], ["Spare"])
        with self.assertRaises(GraphEditError):
            delete_local(t, "Used")
        delete_local(t, "Spare")
        self.assertEqual([r["name"] for r in t.local_subflows], ["Used"])
        self.assertEqual(len(t.undo), 1)

    def test_a_call_inside_another_subflow_counts(self):
        t = OpsTarget([call("Outer")],
                      [helper("Outer", call("Inner")), helper("Inner")])
        self.assertEqual(unused(t), [])
        self.assertEqual(len(calls_of(t, "inner")), 1)

    def test_deleting_all_unused_is_one_step(self):
        t = OpsTarget([call("Used")],
                      [helper("Used"), helper("A"), helper("B")])
        self.assertEqual(delete_unused(t), 2)
        self.assertEqual(len(t.undo), 1)
        self.assertEqual(delete_unused(t), 0)
        self.assertEqual(len(t.undo), 1)

    def test_the_open_one_is_not_deleted(self):
        t = OpsTarget([], [helper("Spare")])
        t.active_local_subflow = "Spare"
        with self.assertRaises(GraphEditError):
            delete_local(t, "Spare")
        self.assertEqual(delete_unused(t), 0)


class LibraryTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)

    def test_promoting_moves_it_to_the_library_and_calls_still_resolve(self):
        t = OpsTarget([call("Greet")], [helper("Greet", setv("m = hi"))])
        path = promote_local(t, "Greet", self.directory.name)
        self.assertTrue(os.path.isfile(path))
        self.assertEqual(t.local_subflows, [])
        library = load_library(self.directory.name)
        self.assertEqual([r["name"] for r in library], ["Greet"])
        self.assertEqual(library[0]["actions"][0]["assignment"], "m = hi")
        self.assertEqual(len(t.undo), 1)

    def test_promoting_is_refused_when_it_would_clash_or_break(self):
        t = OpsTarget([], [helper("Greet")],
                      [{"name": "greet", "id": "greet", "path": "/x"}])
        with self.assertRaises(GraphEditError):
            promote_local(t, "Greet", self.directory.name)
        t = OpsTarget([], [helper("A", call("B")), helper("B")])
        with self.assertRaises(GraphEditError):
            promote_local(t, "A", self.directory.name)
        self.assertEqual(len(t.local_subflows), 2)
        self.assertEqual(load_library(self.directory.name), [])

    def test_copying_a_library_subflow_makes_an_editable_project_copy(self):
        create_subflow("Shared", [setv("x = 1")], {"who": "all"},
                       directory=self.directory.name,
                       subflow_inputs=["who"],
                       subflow_description="Shared helper")
        library = load_library(self.directory.name)
        t = OpsTarget([call("Shared")], library=library)
        record = copy_to_project(t, "Shared")
        self.assertTrue(is_local(record))
        self.assertEqual(record["variables"], {"who": "all"})
        self.assertEqual(record["subflow_inputs"], ["who"])
        self.assertEqual(record["subflow_description"], "Shared helper")
        self.assertEqual(record["actions"][0]["assignment"], "x = 1")
        # The copy is what a call finds now; the library file is unchanged.
        from webstudio.project.subflows import find_subflow
        self.assertIs(find_subflow(t.subflows, "Shared"), record)
        self.assertEqual(len(load_library(self.directory.name)), 1)
        record["actions"].append(setv("y = 2"))
        self.assertEqual(
            len(load_library(self.directory.name)[0]["actions"]), 1)

    def test_copying_twice_or_a_missing_one_is_refused(self):
        create_subflow("Shared", [], {}, directory=self.directory.name)
        t = OpsTarget([], library=load_library(self.directory.name))
        copy_to_project(t, "Shared")
        with self.assertRaises(GraphEditError):
            copy_to_project(t, "Shared")
        with self.assertRaises(GraphEditError):
            copy_to_project(t, "Nothing")


if __name__ == "__main__":
    unittest.main()
