# -*- coding: utf-8 -*-
"""Subflows stored inside one project: model and runtime."""

import copy
import json
import queue
import unittest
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
from webstudio.project.schema import SCHEMA_VERSION, validate_project_data
from webstudio.project.subflows import (
    apply_input_defaults, find_subflow, input_names, input_rows,
    missing_subflow_references, normalize_param, normalize_project_inputs,
    params_document, parse_output_names, parse_params_document,
)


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
    def test_current_schema_is_accepted(self):
        data = {"schema_version": SCHEMA_VERSION, "actions": []}
        self.assertIs(validate_project_data(data), data)
        self.assertEqual(data["schema_version"], SCHEMA_VERSION)

    def test_version_one_is_accepted_as_migration_input(self):
        data = {"schema_version": 1, "actions": [], "variables": {"a": 1}}
        self.assertIs(validate_project_data(data), data)

    def test_other_schema_versions_are_refused(self):
        for version in (None, 0, 3, 4, SCHEMA_VERSION + 1):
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


class SubflowRecordsTest(unittest.TestCase):
    def test_find_by_id_or_name(self):
        record = _record(name="Useful")
        self.assertIs(find_subflow([record], "Useful"), record)
        self.assertIs(find_subflow([record], "useful"), record)
        self.assertIs(find_subflow([record], "Useful"), record)

    def test_missing_references_name_each_called_subflow(self):
        actions = [_call(name="Gone"), _call(name="Also Gone"),
                   _call(name="Here")]
        self.assertEqual(
            missing_subflow_references(actions, []),
            ["Gone", "Also Gone", "Here"])
        self.assertEqual(
            missing_subflow_references(actions, [_record(name="Here")]),
            ["Gone", "Also Gone"])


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
