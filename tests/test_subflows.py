# -*- coding: utf-8 -*-
"""Subflows are normal project files used by every project."""

import copy
import json
import os
import queue
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from webstudio.actions.registry import new_action, validate_action
from webstudio.actions.runtime.execution.errors import ActionError
from webstudio.actions.runtime.interpreter import execute_actions
from webstudio.actions.tree import ensure_action_ids
from webstudio.app.events import VariablesUpdated
from webstudio.browser.selection import SelectionError
from webstudio.ai.agent.tools.project import (
    _get_subflow, _get_subflow_documentation, _list_subflows,
    _project_overview,
)
from webstudio.ai.agent.tools.registry import execute_tool, prepare_tool
from webstudio.project import load_app_state, save_app_state
from webstudio.project.archive import read_archive
from webstudio.project.bundle import (
    bundle_extras, bundle_members, bundle_profile, export_bundle,
    install_bundle_extras,
)
from webstudio.project.schema import SCHEMA_VERSION, validate_project_data
from webstudio.project.subflow_usage import used_subflows
from webstudio.project.subflows import (
    apply_input_defaults, create_subflow, ensure_subflow_loaded, find_subflow,
    import_subflow_file, input_names, input_rows, load_library,
    missing_subflow_references, normalize_param, normalize_project_inputs,
    params_document, parse_output_names, parse_params_document,
)
from webstudio.variables import folder_from_path
from webstudio.settings.defaults import (
    DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG,
)
import webstudio.project.subflows as subflow_model


class FakeWindow:
    def __init__(self, subflows=None):
        self.webdriver_config = {"wait_timeout": 1}
        self.ui_queue = queue.Queue()
        self.active_driver = None
        self.active_process = None
        self.stop_requested = False
        self.subflows = list(subflows or [])
        self.actions = []
        self.variables = {}
        self.project_inputs = []
        self.project_outputs = []
        self.state_file_path = ""
        self.project_locked = False
        self.is_running = False

    def check_pause_and_stop(self):
        return self.stop_requested


class _FakeSwitchTo:
    def __init__(self, driver):
        self.driver = driver

    def window(self, handle):
        if handle not in self.driver.handles:
            raise RuntimeError("No such window")
        self.driver.current = handle


class _FakeSwitchToWithNewWindow(_FakeSwitchTo):
    def __init__(self, driver, window):
        super().__init__(driver)
        self.tab_window = window

    def new_window(self, type_hint="tab", profile_name=None):
        self.tab_window.create_browser_tab(
            "about:blank", select=True, profile_name=profile_name)
        return self.driver.current


class FakeDriver:
    """The small part of the browser API Call_Subflow needs in these tests."""

    def __init__(self):
        self.handles = ["original"]
        self.current = "original"
        self.closed = []
        self.visited = []
        self.fail_url = None
        self.fail_times = None
        self.switch_to = _FakeSwitchTo(self)

    @property
    def window_handles(self):
        return list(self.handles)

    @property
    def current_window_handle(self):
        return self.current

    def get(self, url):
        if self.fail_url and url == self.fail_url:
            if self.fail_times is None:
                raise RuntimeError("navigation failed")
            if self.fail_times > 0:
                self.fail_times -= 1
                raise RuntimeError("navigation failed")
        self.visited.append((self.current, url))

    def close(self):
        self.closed.append(self.current)
        self.handles.remove(self.current)
        self.current = self.handles[-1] if self.handles else None


class FakeTabWindow(FakeWindow):
    def __init__(self, driver, subflows=None):
        super().__init__(subflows)
        self.driver = driver
        self.created_profiles = []
        self._tab_seq = 0

    def create_browser_tab(self, url=None, select=True, profile_name=None,
                           record_open=False):
        self._tab_seq += 1
        handle = "tab-%d" % (self._tab_seq + 1)
        self.driver.handles.append(handle)
        self.created_profiles.append(profile_name)
        if select:
            self.driver.current = handle
        return object()


def _record(name="Add", variables=None, body=None, subflow_inputs=None,
            subflow_protected=False, subflow_description="",
            subflow_input_descriptions=None, subflow_tab_mode=None,
            subflow_tab_profile=None):
    body = body or []
    ensure_action_ids(body)
    return {
        "id": name, "name": name, "path": "",
        "variables": {"a": 1, "b": 2} if variables is None else variables,
        "actions": body,
        "webdriver_config": {}, "project_locked": False, "chat": [],
        "subflow_inputs": subflow_inputs,
        "subflow_protected": subflow_protected,
        "subflow_description": subflow_description,
        "subflow_input_descriptions": dict(subflow_input_descriptions or {}),
        "subflow_tab_mode": subflow_tab_mode,
        "subflow_tab_profile": subflow_tab_profile,
        "missing": False,
    }


def _call(name="Add", arguments="", save_to="result"):
    action = new_action("Call_Subflow")
    action.update(subflow=name, arguments=arguments, save_to=save_to)
    return action


def _add_body(return_names="sum"):
    body = []
    math = new_action("Math_Operation")
    math["assignment"] = "sum = @a + @b"
    body.append(math)
    secret = new_action("Set_Variable")
    secret["assignment"] = "secret = hidden"
    body.append(secret)
    returning = new_action("Return")
    returning["variables"] = return_names
    body.append(returning)
    return body


class SchemaTest(unittest.TestCase):
    def test_version_one_is_accepted(self):
        data = {"schema_version": SCHEMA_VERSION, "actions": []}
        self.assertIs(validate_project_data(data), data)
        self.assertEqual(data["schema_version"], SCHEMA_VERSION)

    def test_other_schema_versions_are_refused(self):
        for version in (None, 0, 2, 3, 4, SCHEMA_VERSION + 1):
            with self.subTest(version=version):
                with self.assertRaises(Exception):
                    validate_project_data({
                        "schema_version": version, "actions": [],
                        "variables": {"a": 1},
                    })

    def test_non_object_is_refused(self):
        with self.assertRaises(Exception):
            validate_project_data([])


class ProjectInputTest(unittest.TestCase):
    def test_parameter_document_round_trip(self):
        params = [normalize_param({
            "name": "items", "type": "list", "required": False,
            "default": [],
        })]
        self.assertEqual(parse_params_document(params_document(params)), params)
        self.assertEqual(parse_output_names("sum, label\nsum"),
                         ["sum", "label"])

    def test_project_inputs_fill_only_missing_values(self):
        inputs = normalize_project_inputs([
            {"name": "site", "type": "text", "default": "example.com"},
            {"name": "count", "type": "integer", "default": "3"},
        ])
        values = apply_input_defaults({"count": 9}, inputs)
        self.assertEqual(values, {"count": 9, "site": "example.com"})


class SubflowRuntimeTest(unittest.TestCase):
    def run_actions(self, window, actions, variables):
        return execute_actions(window, actions, variables, None)

    def test_a_subflow_can_return_a_file_value(self):
        body = []
        write = new_action("Write_Text_File")
        write["path"] = "from_subflow.txt"
        write["content"] = "hello"
        body.append(write)
        returning = new_action("Return")
        returning["variables"] = "file"
        body.append(returning)
        window = FakeWindow([_record(name="Write", variables={}, body=body)])
        variables = {}
        info = new_action("File_Info")
        info["variable"] = "@result[file]"
        info["save_to"] = "info"
        self.run_actions(window, [
            _call(name="Write", arguments="", save_to="result"), info,
        ], variables)
        self.assertEqual(variables["result"]["file"].text(), "hello")
        self.assertEqual(variables["info"]["size"], 5)

    def test_returned_dictionary_is_stored_in_the_output_variable(self):
        window = FakeWindow([_record(body=_add_body())])
        variables = {}
        self.run_actions(window, [_call(arguments="a=5")], variables)
        self.assertEqual(variables["result"], {"sum": 7})
        # Returned names are not merged into the caller's variables.
        for name in ("a", "b", "sum", "secret"):
            self.assertNotIn(name, variables)

    def test_returned_names_do_not_overwrite_caller_variables(self):
        window = FakeWindow([_record(body=_add_body())])
        variables = {"sum": "keep", "secret": "safe"}
        self.run_actions(window, [_call(arguments="a=5")], variables)
        self.assertEqual(variables["sum"], "keep")
        self.assertEqual(variables["secret"], "safe")
        self.assertEqual(variables["result"], {"sum": 7})

    def test_a_return_without_an_output_variable_is_discarded(self):
        window = FakeWindow([_record(body=_add_body())])
        variables = {"sum": "keep"}
        self.run_actions(
            window, [_call(arguments="a=5", save_to="")], variables)
        self.assertEqual(variables, {"sum": "keep"})

    def test_subflow_locals_never_leak_into_the_runtime_snapshot(self):
        window = FakeWindow([_record(body=_add_body())])
        variables = {"keep": 1}
        self.run_actions(window, [_call(arguments="a=5")], variables)

        snapshots = []
        while True:
            try:
                event = window.ui_queue.get_nowait()
            except queue.Empty:
                break
            if isinstance(event, VariablesUpdated):
                snapshots.append(event.snapshot)

        self.assertTrue(snapshots)
        for snapshot in snapshots:
            for name in ("a", "b", "sum", "secret"):
                self.assertNotIn(name, snapshot)
        self.assertEqual(
            snapshots[-1],
            {"keep": 1, "result": {"sum": 7}},
        )

    def test_a_literal_overrides_the_project_default(self):
        body = []
        set_value = new_action("Set_Variable")
        set_value["assignment"] = "echo = @a"
        body.append(set_value)
        returning = new_action("Return")
        returning["variables"] = "echo"
        body.append(returning)
        window = FakeWindow([_record(variables={"a": ""}, body=body)])
        variables = {}
        self.run_actions(window, [_call(arguments="a=hello")], variables)
        self.assertEqual(variables["result"], {"echo": "hello"})
        self.assertNotIn("echo", variables)

    def test_empty_return_lists_every_local_variable(self):
        window = FakeWindow([_record(
            variables={"a": 1},
            body=[new_action("Return")])])
        variables = {}
        self.run_actions(window, [_call(arguments="")], variables)
        self.assertEqual(variables["result"], {"a": 1})
        self.assertNotIn("a", variables)

    def test_return_that_names_an_unset_variable_is_an_error(self):
        body = [new_action("Return")]
        body[0]["variables"] = "wanted"
        window = FakeWindow([_record(variables={}, body=body)])
        with self.assertRaisesRegex(ActionError, "did not set"):
            self.run_actions(window, [_call(arguments="")], {})

    def test_unknown_input_is_refused_before_the_body_runs(self):
        window = FakeWindow([_record(body=_add_body())])
        with self.assertRaisesRegex(ActionError, "no variable"):
            self.run_actions(window, [_call(arguments="nope=2")], {})

    def test_unselected_variables_stay_internal_to_the_subflow(self):
        returning = new_action("Return")
        returning["variables"] = "internal"
        record = _record(
            variables={"visible": "caller", "internal": "kept"},
            body=[returning], subflow_inputs=["visible"])
        window = FakeWindow([record])
        variables = {}
        self.run_actions(
            window, [_call(arguments="visible=changed")], variables)
        self.assertEqual(variables["result"], {"internal": "kept"})
        with self.assertRaisesRegex(ActionError, "no variable"):
            self.run_actions(
                window, [_call(arguments="internal=changed")], variables)

    def test_a_wrong_literal_type_is_reported_before_the_run(self):
        record = _record(variables={"count": 1}, body=[])
        problems = validate_action(
            _call(arguments="count=many"), subflows=[record])
        self.assertTrue(any("whole number" in problem for problem in problems))

    def test_missing_subflow_names_the_block(self):
        window = FakeWindow([])
        with self.assertRaisesRegex(ActionError, "missing"):
            self.run_actions(window, [_call(name="Gone")], {})

    def test_recursion_is_detected(self):
        body = [_call(name="Loop", arguments="", save_to="")]
        window = FakeWindow([_record(name="Loop", variables={}, body=body)])
        with self.assertRaisesRegex(ActionError, "recursion"):
            self.run_actions(window, [_call(name="Loop", arguments="")], {})

    def test_same_tab_subflow_uses_the_callers_tab(self):
        driver = FakeDriver()
        body = [new_action("Open_URL")]
        body[0]["url"] = "https://example.com"
        window = FakeTabWindow(driver, [_record(
            variables={}, body=body, subflow_tab_mode="same")])
        execute_actions(window, [_call(arguments="")], {}, driver)
        self.assertEqual(window.created_profiles, [])
        self.assertEqual(driver.visited,
                         [("original", "https://example.com")])
        self.assertEqual(driver.closed, [])
        self.assertEqual(driver.current, "original")

    def test_separate_tab_subflow_closes_and_returns_to_callers_tab(self):
        driver = FakeDriver()
        body = [new_action("Open_URL")]
        body[0]["url"] = "https://example.com"
        window = FakeTabWindow(driver, [_record(
            variables={}, body=body, subflow_tab_mode="separate",
            subflow_tab_profile="Work")])
        with mock.patch(
                "webstudio.browser.selection.resolve_profile",
                return_value="Work"):
            execute_actions(window, [_call(arguments="")], {}, driver)
        self.assertEqual(window.created_profiles, ["Work"])
        self.assertEqual(driver.visited,
                         [("tab-2", "https://example.com")])
        self.assertEqual(driver.closed, ["tab-2"])
        self.assertEqual(driver.current, "original")

    def test_separate_tab_uses_the_driver_main_loop_bridge(self):
        driver = FakeDriver()
        body = [new_action("Open_URL")]
        body[0]["url"] = "https://example.com"
        window = FakeTabWindow(driver, [_record(
            variables={}, body=body, subflow_tab_mode="separate",
            subflow_tab_profile="Work")])
        driver.switch_to = _FakeSwitchToWithNewWindow(driver, window)
        with mock.patch(
                "webstudio.browser.selection.resolve_profile",
                return_value="Work"):
            execute_actions(window, [_call(arguments="")], {}, driver)
        self.assertEqual(window.created_profiles, ["Work"])
        self.assertEqual(driver.visited,
                         [("tab-2", "https://example.com")])
        self.assertEqual(driver.current, "original")

    def test_missing_separate_tab_profile_falls_back_to_default(self):
        driver = FakeDriver()
        body = [new_action("Open_URL")]
        body[0]["url"] = "https://example.com"
        window = FakeTabWindow(driver, [_record(
            variables={}, body=body, subflow_tab_mode="separate",
            subflow_tab_profile="Gone")])
        with mock.patch(
                "webstudio.browser.selection.resolve_profile",
                side_effect=SelectionError("gone")):
            execute_actions(window, [_call(arguments="")], {}, driver)
        self.assertEqual(window.created_profiles, ["Default"])
        self.assertEqual(driver.current, "original")

    def test_retrying_a_separate_tab_subflow_reopens_and_closes_a_tab(self):
        driver = FakeDriver()
        driver.fail_url = "https://retry.example"
        driver.fail_times = 1
        body = [new_action("Open_URL")]
        body[0]["url"] = "https://retry.example"
        window = FakeTabWindow(driver, [_record(
            variables={}, body=body, subflow_tab_mode="separate")])
        variables = {}
        with self.assertRaises(ActionError) as caught:
            execute_actions(window, [_call(arguments="")], variables, driver)
        continuation = getattr(
            caught.exception, "retry_continuation", None)
        self.assertIsNotNone(continuation)
        continuation(driver, variables)
        self.assertEqual(window.created_profiles, ["Default", "Default"])
        self.assertEqual(driver.closed, ["tab-2", "tab-3"])
        self.assertEqual(driver.visited,
                         [("tab-3", "https://retry.example")])
        self.assertEqual(driver.current, "original")

    def test_failed_separate_tab_subflow_still_closes_its_tab(self):
        driver = FakeDriver()
        driver.fail_url = "https://bad.example"
        body = [new_action("Open_URL")]
        body[0]["url"] = "https://bad.example"
        window = FakeTabWindow(driver, [_record(
            variables={}, body=body, subflow_tab_mode="separate")])
        with self.assertRaises(ActionError):
            execute_actions(window, [_call(arguments="")], {}, driver)
        self.assertEqual(driver.closed, ["tab-2"])
        self.assertEqual(driver.current, "original")

    def test_writing_a_parent_container_is_refused(self):
        body = []
        change = new_action("Set_Variable")
        change["assignment"] = "items[0] = changed"
        body.append(change)
        window = FakeWindow([_record(
            name="Change", variables={}, body=body)])
        variables = {"items": ["first"]}
        with self.assertRaisesRegex(Exception, "subflow|parent|local"):
            self.run_actions(window, [_call(name="Change", arguments="")],
                             variables)
        self.assertEqual(variables["items"], ["first"])


class SubflowLibraryTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.previous = subflow_model.SUBFLOW_LIBRARY_DIR
        subflow_model.SUBFLOW_LIBRARY_DIR = self.directory.name
        self.addCleanup(
            setattr, subflow_model, "SUBFLOW_LIBRARY_DIR", self.previous)

    def test_create_and_load_a_subflow_project(self):
        body = _add_body()
        path = create_subflow(
            "Add", actions=body, variables={"a": 1, "b": 2},
            webdriver_config=DEFAULT_WEBDRIVER_CONFIG)
        self.assertTrue(os.path.isfile(path))
        loaded = load_library()
        self.assertEqual([item["name"] for item in loaded], ["Add"])
        self.assertEqual(input_names(loaded[0]), ["a", "b"])
        self.assertEqual(loaded[0]["actions"][0]["name"], "Math_Operation")

    def test_library_loads_metadata_then_full_state_on_demand(self):
        create_subflow(
            "Lazy", actions=_add_body(), variables={"a": 1, "b": 2},
            chat=[{"role": "assistant", "content": "saved conversation"}])
        loaded = load_library()[0]
        self.assertFalse(loaded["loaded"])
        self.assertEqual(loaded["chat"], [])
        self.assertEqual(loaded["actions"][0]["name"], "Math_Operation")

        ensure_subflow_loaded(loaded)
        self.assertTrue(loaded["loaded"])
        self.assertEqual(
            loaded["chat"][0]["content"], "saved conversation")

    def test_subflow_without_selection_exposes_every_variable(self):
        path = create_subflow("Unsorted", variables={"a": 1, "b": 2})
        loaded = load_library()[0]
        self.assertIsNone(loaded["subflow_inputs"])
        self.assertFalse(loaded["subflow_protected"])
        self.assertEqual(input_names(loaded), ["a", "b"])
        self.assertEqual([row["name"] for row in input_rows(loaded)],
                         ["a", "b"])
        self.assertTrue(os.path.isfile(path))

    def test_protected_subflow_flag_round_trips(self):
        path = create_subflow(
            "Guard", variables={"a": 1}, subflow_protected=True)
        loaded = load_library()[0]
        self.assertTrue(loaded["subflow_protected"])

        self.assertTrue(save_app_state(
            path, [], {"a": 1}, DEFAULT_WEBDRIVER_CONFIG,
            subflow_protected=False))
        loaded = load_library()[0]
        self.assertFalse(loaded["subflow_protected"])

    def test_description_and_input_descriptions_round_trip(self):
        path = create_subflow(
            "Documented", variables={"a": 1, "b": 2},
            subflow_description="Adds two numbers.",
            subflow_input_descriptions={"a": "First number.",
                                        "gone": "Dropped."})
        loaded = load_library()[0]
        self.assertEqual(loaded["subflow_description"],
                         "Adds two numbers.")
        self.assertEqual(loaded["subflow_input_descriptions"],
                         {"a": "First number."})
        rows = input_rows(loaded)
        self.assertEqual(rows[0]["description"], "First number.")
        self.assertEqual(rows[1]["description"], "")

        self.assertTrue(save_app_state(
            path, [], {"a": 1, "b": 2}, DEFAULT_WEBDRIVER_CONFIG,
            subflow_description="Changed.",
            subflow_input_descriptions={"b": "Second number."}))
        loaded = load_library()[0]
        self.assertEqual(loaded["subflow_description"], "Changed.")
        self.assertEqual(loaded["subflow_input_descriptions"],
                         {"b": "Second number."})

    def test_call_tab_mode_and_profile_round_trip(self):
        path = create_subflow(
            "Tabbed", variables={"a": 1},
            subflow_tab_mode="separate",
            subflow_tab_profile="Work")
        loaded = load_library()[0]
        self.assertEqual(loaded["subflow_tab_mode"], "separate")
        self.assertEqual(loaded["subflow_tab_profile"], "Work")

        self.assertTrue(save_app_state(
            path, [], {"a": 1}, DEFAULT_WEBDRIVER_CONFIG,
            subflow_tab_mode="same", subflow_tab_profile="Default"))
        loaded = load_library()[0]
        self.assertEqual(loaded["subflow_tab_mode"], "same")
        self.assertEqual(loaded["subflow_tab_profile"], "Default")

    def test_input_selection_round_trips_and_ignores_removed_variables(self):
        path = create_subflow(
            "Picked", variables={"a": 1, "b": 2, "internal": 3},
            subflow_inputs=["b"])
        loaded = load_library()[0]
        self.assertEqual(input_names(loaded), ["b"])
        self.assertEqual([row["name"] for row in input_rows(loaded)], ["b"])

        self.assertTrue(save_app_state(
            path, [], {"a": 1, "b": 2, "internal": 3},
            DEFAULT_WEBDRIVER_CONFIG,
            subflow_inputs=["internal", "removed"]))
        loaded = load_library()[0]
        self.assertEqual(input_names(loaded), ["internal"])

    def test_import_copies_any_normal_project_file(self):
        source = os.path.join(self.directory.name, "normal.webstudio")
        self.assertTrue(save_app_state(
            source, [new_action("Open_URL")], {"site": "example.com"},
            DEFAULT_WEBDRIVER_CONFIG))
        subflow = import_subflow_file(source, name="Imported")
        self.assertEqual(subflow["name"], "Imported")
        self.assertEqual(subflow["variables"]["site"], "example.com")

    def test_find_by_id_or_name(self):
        source = os.path.join(self.directory.name, "normal.webstudio")
        save_app_state(source, [], {}, DEFAULT_WEBDRIVER_CONFIG)
        subflow = import_subflow_file(source, name="Useful")
        self.assertIs(find_subflow([subflow], "Useful"), subflow)
        self.assertIs(find_subflow([subflow], "useful"), subflow)

    def test_missing_references_name_each_called_subflow(self):
        actions = [
            _call(name="Gone"),
            {"name": "Action_Group", "children": [_call(name="Also Gone")]},
        ]
        self.assertEqual(
            missing_subflow_references(actions, []),
            ["Gone", "Also Gone"])
        self.assertEqual(
            missing_subflow_references(actions, [_record(name="Gone")]),
            ["Also Gone"])

    def test_used_subflows_includes_direct_and_nested_calls(self):
        deep = _record(name="Deep")
        nested = _record(name="Nested", body=[_call(name="Deep")])
        direct = _record(name="Direct", body=[_call(name="Nested")])
        unused = _record(name="Unused")
        actions = [
            _call(name="Direct"),
            _call(name="Direct"),
            _call(name="Missing"),
        ]
        used = used_subflows(actions, [unused, direct, nested, deep])
        self.assertEqual(
            [item["name"] for item in used], ["Direct", "Nested", "Deep"])


class AISubflowToolTest(unittest.TestCase):
    def setUp(self):
        self.window = FakeWindow([_record(body=_add_body())])
        self.window.actions = [new_action("Open_URL")]
        self.window.actions[0]["url"] = "https://example.com"

    def test_overview_summarizes_inputs_and_action_count(self):
        overview = _project_overview(self.window)
        self.assertEqual(overview["project"]["subflow_count"], 1)
        summary = overview["subflows"][0]
        self.assertEqual(summary["name"], "Add")
        self.assertEqual([item["name"] for item in summary["inputs"]],
                         ["a", "b"])
        self.assertEqual(summary["action_count"], 3)

    def test_get_subflow_reads_variables_and_tree(self):
        prepared = prepare_tool(self.window, "get_subflow", {"id": "Add"})
        self.assertEqual(prepared["kind"], "read")
        result = execute_tool(self.window, prepared)
        self.assertTrue(result["ok"])
        payload = json.loads(result["content"])
        self.assertEqual(payload["name"], "Add")
        self.assertEqual([item["path"] for item in payload["inputs"]],
                         ["a", "b"])
        self.assertEqual(len(payload["actions"]), 3)

    def test_overview_and_get_subflow_report_exposed_inputs_only(self):
        self.window.subflows = [_record(
            variables={"shown": 1, "internal": 2},
            body=_add_body(), subflow_inputs=["shown"])]
        overview = _project_overview(self.window)
        self.assertEqual(
            [item["name"] for item in overview["subflows"][0]["inputs"]],
            ["shown"])
        prepared = prepare_tool(self.window, "get_subflow", {"id": "Add"})
        payload = json.loads(execute_tool(self.window, prepared)["content"])
        self.assertEqual(
            [item["path"] for item in payload["inputs"]], ["shown"])

    def test_missing_reference_is_reported(self):
        prepared = prepare_tool(
            self.window, "get_subflow", {"id": "missing"})
        result = execute_tool(self.window, prepared)
        self.assertFalse(result["ok"])
        self.assertIn("no subflow", result["content"])

    def test_list_subflows_returns_descriptions_and_protection(self):
        self.window.subflows = [
            _record(
                name="Add", body=_add_body(),
                subflow_description="Adds two numbers.",
                subflow_input_descriptions={"a": "First number."},
            ),
            _record(name="Secret", subflow_protected=True),
        ]
        prepared = prepare_tool(self.window, "list_subflows", {})
        payload = json.loads(execute_tool(self.window, prepared)["content"])
        self.assertEqual([item["name"] for item in payload["subflows"]],
                         ["Add", "Secret"])
        self.assertEqual(payload["subflows"][0]["description"],
                         "Adds two numbers.")
        self.assertEqual(payload["subflows"][0]["inputs"][0]["description"],
                         "First number.")
        self.assertTrue(payload["subflows"][1]["protected"])

    def test_documentation_carries_inputs_outputs_and_switch_command(self):
        self.window.subflows = [_record(
            body=_add_body(), subflow_description="Adds two numbers.",
            subflow_input_descriptions={"a": "First number."},
            subflow_tab_mode="separate", subflow_tab_profile="Work")]
        prepared = prepare_tool(
            self.window, "get_subflow_documentation", {"id": "Add"})
        payload = json.loads(execute_tool(self.window, prepared)["content"])
        self.assertEqual(payload["description"], "Adds two numbers.")
        self.assertEqual([item["name"] for item in payload["inputs"]],
                         ["a", "b"])
        self.assertEqual(payload["inputs"][0]["description"],
                         "First number.")
        self.assertEqual(payload["outputs"], ["sum"])
        self.assertEqual(payload["call"], {
            "tab_mode": "separate", "tab_profile": "Work"})
        self.assertEqual(payload["switch_command"], "subflows\\switch_to\\Add")
        self.assertTrue(payload["editable"])
        self.assertIn("subflows\\switch_back", payload["notes"])

    def test_list_subflows_reports_the_call_tab_and_profile(self):
        self.window.subflows = [
            _record(name="Tabbed", subflow_tab_mode="separate",
                    subflow_tab_profile="Work"),
            _record(name="Inline", subflow_tab_mode="same",
                    subflow_tab_profile="Work"),
        ]
        prepared = prepare_tool(self.window, "list_subflows", {})
        payload = json.loads(execute_tool(self.window, prepared)["content"])
        self.assertEqual(payload["subflows"][0]["call"], {
            "tab_mode": "separate", "tab_profile": "Work"})
        self.assertEqual(payload["subflows"][1]["call"], {
            "tab_mode": "same", "tab_profile": None})

    def test_protected_subflow_documentation_is_not_editable(self):
        self.window.subflows = [_record(
            body=_add_body(), subflow_protected=True)]
        prepared = prepare_tool(
            self.window, "get_subflow_documentation", {"id": "Add"})
        payload = json.loads(execute_tool(self.window, prepared)["content"])
        self.assertFalse(payload["editable"])
        self.assertIsNone(payload["switch_command"])
        self.assertIn("protected", payload["notes"].lower())
        self.assertIn("user can still open", payload["notes"].lower())


class BundleTest(unittest.TestCase):
    def test_export_bundle_contains_project_and_selected_subflows(self):
        with tempfile.TemporaryDirectory() as directory:
            project = os.path.join(directory, "demo.webstudio")
            subflow = os.path.join(directory, "login.webstudio")
            save_app_state(project, [new_action("Open_URL")], {},
                           DEFAULT_WEBDRIVER_CONFIG)
            save_app_state(subflow, [], {"user": ""},
                           DEFAULT_WEBDRIVER_CONFIG)
            bundle = os.path.join(directory, "bundle.webstudio")
            export_bundle(project, bundle, [subflow])
            with zipfile.ZipFile(bundle) as archive:
                names = archive.namelist()
            self.assertIn("project.json", names)
            self.assertIn("subflows/login.webstudio", names)
            self.assertFalse(any(name.startswith("profile/") for name in names))
            subflows, profiles = bundle_members(bundle)
            self.assertEqual(subflows, ["subflows/login.webstudio"])
            self.assertEqual(profiles, [])
            self.assertEqual(
                bundle_extras(bundle), (subflows, None))
            # The exported file is still a normal project archive.
            data, manifest = read_archive(bundle)
            self.assertEqual(manifest["format"], "webstudio-project")
            self.assertEqual(data["actions"][0]["name"], "Open_URL")
            loaded = load_app_state(
                bundle, DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG)
            self.assertEqual(loaded[0][0]["name"], "Open_URL")

    def test_export_clones_a_normal_project_without_recompressing_assets(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "data"
            source.mkdir()
            (source / "item.txt").write_text("asset", encoding="utf-8")
            project = os.path.join(directory, "demo.webstudio")
            save_app_state(
                project, [], {"folder": folder_from_path(source)},
                DEFAULT_WEBDRIVER_CONFIG)
            bundle = os.path.join(directory, "bundle.webstudio")
            export_bundle(project, bundle)

            with zipfile.ZipFile(project) as original, \
                    zipfile.ZipFile(bundle) as exported:
                original_assets = {
                    name: (original.getinfo(name).file_size,
                           original.getinfo(name).CRC)
                    for name in original.namelist()
                    if name.startswith("files/")
                }
                exported_assets = {
                    name: (exported.getinfo(name).file_size,
                           exported.getinfo(name).CRC)
                    for name in exported.namelist()
                    if name.startswith("files/")
                }
                self.assertEqual(exported_assets, original_assets)
                self.assertEqual(exported.namelist().count("project.json"), 1)
                self.assertEqual(exported.namelist().count("manifest.json"), 2)
                for info in exported.infolist():
                    if info.filename.startswith("files/"):
                        self.assertEqual(info.compress_type,
                                         zipfile.ZIP_STORED)

            data, manifest = read_archive(bundle)
            self.assertEqual(manifest["format"], "webstudio-project")
            self.assertEqual(data["actions"], [])

    def test_export_strips_old_extras_and_streams_assets(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "data"
            source.mkdir()
            (source / "item.txt").write_text("asset", encoding="utf-8")
            project = os.path.join(directory, "demo.webstudio")
            subflow = os.path.join(directory, "login.webstudio")
            save_app_state(
                project, [], {"folder": folder_from_path(source)},
                DEFAULT_WEBDRIVER_CONFIG)
            save_app_state(
                subflow, [], {"user": ""}, DEFAULT_WEBDRIVER_CONFIG)
            first = os.path.join(directory, "first.webstudio")
            export_bundle(project, first, [subflow])

            second = os.path.join(directory, "second.webstudio")
            export_bundle(first, second)
            with zipfile.ZipFile(second) as archive:
                names = archive.namelist()
                self.assertFalse(any(name.startswith("subflows/")
                                     for name in names))
                self.assertEqual(names.count("project.json"), 1)
                assets = [info for info in archive.infolist()
                          if info.filename.startswith("files/")]
                self.assertEqual(len(assets), 1)
                self.assertEqual(assets[0].compress_type, zipfile.ZIP_STORED)
                self.assertIsNone(archive.testzip())

            data, _manifest = read_archive(second)
            restored = data["variables"]["folder"]
            self.assertEqual(restored["item.txt"].text(), "asset")

    def test_import_renames_a_collision_and_rewrites_the_calls(self):
        with tempfile.TemporaryDirectory() as directory:
            library = os.path.join(directory, "subflows")
            os.makedirs(library)
            save_app_state(
                os.path.join(library, "login.webstudio"), [], {"old": True},
                DEFAULT_WEBDRIVER_CONFIG)
            subflow = os.path.join(directory, "login.webstudio")
            save_app_state(
                subflow, [new_action("Open_URL")], {"new": True},
                DEFAULT_WEBDRIVER_CONFIG)
            action = new_action("Call_Subflow")
            action.update(subflow="login", arguments="", save_to="")
            project = os.path.join(directory, "project.webstudio")
            save_app_state(
                project, [action], {}, DEFAULT_WEBDRIVER_CONFIG)
            bundle = os.path.join(directory, "bundle.webstudio")
            export_bundle(project, bundle, [subflow])

            imported = os.path.join(directory, "imported.webstudio")
            shutil.copyfile(bundle, imported)
            install_bundle_extras(
                bundle, subflow_directory=library, project_path=imported)

            records = load_library(library)
            self.assertEqual(sorted(item["name"] for item in records),
                             ["login", "login 2"])
            actions = load_app_state(
                imported, DEFAULT_VARIABLES, DEFAULT_WEBDRIVER_CONFIG)[0]
            self.assertEqual(actions[0]["subflow"], "login 2")

    def test_bundle_profile_can_be_installed_without_its_subflows(self):
        from webstudio.browser import profiles

        with tempfile.TemporaryDirectory() as directory:
            old_data = profiles.DATA_ROOT
            old_library = profiles.LIBRARY_ROOT
            profiles.DATA_ROOT = os.path.join(directory, "data")
            profiles.LIBRARY_ROOT = os.path.join(directory, "library")
            os.makedirs(profiles.DATA_ROOT, exist_ok=True)
            os.makedirs(profiles.LIBRARY_ROOT, exist_ok=True)
            try:
                profiles.create_profile("Embedded", profiles.BUILTIN_TOKEN)
                config = copy.deepcopy(DEFAULT_WEBDRIVER_CONFIG)
                config.update({
                    "browser": "Builtin", "browser_type": "builtin",
                    "builtin_profile": "Embedded",
                })
                project = os.path.join(directory, "project.webstudio")
                subflow = os.path.join(directory, "login.webstudio")
                save_app_state(project, [], {}, config)
                save_app_state(
                    subflow, [], {}, DEFAULT_WEBDRIVER_CONFIG)
                bundle = os.path.join(directory, "bundle.webstudio")
                export_bundle(
                    project, bundle, [subflow],
                    ("Embedded", profiles.BUILTIN_TOKEN))

                self.assertEqual(bundle_profile(bundle), {
                    "member": "profile/Embedded.webstudio.wsp",
                    "name": "Embedded",
                    "token": profiles.BUILTIN_TOKEN,
                })
                profiles.delete_profile(
                    profiles.BUILTIN_TOKEN, "Embedded")

                library = os.path.join(directory, "subflows")
                os.makedirs(library)
                installed = install_bundle_extras(
                    bundle, subflow_directory=library,
                    install_subflows=False, install_profile=True)
                self.assertEqual(installed["subflows"], [])
                self.assertEqual(installed["profile"]["name"], "Embedded")
                self.assertEqual(load_library(library), [])
            finally:
                profiles.DATA_ROOT = old_data
                profiles.LIBRARY_ROOT = old_library

    def test_import_subflow_can_skip_embedded_subflows(self):
        with tempfile.TemporaryDirectory() as directory:
            project = os.path.join(directory, "demo.webstudio")
            nested = os.path.join(directory, "login.webstudio")
            save_app_state(project, [], {}, DEFAULT_WEBDRIVER_CONFIG)
            save_app_state(nested, [], {}, DEFAULT_WEBDRIVER_CONFIG)
            bundle = os.path.join(directory, "bundle.webstudio")
            export_bundle(project, bundle, [nested])
            library = os.path.join(directory, "subflows")
            os.makedirs(library)

            import_subflow_file(
                bundle, directory=library,
                install_embedded_subflows=False)
            self.assertEqual(
                [item["name"] for item in load_library(library)],
                ["bundle"])

            import_subflow_file(
                bundle, directory=library,
                install_embedded_subflows=True)
            self.assertCountEqual(
                [item["name"] for item in load_library(library)],
                ["bundle", "bundle 2", "login"])

    def test_install_bundle_extras_can_reuse_an_existing_subflow(self):
        with tempfile.TemporaryDirectory() as directory:
            project = os.path.join(directory, "demo.webstudio")
            nested = os.path.join(directory, "login.webstudio")
            save_app_state(project, [], {}, DEFAULT_WEBDRIVER_CONFIG)
            save_app_state(nested, [], {}, DEFAULT_WEBDRIVER_CONFIG)
            bundle = os.path.join(directory, "bundle.webstudio")
            export_bundle(project, bundle, [nested])
            library = os.path.join(directory, "subflows")
            os.makedirs(library)

            install_bundle_extras(
                bundle, subflow_directory=library, install_profile=False)
            reused = install_bundle_extras(
                bundle, subflow_directory=library, install_profile=False,
                reuse_existing_subflows=True)
            self.assertEqual(
                [item["name"] for item in load_library(library)], ["login"])
            self.assertEqual(reused["subflows"][0]["name"], "login")

    def test_import_subflow_repoints_its_separate_tab_profile(self):
        from webstudio.browser import profiles

        with tempfile.TemporaryDirectory() as directory:
            old_data = profiles.DATA_ROOT
            old_library = profiles.LIBRARY_ROOT
            profiles.DATA_ROOT = os.path.join(directory, "data")
            profiles.LIBRARY_ROOT = os.path.join(directory, "library")
            os.makedirs(profiles.DATA_ROOT, exist_ok=True)
            os.makedirs(profiles.LIBRARY_ROOT, exist_ok=True)
            try:
                profiles.create_profile("Embedded", profiles.BUILTIN_TOKEN)
                profiles.create_profile("Installed", profiles.BUILTIN_TOKEN)
                config = copy.deepcopy(DEFAULT_WEBDRIVER_CONFIG)
                config.update({
                    "browser": "Builtin", "browser_type": "builtin",
                    "builtin_profile": "Embedded",
                })
                subflow = os.path.join(directory, "login.webstudio")
                save_app_state(
                    subflow, [], {}, config,
                    subflow_tab_mode="separate",
                    subflow_tab_profile="Embedded")
                bundle = os.path.join(directory, "bundle.webstudio")
                export_bundle(
                    subflow, bundle, (),
                    ("Embedded", profiles.BUILTIN_TOKEN))
                profiles.delete_profile(
                    profiles.BUILTIN_TOKEN, "Embedded")

                library = os.path.join(directory, "subflows")
                os.makedirs(library)
                imported = import_subflow_file(
                    bundle, directory=library,
                    install_embedded_profile=False,
                    profile_name="Installed",
                    profile_token=profiles.BUILTIN_TOKEN)
                self.assertEqual(
                    imported["webdriver_config"]["builtin_profile"],
                    "Installed")
                self.assertEqual(imported["subflow_tab_mode"], "separate")
                self.assertEqual(imported["subflow_tab_profile"], "Installed")
            finally:
                profiles.DATA_ROOT = old_data
                profiles.LIBRARY_ROOT = old_library

    def test_import_subflow_can_use_an_installed_profile_instead(self):
        from webstudio.browser import profiles

        with tempfile.TemporaryDirectory() as directory:
            old_data = profiles.DATA_ROOT
            old_library = profiles.LIBRARY_ROOT
            profiles.DATA_ROOT = os.path.join(directory, "data")
            profiles.LIBRARY_ROOT = os.path.join(directory, "library")
            os.makedirs(profiles.DATA_ROOT, exist_ok=True)
            os.makedirs(profiles.LIBRARY_ROOT, exist_ok=True)
            try:
                profiles.create_profile("Embedded", profiles.BUILTIN_TOKEN)
                profiles.create_profile("Installed", profiles.BUILTIN_TOKEN)
                config = copy.deepcopy(DEFAULT_WEBDRIVER_CONFIG)
                config.update({
                    "browser": "Builtin", "browser_type": "builtin",
                    "builtin_profile": "Embedded",
                })
                project = os.path.join(directory, "project.webstudio")
                save_app_state(project, [], {}, config)
                bundle = os.path.join(directory, "bundle.webstudio")
                export_bundle(
                    project, bundle, (),
                    ("Embedded", profiles.BUILTIN_TOKEN))
                profiles.delete_profile(
                    profiles.BUILTIN_TOKEN, "Embedded")

                library = os.path.join(directory, "subflows")
                os.makedirs(library)
                imported = import_subflow_file(
                    bundle, directory=library,
                    install_embedded_profile=False,
                    profile_name="Installed",
                    profile_token=profiles.BUILTIN_TOKEN)
                self.assertEqual(
                    imported["webdriver_config"]["builtin_profile"],
                    "Installed")
                self.assertEqual(
                    [item["name"] for item in profiles.list_library_profiles(
                        profiles.BUILTIN_TOKEN)],
                    ["Installed"])

                installed = import_subflow_file(
                    bundle, directory=library,
                    install_embedded_profile=True)
                self.assertEqual(
                    installed["webdriver_config"]["builtin_profile"],
                    "Embedded")
                self.assertIn(
                    "Embedded",
                    [item["name"] for item in profiles.list_library_profiles(
                        profiles.BUILTIN_TOKEN)])

                collision = import_subflow_file(
                    bundle, directory=library,
                    install_embedded_profile=True)
                self.assertEqual(
                    collision["webdriver_config"]["builtin_profile"],
                    "Embedded (2)")
            finally:
                profiles.DATA_ROOT = old_data
                profiles.LIBRARY_ROOT = old_library


if __name__ == "__main__":
    unittest.main()
