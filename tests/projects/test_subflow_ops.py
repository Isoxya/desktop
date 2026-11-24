# -*- coding: utf-8 -*-
"""Renaming, deleting and moving a project's subflows."""

import unittest

from isoxya.graph.edit import GraphEditError
from isoxya.graph.subflow_ops import (
    calls_of, create_local, delete_local, delete_unused, move_local,
    rename_local, unused,
)
from isoxya.projects.core.local_subflows import (
    find_local, is_local, local_record, visible_subflows,
)
from tests.projects.test_extract_subflow import Target, setv


def call(name):
    return {"name": "Call_Subflow", "subflow": name, "arguments": "",
            "save_to": ""}


class OpsTarget(Target):
    """A target with the project's local subflows."""

    def __init__(self, actions, locals_=()):
        super().__init__(actions)
        self.local_subflows = list(locals_)
        self.active_local_subflow = ""
        self.active_subflow_id = None

    @property
    def subflows(self):
        return visible_subflows(self.local_subflows)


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

    def test_bad_and_taken_names_are_refused(self):
        t = OpsTarget([], [helper("Taken")])
        for bad in ("", "a=b", "taken", "TAKEN"):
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
        t = OpsTarget([call("A")], [helper("A"), helper("B")])
        for bad in ("", "a=b", "b"):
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


class MoveTest(unittest.TestCase):
    def test_moving_a_card_above_or_under_is_one_undo_step(self):
        t = OpsTarget([], [helper("A"), helper("B"), helper("C")])
        self.assertTrue(move_local(t, "C", "A", "above"))
        self.assertEqual([r["name"] for r in t.local_subflows],
                         ["C", "A", "B"])
        self.assertTrue(move_local(t, "C", "B", "under"))
        self.assertEqual([r["name"] for r in t.local_subflows],
                         ["A", "B", "C"])
        self.assertEqual(len(t.undo), 2)

    def test_moving_onto_itself_or_a_missing_name_changes_nothing(self):
        t = OpsTarget([], [helper("A"), helper("B")])
        self.assertFalse(move_local(t, "A", "A", "above"))
        with self.assertRaises(GraphEditError):
            move_local(t, "A", "Missing", "above")
        self.assertEqual([r["name"] for r in t.local_subflows], ["A", "B"])
        self.assertEqual(t.undo, [])


if __name__ == "__main__":
    unittest.main()
