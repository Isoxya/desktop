# -*- coding: utf-8 -*-
"""The two escape hatches are contained: argv shell and isolated Python."""

import os
import queue
import shlex
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from webstudio.actions.registry import new_action
from webstudio.actions.runtime.execution.errors import ActionError
from webstudio.actions.runtime.interpreter import execute_actions
from webstudio.actions.runtime.python_safety import needs_trusted


class FakeWindow:
    def __init__(self):
        self.webdriver_config = {"wait_timeout": 1}
        self.default_webdriver_config = {"max_loop_iterations": 100}
        self.ui_queue = queue.Queue()
        self.active_driver = None
        self.active_process = None
        self.stop_requested = False

    def check_pause_and_stop(self):
        return self.stop_requested


def make(name, **settings):
    item = new_action(name)
    item.update(settings)
    return item


class SafetyDetectionTest(unittest.TestCase):
    def test_driver_is_detected_through_an_ast_not_a_substring(self):
        self.assertTrue(needs_trusted("variables['x'] = driver is None"))
        self.assertFalse(needs_trusted("variables['x'] = 'a driver'"))
        self.assertFalse(needs_trusted("this is not valid Python"))


class ShellSafetyTest(unittest.TestCase):
    def setUp(self):
        self.window = FakeWindow()
        self.variables = {}

    def run_actions(self, actions):
        return execute_actions(
            self.window, actions, self.variables, None)

    def _python_command(self, source, *arguments):
        parts = [sys.executable, "-c", source, *arguments]
        if os.name == "nt":
            return subprocess.list2cmdline(parts)
        return " ".join(shlex.quote(part) for part in parts)

    def test_argv_mode_preserves_quoted_arguments(self):
        source = "import sys; print(sys.argv[1])"
        self.run_actions([
            make("Run_Shell_Command_Script",
                 command=self._python_command(source, "a b"),
                 save_to="output"),
        ])
        self.assertEqual(self.variables["output"], "a b")

    def test_argv_mode_does_not_execute_shell_syntax(self):
        source = "import sys; print(sys.argv[1])"
        argument = "; echo INJECTED"
        self.run_actions([
            make("Run_Shell_Command_Script",
                 command=self._python_command(source, argument),
                 save_to="output"),
        ])
        self.assertEqual(self.variables["output"], argument)

    def test_shell_mode_is_explicit(self):
        command = ("echo one&echo two" if os.name == "nt"
                   else "printf 'one\\ntwo\\n'")
        self.run_actions([
            make("Run_Shell_Command_Script",
                 command=command, shell=True,
                 save_to="output"),
        ])
        self.assertEqual(self.variables["output"].splitlines(), ["one", "two"])

    def test_cwd_environment_and_stdin(self):
        with tempfile.TemporaryDirectory() as folder:
            source = (
                "import os, sys; "
                "print(os.getcwd()); "
                "print(os.environ['WS_TEST']); "
                "print(sys.stdin.read())")
            self.run_actions([
                make("Run_Shell_Command_Script",
                     command=self._python_command(source),
                     cwd=folder, env='{"WS_TEST": "yes"}',
                     stdin="hello", save_to="output"),
            ])
            lines = self.variables["output"].splitlines()
            self.assertEqual(lines[0], folder)
            self.assertEqual(lines[1], "yes")
            self.assertEqual(lines[2], "hello")

    def test_stderr_and_exit_code_can_be_saved(self):
        source = (
            "import sys; sys.stderr.write('nope'); sys.exit(3)")
        self.run_actions([
            make("Run_Shell_Command_Script",
                 command=self._python_command(source),
                 save_to="output", save_stderr="errors",
                 save_exit_code="code"),
        ])
        self.assertEqual(self.variables["output"], "")
        self.assertEqual(self.variables["errors"], "nope")
        self.assertEqual(self.variables["code"], 3)

    def test_timeout_kills_the_process_group(self):
        source = "import time; time.sleep(5)"
        started = time.monotonic()
        with self.assertRaises(ActionError) as raised:
            self.run_actions([
                make("Run_Shell_Command_Script",
                     command=self._python_command(source),
                     timeout=0.2, save_to="output"),
            ])
        self.assertEqual(raised.exception.code, "shell_timeout")
        self.assertLess(time.monotonic() - started, 3)
        self.assertIsNone(self.window.active_process)

    def test_stop_kills_the_process_group(self):
        source = "import time; time.sleep(5)"
        timer = threading.Timer(
            0.2, setattr, (self.window, "stop_requested", True))
        timer.start()
        self.addCleanup(timer.cancel)
        started = time.monotonic()
        self.run_actions([
            make("Run_Shell_Command_Script",
                 command=self._python_command(source),
                 timeout=30, save_to="output"),
        ])
        self.assertTrue(self.window.stop_requested)
        self.assertLess(time.monotonic() - started, 3)
        self.assertNotIn("output", self.variables)
        self.assertIsNone(self.window.active_process)

    def test_bad_environment_and_quoting_are_structured_errors(self):
        with self.assertRaises(ActionError) as raised:
            self.run_actions([
                make("Run_Shell_Command_Script",
                     command="printf ok", env="not json",
                     save_to="output"),
            ])
        self.assertEqual(raised.exception.code, "invalid_environment")

        if os.name != "nt":
            # CommandLineToArgvW accepts unmatched quotes; POSIX shlex does
            # not, so only the POSIX splitter has this structured error.
            with self.assertRaises(ActionError) as raised:
                self.run_actions([
                    make("Run_Shell_Command_Script",
                         command="printf 'unterminated", save_to="output"),
                ])
            self.assertEqual(raised.exception.code, "invalid_arguments")


class PythonSafetyTest(unittest.TestCase):
    def setUp(self):
        self.window = FakeWindow()
        self.variables = {"n": 1}

    def run_actions(self, actions):
        return execute_actions(
            self.window, actions, self.variables, None)

    def test_isolated_mode_round_trips_json_variables(self):
        self.run_actions([
            make("Run_Python_Code", code=(
                "variables['made'] = variables['n'] + 1\n"
                "variables['label'] = 'ok'\n"
                "print('not a result')")),
        ])
        self.assertEqual(self.variables["made"], 2)
        self.assertEqual(self.variables["label"], "ok")

    def test_isolated_mode_has_no_driver(self):
        self.run_actions([
            make("Run_Python_Code", code=(
                "variables['has_driver'] = 'driver' in globals()")),
        ])
        self.assertIs(self.variables["has_driver"], False)

    def test_driver_requires_trusted_mode(self):
        with self.assertRaises(ActionError) as raised:
            self.run_actions([
                make("Run_Python_Code",
                     code="variables['seen'] = driver is None"),
            ])
        self.assertEqual(
            raised.exception.code, "python_trusted_required")
        self.assertNotIn("seen", self.variables)

    def test_trusted_mode_receives_the_driver(self):
        self.run_actions([
            make("Run_Python_Code",
                 code="variables['seen'] = driver is None", trusted=True),
        ])
        self.assertIs(self.variables["seen"], True)

    def test_timeout_kills_the_isolated_process(self):
        started = time.monotonic()
        with self.assertRaises(ActionError) as raised:
            self.run_actions([
                make("Run_Python_Code",
                     code="while True:\n    pass", timeout=0.2),
            ])
        self.assertEqual(raised.exception.code, "python_timeout")
        self.assertLess(time.monotonic() - started, 3)
        self.assertIsNone(self.window.active_process)

    def test_structured_python_error_keeps_details(self):
        with self.assertRaises(ActionError) as raised:
            self.run_actions([
                make("Run_Python_Code",
                     code="raise ValueError('bad input')"),
            ])
        error = raised.exception
        self.assertEqual(error.code, "python_error")
        self.assertIn("ValueError", str(error))
        self.assertIn("bad input", str(error))
        self.assertIn("traceback", error.details)
        self.assertEqual(error.details["stdout"], "")

    def test_memory_limit_is_available_to_the_subprocess(self):
        self.run_actions([
            make("Run_Python_Code",
                 code="variables['ok'] = True", memory_limit_mb=128),
        ])
        self.assertIs(self.variables["ok"], True)

    def test_removed_variables_are_removed_in_the_parent(self):
        self.variables["gone"] = "yes"
        self.run_actions([
            make("Run_Python_Code", code="del variables['gone']"),
        ])
        self.assertNotIn("gone", self.variables)

    def test_process_cleanup_after_each_run(self):
        self.run_actions([make("Run_Python_Code", code="pass")])
        self.assertIsNone(self.window.active_process)


if __name__ == "__main__":
    unittest.main()
