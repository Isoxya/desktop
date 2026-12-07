# -*- coding: utf-8 -*-
"""Subflows stored inside a project: the file, the names, what a call sees."""

import os
import tempfile
import unittest

from isoxya.projects.core import load_app_state, save_app_state
from isoxya.projects.core.errors import StateLoadError
from isoxya.projects.core.local_subflows import (
    clean_name, find_local, from_storage, is_local, local_record,
    name_problem, to_storage, unique_name, visible_subflows,
)
from isoxya.projects.core.subflows import find_subflow, input_names

CONFIG = {}


def setv(text):
    return {"name": "Set_Variable", "assignment": text}


def helper(name="Greet", **extra):
    return local_record(
        name, [setv("msg = @who")], {"who": "world"}, ["who"],
        "Says hello", {"who": "Whom to greet"}, **extra)


class NamesTest(unittest.TestCase):
    def test_names_are_tidied_and_checked(self):
        self.assertEqual(clean_name("  Log   in \n"), "Log in")
        self.assertEqual(name_problem("Log in"), "")
        for bad in ("", "   ", "a=b", "@x", "x" * 81):
            self.assertTrue(name_problem(bad), repr(bad))

    def test_unique_and_find_ignore_case(self):
        records = [helper("Greet"), helper("Greet 2")]
        self.assertIs(find_local(records, "greet"), records[0])
        self.assertIsNone(find_local(records, "nothing"))
        self.assertEqual(unique_name(records, "Greet"), "Greet 3")
        self.assertEqual(unique_name(records, "Other"), "Other")
        self.assertEqual(unique_name([], ""), "Subflow")


class VisibleTest(unittest.TestCase):
    def test_local_subflows_are_what_a_call_can_name(self):
        local = [helper("Greet")]
        visible = visible_subflows(local)
        self.assertEqual(visible, local)
        self.assertIs(find_subflow(visible, "Greet"), local[0])
        self.assertIs(find_subflow(visible, "greet"), local[0])

    def test_a_local_record_has_the_subflow_shape(self):
        record = helper()
        self.assertTrue(is_local(record))
        self.assertEqual(record["path"], "")
        self.assertEqual(input_names(record), ["who"])
        self.assertTrue(record["loaded"])
        self.assertFalse(is_local({"name": "x"}))


class StorageTest(unittest.TestCase):
    def test_a_record_survives_the_json_form(self):
        records = from_storage(to_storage([helper()]))
        self.assertEqual(len(records), 1)
        record = records[0]
        self.assertEqual(record["name"], "Greet")
        self.assertEqual(record["subflow_inputs"], ["who"])
        self.assertEqual(record["subflow_description"], "Says hello")
        self.assertEqual(record["subflow_input_descriptions"],
                         {"who": "Whom to greet"})
        self.assertEqual(record["variables"], {"who": "world"})
        self.assertEqual(record["actions"][0]["id"], "a1")
        self.assertTrue(record["local"])

    def test_call_tab_profile_and_resolution_survive_the_json_form(self):
        record = local_record(
            "Tabbed", [setv("a = 1")], {}, tab_mode="separate",
            tab_profile="Work", resolution="1440x900")
        restored = from_storage(to_storage([record]))[0]
        self.assertEqual(restored["subflow_tab_mode"], "separate")
        self.assertEqual(restored["subflow_tab_profile"], "Work")
        self.assertEqual(restored["subflow_resolution"], "1440x900")

    def test_empty_options_are_left_out_of_the_file(self):
        stored = to_storage([local_record("Plain", [setv("a = 1")])])
        self.assertEqual(set(stored[0]),
                         {"name", "actions", "variables"})

    def test_a_bad_resolution_is_refused_and_legacy_protection_is_ignored(self):
        with self.assertRaises(StateLoadError):
            from_storage([{
                "name": "Wrong", "actions": [], "variables": {},
                "resolution": "wide",
            }])
        restored = from_storage([{
            "name": "Old", "actions": [], "variables": {},
            "protected": True,
        }])[0]
        self.assertNotIn("subflow_protected", restored)
        self.assertIsNone(restored["subflow_resolution"])

    def test_a_bad_file_is_refused_rather_than_dropped(self):
        for bad in ("x", {"a": 1}, ["x"], [{"name": ""}],
                    [{"name": "A", "actions": "no"}],
                    [{"name": "A", "variables": []}],
                    [{"name": "A"}, {"name": "a"}]):
            with self.assertRaises(StateLoadError, msg=repr(bad)):
                from_storage(bad)
        self.assertEqual(from_storage(None), [])


class ProjectFileTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = os.path.join(self.directory.name, "p.isy")

    def save(self, **kwargs):
        self.assertTrue(save_app_state(
            self.path, [{"name": "Call_Subflow", "subflow": "Greet",
                         "arguments": "who=Ann", "save_to": "r"}],
            {"x": 1}, CONFIG, **kwargs))

    def load(self, **kwargs):
        return load_app_state(self.path, {}, CONFIG, **kwargs)

    def test_local_subflows_are_saved_in_the_project_and_read_back(self):
        self.save(local_subflows=[helper()])
        result = self.load(include_local_subflows=True)
        records = result[-1]
        self.assertEqual([r["name"] for r in records], ["Greet"])
        self.assertEqual(records[0]["actions"][0]["assignment"],
                         "msg = @who")
        self.assertEqual(result[0][0]["name"], "Call_Subflow")

    def test_a_project_without_them_loads_with_an_empty_list(self):
        self.save()
        self.assertEqual(self.load(include_local_subflows=True)[-1], [])
        self.assertEqual(len(self.load()), 5)

    def test_missing_files_give_an_empty_list_too(self):
        result = load_app_state(
            os.path.join(self.directory.name, "none.isy"), {}, CONFIG,
            include_local_subflows=True)
        self.assertEqual(result[-1], [])

    def test_the_flag_is_the_last_item_after_every_other_flag(self):
        self.save(local_subflows=[helper()])
        result = self.load(
            include_run=True, include_mode=True, include_project=True,
            include_subflow_inputs=True,
            include_subflow_description=True,
            include_subflow_input_descriptions=True,
            include_subflow_tab=True,
            include_subflow_resolution=True,
            include_local_subflows=True)
        self.assertEqual(len(result), 16)
        self.assertEqual(result[-1][0]["name"], "Greet")

    def test_a_secret_in_a_local_subflow_stops_the_save(self):
        from isoxya.secrets import SecretStr
        record = local_record(
            "Leak", [{"name": "Type_Text", "text": SecretStr("hunter2")}])
        written = save_app_state(
            self.path, [], {}, CONFIG, local_subflows=[record])
        self.assertFalse(written)
        self.assertFalse(os.path.exists(self.path))

    def test_a_bundle_profile_rewrite_keeps_and_repoints_local_subflows(self):
        from isoxya.projects.core.bundle import _rewrite_project
        record = helper()
        record["subflow_tab_mode"] = "separate"
        record["subflow_tab_profile"] = "Embedded"
        self.save(local_subflows=[record])
        _rewrite_project(self.path, {"Embedded": "Installed"})
        records = self.load(include_local_subflows=True)[-1]
        self.assertEqual([r["name"] for r in records], ["Greet"])
        self.assertEqual(records[0]["subflow_tab_profile"], "Installed")

    def test_choosing_an_existing_profile_repoints_local_subflows(self):
        from isoxya.projects.core.bundle import set_project_profile
        record = helper()
        record["subflow_tab_mode"] = "separate"
        record["subflow_tab_profile"] = "Embedded"
        self.save(local_subflows=[record])
        set_project_profile(
            self.path, "Installed", replace_profile="Embedded")
        records = self.load(include_local_subflows=True)[-1]
        self.assertEqual(records[0]["subflow_tab_profile"], "Installed")


if __name__ == "__main__":
    unittest.main()
