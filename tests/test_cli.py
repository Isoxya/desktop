# -*- coding: utf-8 -*-
"""Headless CLI tests: parsing, dry-run validation, and GTK-free help."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.support import REPO_ROOT
from webstudio.cli import (
    EXIT_RUN_FAILED, EXIT_STOPPED, EXIT_VALIDATION,
    _emit_run_result, _parse_assignments, _prepare_variables, main,
    validate_project,
)
from webstudio.project import save_app_state
from webstudio.settings.defaults import DEFAULT_WEBDRIVER_CONFIG


class CliTestCase(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)

    def write_project(self, actions, variables=None, inputs=None,
                      outputs=None):
        path = Path(self.directory.name) / "project.webstudio"
        self.assertTrue(save_app_state(
            str(path), actions, variables or {}, DEFAULT_WEBDRIVER_CONFIG,
            project_inputs=inputs or [], project_outputs=outputs or []))
        return str(path)

    def test_parse_assignments_keeps_values_with_equals(self):
        self.assertEqual(
            _parse_assignments(
                ["url=https://example.com?a=1&b=2"], "--input"),
            {"url": "https://example.com?a=1&b=2"})

    def test_parse_assignments_rejects_an_empty_name(self):
        with self.assertRaises(ValueError):
            _parse_assignments(["=value"], "--set")

    def test_set_wins_over_input_and_saved_variables(self):
        inputs = [{
            "name": "env", "type": "text", "required": True,
            "default": "prod",
        }]
        variables, problems = _prepare_variables(
            {"env": "saved"}, inputs, {"env": "stage"}, {"env": "runtime"})
        self.assertEqual(problems, [])
        self.assertEqual(variables["env"], "runtime")

    def test_input_is_coerced_to_its_declared_type(self):
        inputs = [{
            "name": "count", "type": "integer", "required": True,
            "default": "",
        }]
        variables, problems = _prepare_variables(
            {}, inputs, {"count": "3"}, {})
        self.assertEqual(problems, [])
        self.assertEqual(variables["count"], 3)

    def test_unknown_input_is_reported(self):
        _variables, problems = _prepare_variables(
            {}, [], {"nope": "value"}, {})
        self.assertEqual(problems, ['Unknown project input "nope".'])

    def test_dry_run_accepts_a_valid_project(self):
        path = self.write_project(
            [
                {"id": "a1", "name": "Comment", "content": "hello"},
                {
                    "id": "a2", "name": "If_Condition",
                    "condition": "1 == 1",
                    "children": [
                        {"id": "a3", "name": "Comment", "content": "inside"},
                    ],
                },
            ],
            inputs=[{
                "name": "env", "type": "text", "required": True,
                "default": "prod",
            }],
            outputs=["result"],
        )
        result = validate_project(path)
        self.assertTrue(result["ok"], result["problems"])
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(result["action_count"], 3)
        self.assertEqual(result["inputs"], ["env"])
        self.assertEqual(result["outputs"], ["result"])

    def test_dry_run_reports_actions_expressions_and_inputs(self):
        path = self.write_project(
            [
                {"id": "a1", "name": "No_Such_Action"},
                {
                    "id": "a2", "name": "If_Condition",
                    "condition": "1 +", "children": [],
                },
            ],
            inputs=[{
                "name": "env", "type": "text", "required": True,
                "default": "",
            }],
        )
        result = validate_project(path)
        self.assertFalse(result["ok"])
        self.assertEqual(result["exit_code"], EXIT_VALIDATION)
        messages = [problem["message"] for problem in result["problems"]]
        self.assertTrue(any("No_Such_Action" in item for item in messages))
        self.assertTrue(any("not a valid expression" in item
                            for item in messages))
        self.assertTrue(any("is required" in item for item in messages))

    def test_dry_run_reports_a_missing_subflow(self):
        library = Path(self.directory.name) / "subflows"
        library.mkdir()
        path = self.write_project([
            {
                "id": "a1", "name": "Call_Subflow",
                "subflow": "Missing", "arguments": "",
            },
        ])
        result = validate_project(path, subflow_library=str(library))
        self.assertFalse(result["ok"])
        messages = [problem["message"] for problem in result["problems"]]
        self.assertTrue(any('subflow "Missing"' in item for item in messages))

    def test_dry_run_json_output(self):
        path = self.write_project([
            {"id": "a1", "name": "Comment", "content": "hello"},
        ])
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), \
                contextlib.redirect_stderr(stderr):
            exit_code = main(["run", path, "--dry-run", "--json"])
        self.assertEqual(exit_code, 0)
        payload = json.loads(stdout.getvalue())
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["action_count"], 1)

    def test_dry_run_and_help_do_not_import_gtk(self):
        path = self.write_project([
            {"id": "a1", "name": "Comment", "content": "hello"},
        ])
        code = (
            "import sys\n"
            "from webstudio.cli import main\n"
            "try:\n"
            "    main(['--help'])\n"
            "except SystemExit as exc:\n"
            "    assert exc.code == 0\n"
            "assert main(['run', %r, '--dry-run', '--json']) == 0\n"
            "assert 'gi' not in sys.modules\n"
        ) % path
        environment = dict(os.environ)
        environment["PYTHONPATH"] = str(REPO_ROOT)
        result = subprocess.run(
            [sys.executable, "-c", code], cwd=REPO_ROOT, env=environment,
            capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0,
                         result.stdout + result.stderr)

    def test_stopped_and_failed_exit_codes(self):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            self.assertEqual(
                _emit_run_result(
                    EXIT_STOPPED, "stopped", "stopped", True),
                EXIT_STOPPED)
        self.assertEqual(json.loads(stdout.getvalue())["exit_code"], 3)

        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            self.assertEqual(
                _emit_run_result(
                    EXIT_RUN_FAILED, "failed", "failed", False),
                EXIT_RUN_FAILED)
        self.assertIn("failed", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
