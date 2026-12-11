# -*- coding: utf-8 -*-
"""Extensions: custom actions shipped in a .isy file."""

import copy
import json
import os
import tempfile
import unittest
from unittest import mock

from isoxya.actions import registry
from isoxya.actions.registry import (
    ACTION_CATALOG, ACTION_SCHEMA, ACTION_SPECS, get_spec, new_action,
    normalize_action, validate_action,
)
from isoxya.actions.runtime.interpreter import execute_actions
from isoxya.actions.spec import ParamType
from isoxya.ui.editor.dialogs.titles import action_title
from isoxya.command_engine.language import ACTION_NAMES
from isoxya.extensions.manifest import (
    ExtensionError, action_key, build_extension, parse_extension,
)
from isoxya.extensions.store import ExtensionStore
from isoxya.projects.core import load_app_state, save_app_state
from isoxya.projects.core.local_subflows import local_record
from tests.projects.test_subflows import FakeWindow


def setv(text):
    return {"name": "Set_Variable", "assignment": text}


def calc(text):
    return {"name": "Math_Operation", "assignment": text}


def greet_record(name="Greet"):
    return local_record(
        name,
        [setv("message = hello"), calc("total = @times * 2"),
         {"name": "Return", "variables": "message\ntotal"}],
        {"who": "world", "times": 1, "loud": False, "tags": ["a"]},
        ["who", "times", "loud", "tags"],
        input_descriptions={"who": "Whom to greet"})


def section(**changes):
    value = {
        "id": "acme", "name": "ACME Tools", "version": "1.2.0",
        "author": "Ann", "description": "Helpers.",
        "actions": [{
            "id": "Greet", "title": "Greet Someone",
            "summary": "Says hello", "subflow": "Greet",
            "params": {"who": {"label": "Whom"}}}]}
    value.update(changes)
    return value


def plain():
    """The section for a subflow with none of the inputs Greet has."""
    return section(actions=[{"id": "Greet", "subflow": "Greet"}])


def write(path, records=None, extension=None):
    records = [greet_record()] if records is None else records
    ok = save_app_state(
        path, [], {}, {}, local_subflows=records,
        extension=section() if extension is None else extension)
    assert ok
    return path


class Temp(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = self.directory.name
        self.stores = []

    def store(self):
        store = ExtensionStore(
            os.path.join(self.root, "installed"),
            os.path.join(self.root, "state.json"))
        self.stores.append(store)
        self.addCleanup(self.drop, store)
        return store

    def restart(self):
        """A new store on the same files, as after the app starts again."""
        for store in self.stores:
            self.drop(store)
            store.extensions.clear()
        return self.store()

    @staticmethod
    def drop(store):
        for extension_id in list(store.extensions):
            registry.unregister_extension(extension_id)

    def file(self, name="acme.isy", **kwargs):
        return write(os.path.join(self.root, name), **kwargs)


class ParseTest(Temp):
    def test_a_file_becomes_an_extension_with_actions(self):
        extension = parse_extension(self.file())
        self.assertEqual((extension.id, extension.name, extension.version,
                          extension.author), ("acme", "ACME Tools", "1.2.0",
                                              "Ann"))
        action = extension.actions[0]
        self.assertEqual(action.key, "acme__Greet")
        self.assertEqual(action.title, "Greet Someone")
        self.assertFalse(action.danger)

    def test_the_subflows_inputs_become_the_actions_settings(self):
        spec = parse_extension(self.file()).actions[0].spec
        params = {p.key: p for p in spec.params}
        self.assertEqual(list(params), ["who", "times", "loud", "tags",
                                        "save_to"])
        self.assertEqual(params["who"].label, "Whom")
        self.assertEqual(params["who"].help, "Whom to greet")
        self.assertEqual(params["who"].type, ParamType.TEXT)
        self.assertEqual((params["times"].type, params["times"].default),
                         (ParamType.INTEGER, 1))
        self.assertEqual(params["loud"].type, ParamType.BOOLEAN)
        self.assertEqual(params["tags"].default, '["a"]')
        self.assertEqual(params["save_to"].default, "greet_result")
        self.assertEqual(spec.group, "Extensions")
        self.assertTrue(spec.catalog_summary.startswith("ACME Tools: "))

    def test_overrides_make_a_choice_or_a_multiline_box(self):
        extension = dict(section())
        extension["actions"] = [{
            "id": "Greet", "subflow": "Greet", "params": {
                "who": {"options": ["Ann", "Bob"], "label": "Person"},
                "tags": {"multiline": True}}}]
        spec = parse_extension(self.file(extension=extension)).actions[0].spec
        params = {p.key: p for p in spec.params}
        self.assertEqual(params["who"].type, ParamType.SELECT)
        self.assertEqual(params["who"].default, "Ann")
        self.assertEqual(params["tags"].type, ParamType.MULTILINE)

    def test_an_action_that_runs_code_is_marked(self):
        record = local_record(
            "Greet", [{"name": "Run_Python_Code", "code": "x = 1"}], {})
        action = parse_extension(
            self.file(records=[record], extension=plain())).actions[0]
        self.assertTrue(action.danger)
        self.assertTrue(action.spec.danger)

    def test_bad_files_are_refused_with_a_reason(self):
        cases = {
            "not an extension": {"extension": None},
            "bad id": section(id="Not Valid"),
            "no name": section(name=""),
            "no actions": section(actions=[]),
            "missing subflow": section(actions=[{"id": "A", "subflow": "No"}]),
            "bad action id": section(actions=[{"id": "1x", "subflow": "Greet"}]),
            "twice": section(actions=[{"id": "A", "subflow": "Greet"},
                                      {"id": "a", "subflow": "Greet"}]),
            "unknown input": section(actions=[{
                "id": "A", "subflow": "Greet",
                "params": {"nope": {"label": "x"}}}]),
        }
        for label, extension in cases.items():
            path = os.path.join(self.root, "x.isy")
            if os.path.exists(path):
                os.remove(path)
            if extension == {"extension": None}:
                save_app_state(path, [], {}, {}, local_subflows=[greet_record()])
            else:
                write(path, extension=extension)
            with self.assertRaises(ExtensionError, msg=label):
                parse_extension(path)

    def test_a_body_that_calls_a_subflow_or_a_missing_action_is_refused(self):
        for body in ({"name": "Call_Subflow", "subflow": "Other"},
                     {"name": "No_Such_Action"}):
            record = local_record("Greet", [body], {})
            with self.assertRaises(ExtensionError):
                parse_extension(self.file(records=[record]))

    def test_an_input_named_like_a_setting_is_refused(self):
        for name in ("save_to", "retry_attempts", "id", "children"):
            record = local_record("Greet", [setv("a = 1")], {name: "x"})
            with self.assertRaises(ExtensionError, msg=name):
                parse_extension(self.file(records=[record]))

    def test_a_plain_project_is_not_an_extension(self):
        path = os.path.join(self.root, "p.isy")
        save_app_state(path, [setv("a = 1")], {}, {})
        with self.assertRaises(ExtensionError):
            parse_extension(path)
        with self.assertRaises(ExtensionError):
            parse_extension(os.path.join(self.root, "missing.isy"))

    def test_garbage_is_refused_not_crashed_on(self):
        path = os.path.join(self.root, "junk.isy")
        with open(path, "wb") as handle:
            handle.write(b"not a zip")
        with self.assertRaises(ExtensionError):
            parse_extension(path)


class RegistryTest(Temp):
    def test_installed_actions_join_the_catalog_and_leave_with_it(self):
        before = (len(ACTION_SPECS), list(ACTION_NAMES),
                  list(ACTION_CATALOG))
        store = self.store()
        store.install(self.file())
        self.assertIsNotNone(get_spec("acme__Greet"))
        self.assertIn("acme__Greet", ACTION_NAMES)
        self.assertEqual(list(ACTION_CATALOG)[-1], "Extensions")
        self.assertEqual(ACTION_CATALOG["Extensions"][0][0], "acme__Greet")
        self.assertEqual(registry.extension_of("acme__Greet"), "acme")
        self.assertEqual(action_title("acme__Greet"), "Greet Someone")
        store.remove("acme")
        self.assertIsNone(get_spec("acme__Greet"))
        self.assertNotIn("Extensions", ACTION_CATALOG)
        self.assertEqual((len(ACTION_SPECS), list(ACTION_NAMES),
                          list(ACTION_CATALOG)), before)
        self.assertEqual(action_title("acme__Greet"), "acme Greet")

    def test_a_built_in_action_is_never_replaced(self):
        spec = parse_extension(self.file()).actions[0].spec
        with self.assertRaises(ValueError):
            registry.register_extension_action(
                type(spec)("Open_URL", "Extensions", "x"), None, "acme")

    def test_the_settings_form_and_defaults_come_from_the_spec(self):
        self.store().install(self.file())
        action = new_action("acme__Greet")
        self.assertEqual((action["who"], action["times"], action["loud"],
                          action["save_to"]),
                         ("world", 1, False, "greet_result"))
        self.assertEqual(normalize_action(action)["name"], "acme__Greet")
        self.assertEqual(validate_action(action), [])
        action["times"] = "many"
        self.assertTrue(validate_action(action))

    def test_the_schema_snapshot_is_unchanged_once_it_is_gone(self):
        from tests.schema_snapshot import build_schema_snapshot
        before = build_schema_snapshot()
        store = self.store()
        store.install(self.file())
        self.assertNotEqual(build_schema_snapshot(), before)
        store.remove("acme")
        self.assertEqual(build_schema_snapshot(), before)


class RunTest(Temp):
    def run_action(self, **settings):
        action = new_action("acme__Greet")
        action.update(settings)
        variables = {"seen": "yes"}
        execute_actions(FakeWindow(), [action], variables, None)
        return variables

    def test_the_action_runs_its_subflow_with_its_settings(self):
        self.store().install(self.file())
        variables = self.run_action(who="Ann", times=3)
        self.assertEqual(variables["greet_result"],
                         {"message": "hello", "total": 6})
        # What the subflow works with stays inside it.
        for name in ("who", "times", "message", "total"):
            self.assertNotIn(name, variables)

    def test_a_variable_can_be_given_to_a_setting(self):
        self.store().install(self.file())
        action = new_action("acme__Greet")
        action.update(times="@n", save_to="out")
        variables = {"n": 5}
        execute_actions(FakeWindow(), [action], variables, None)
        self.assertEqual(variables["out"]["total"], 10)

    def test_an_empty_number_keeps_the_subflows_default(self):
        self.store().install(self.file())
        variables = self.run_action(times="")
        self.assertEqual(variables["greet_result"]["total"], 2)

    def test_a_switch_is_passed_as_a_truth_value(self):
        record = local_record(
            "Greet", [setv("v = x"), {"name": "Return", "variables": "loud"}],
            {"loud": False}, ["loud"])
        self.store().install(
            self.file(records=[record], extension=plain()))
        self.assertEqual(self.run_action(loud=True)["greet_result"],
                         {"loud": True})

    def test_a_failure_inside_is_reported_not_swallowed(self):
        record = local_record(
            "Greet", [calc("x = 1 / 0")], {}, [])
        self.store().install(
            self.file(records=[record], extension=plain()))
        with self.assertRaises(Exception):
            self.run_action()


class StoreTest(Temp):
    def test_install_copies_the_file_and_load_all_finds_it_again(self):
        store = self.store()
        extension, previous = store.install(self.file())
        self.assertIsNone(previous)
        self.assertTrue(os.path.isfile(extension.path))
        self.assertEqual(os.path.basename(extension.path), "acme.isy")
        fresh = self.restart()
        fresh.load_all()
        self.assertEqual([e.id for e in fresh.listed()], ["acme"])
        self.assertIsNotNone(get_spec("acme__Greet"))

    def test_installing_again_replaces_it(self):
        store = self.store()
        store.install(self.file())
        newer = dict(section(version="2.0.0"))
        extension, previous = store.install(self.file(extension=newer))
        self.assertEqual((previous.version, extension.version),
                         ("1.2.0", "2.0.0"))
        self.assertEqual(len(store.listed()), 1)
        self.assertEqual(ACTION_CATALOG["Extensions"][0][0], "acme__Greet")
        self.assertEqual(len(ACTION_CATALOG["Extensions"]), 1)

    def test_a_refused_file_changes_nothing(self):
        store = self.store()
        store.install(self.file())
        bad = os.path.join(self.root, "bad.isy")
        write(bad, extension=section(actions=[]))
        with self.assertRaises(ExtensionError):
            store.install(bad)
        self.assertIsNotNone(get_spec("acme__Greet"))
        self.assertEqual(len(store.listed()), 1)

    def test_turning_it_off_hides_the_actions_and_survives_a_restart(self):
        store = self.store()
        store.install(self.file())
        store.set_enabled("acme", False)
        self.assertIsNone(get_spec("acme__Greet"))
        self.assertNotIn("acme__Greet",
                         [key for key, _label in ACTION_CATALOG.get(
                             "Extensions", [])])
        self.assertFalse(store.extensions["acme"].enabled)
        fresh = self.restart()
        fresh.load_all()
        self.assertFalse(fresh.extensions["acme"].enabled)
        self.assertIsNone(get_spec("acme__Greet"))
        fresh.set_enabled("acme", True)
        self.assertIsNotNone(get_spec("acme__Greet"))
        self.assertIn("acme__Greet",
                      [key for key, _label in ACTION_CATALOG.get(
                          "Extensions", [])])
        with self.assertRaises(ExtensionError):
            fresh.set_enabled("nope", True)

    def test_a_failed_registration_keeps_the_extension_disabled(self):
        store = self.store()
        store.install(self.file())
        store.set_enabled("acme", False)
        with mock.patch.object(
                store, "_register",
                side_effect=ExtensionError("the action name is already used")):
            with self.assertRaises(ExtensionError):
                store.set_enabled("acme", True)
        self.assertFalse(store.extensions["acme"].enabled)
        self.assertIsNone(get_spec("acme__Greet"))
        self.assertEqual(store._disabled(), {"acme"})
        store.set_enabled("acme", True)
        self.assertTrue(store.extensions["acme"].enabled)
        self.assertIsNotNone(get_spec("acme__Greet"))

    def test_installing_turns_a_disabled_one_back_on(self):
        store = self.store()
        store.install(self.file())
        store.set_enabled("acme", False)
        store.install(self.file())
        self.assertIsNotNone(get_spec("acme__Greet"))

    def test_removing_deletes_the_file_and_the_actions(self):
        store = self.store()
        extension, _ = store.install(self.file())
        store.remove("acme")
        self.assertFalse(os.path.exists(extension.path))
        self.assertIsNone(get_spec("acme__Greet"))
        self.assertEqual(store.listed(), [])
        store.remove("acme")

    def test_one_broken_file_does_not_stop_the_others(self):
        store = self.store()
        store.install(self.file())
        junk = os.path.join(store.directory, "junk.isy")
        with open(junk, "wb") as handle:
            handle.write(b"nope")
        other = os.path.join(store.directory, "wrong_name.isy")
        write(other)
        fresh = self.restart()
        fresh.load_all()
        self.assertEqual([e.id for e in fresh.listed()], ["acme"])
        self.assertEqual(sorted(name for name, _msg in fresh.problems),
                         ["junk.isy", "wrong_name.isy"])
        self.assertIsNotNone(get_spec("acme__Greet"))

    def test_a_missing_folder_is_an_empty_store(self):
        store = self.store()
        self.assertEqual(store.load_all(), {})
        with self.assertRaises(ExtensionError):
            store.install(os.path.join(self.root, "nothing.isy"))


class AuthoringTest(Temp):
    def test_names_become_ids(self):
        from isoxya.extensions.authoring import action_id, slug
        self.assertEqual(slug("ACME Tools!"), "acme_tools")
        self.assertEqual(slug("1st"), "extension_1st")
        self.assertEqual(slug("!!!"), "extension")
        self.assertEqual(action_id("Fill login"), "Fill_Login")
        self.assertEqual(action_id("Fill login", ["fill_login"]),
                         "Fill_Login_2")
        self.assertEqual(action_id("9 lives"), "A_9_Lives")
        self.assertEqual(action_id("???"), "Action")

    def test_a_published_file_installs_and_runs(self):
        from isoxya.extensions.authoring import write_extension
        path = os.path.join(self.root, "made.isy")
        records = [greet_record("Greet someone"), greet_record("Wave")]
        extension = write_extension(
            path, "My Tools", "0.1", "Me", "Handy.", records)
        self.assertEqual(extension.id, "my_tools")
        self.assertEqual([a.key for a in extension.actions],
                         ["my_tools__Greet_Someone", "my_tools__Wave"])
        store = self.store()
        store.install(path)
        action = new_action("my_tools__Wave")
        variables = {}
        execute_actions(FakeWindow(), [action], variables, None)
        self.assertEqual(variables["wave_result"]["total"], 2)

    def test_the_chosen_subflows_are_copied_not_moved(self):
        from isoxya.extensions.authoring import write_extension
        records = [greet_record()]
        write_extension(os.path.join(self.root, "m.isy"), "Tools", "",
                        "", "", records)
        records[0]["actions"].append(setv("x = 1"))
        reread = parse_extension(os.path.join(self.root, "m.isy"))
        self.assertEqual(len(reread.actions[0].record["actions"]), 3)

    def test_nothing_is_written_for_a_bad_request(self):
        from isoxya.extensions.authoring import write_extension
        path = os.path.join(self.root, "none.isy")
        with self.assertRaises(ExtensionError):
            write_extension(path, "Tools", "", "", "", [])
        record = local_record("Greet", [{"name": "No_Such"}], {})
        with self.assertRaises(ExtensionError):
            write_extension(path, "Tools", "", "", "", [record])
        self.assertFalse(os.path.exists(path))


class ProjectRoundTripTest(Temp):
    def test_editing_an_extension_as_a_project_keeps_its_section(self):
        path = self.file()
        loaded = load_app_state(
            path, {}, {}, include_local_subflows=True,
            include_extension=True)
        records, extension = loaded[-2], loaded[-1]
        self.assertEqual(extension["id"], "acme")
        self.assertEqual([r["name"] for r in records], ["Greet"])
        again = os.path.join(self.root, "again.isy")
        save_app_state(again, [], {}, {}, local_subflows=records,
                       extension=extension)
        self.assertEqual(parse_extension(again).id, "acme")

    def test_a_project_without_the_section_loads_none(self):
        path = os.path.join(self.root, "p.isy")
        save_app_state(path, [], {}, {})
        self.assertIsNone(load_app_state(
            path, {}, {}, include_extension=True)[-1])

    def test_the_key_names_cannot_clash_with_built_ins(self):
        self.assertEqual(action_key("acme", "Greet"), "acme__Greet")
        self.assertNotIn("acme__Greet", ACTION_SCHEMA)
        self.assertEqual(json.loads(json.dumps(section()))["id"], "acme")
        self.assertIsInstance(copy.deepcopy(section()), dict)
        self.assertIsNotNone(build_extension)


if __name__ == "__main__":
    unittest.main()
