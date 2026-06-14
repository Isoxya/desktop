# -*- coding: utf-8 -*-
"""Everything one action handler may use, and nothing about GTK."""

import time

from webstudio.actions.runtime import browser as browser_runtime
from webstudio.secrets import redact_text
from webstudio.actions.runtime.support import notify_vars
from webstudio.actions.runtime.values import (
    destination, detach, get_container, resolve_path, resolve_typed, resolve_val,
    to_int,
)


class FlowState:
    """State shared by the action list, not by one action."""

    def __init__(self, driver=None, cleanup=False, cleanup_deadline=None,
                 caught_error=None, run_id="", run_deadline=None,
                 run_timeout=0, debug=None, depth=0, path_prefix="",
                 run_report=None, journal=None):
        self.driver = driver
        self.prev_if = None
        self.prev_try = None
        # A Finally block runs with cleanup=True after Stop.  It ignores the
        # stop flag until its bounded budget expires so it can release
        # resources, but it cannot run forever.
        self.cleanup = bool(cleanup)
        self.cleanup_deadline = cleanup_deadline
        # The structured error currently handled by a Catch block.  Nested
        # blocks inherit it so Rethrow works anywhere inside that catch.
        self.caught_error = caught_error
        # Recovery bookkeeping for the outermost action list.  ``top_index``
        # is the action that failed; ``pre_snapshot`` is the variables just
        # before it started, so Retry/Skip can discard partial changes.
        self.top_index = 0
        self.pre_snapshot = None
        # The action actually running inside a list.  A Try group's Catch and
        # Finally siblings run under the group's top-level index but still
        # need their own recovery anchor.
        self.running_index = None
        self.action_snapshot = None
        self.action_restore = None
        self.recovery_resume_index = None
        self.track_recovery = False
        # One id for the whole run, shared by subflows and recovery, and the
        # attempt number of the action currently running.
        self.run_id = str(run_id or "")
        self.attempt = 1
        # The run-level deadline is checked only at the top level so a Catch
        # cannot swallow a timeout and keep running.
        self.run_deadline = run_deadline
        self.run_timeout = int(run_timeout or 0)
        # Debug state is shared by every nested action list in this run.
        self.debug = debug
        self.depth = int(depth or 0)
        self.path_prefix = str(path_prefix or "")
        self.action_started = 0.0
        # Reports are shared by nested lists, so child actions keep their
        # timings, retries, and errors instead of only recording the parent.
        self.run_report = run_report
        # The journal is shared by nested lists so every executed action is
        # visible in the run timeline; durable resume still uses top-level
        # indices only.
        self.journal = journal

    def child_path(self, index):
        """The dotted path of one action below this list."""
        return (f"{self.path_prefix}.{index}"
                if self.path_prefix else str(index))

    def should_stop(self, parent_window):
        """Whether this action list should stop now."""
        if self.cleanup:
            if self.cleanup_deadline is None:
                return False
            return time.monotonic() >= self.cleanup_deadline
        return parent_window.check_pause_and_stop()


class ActionContext:
    """One action's view of the run."""

    def __init__(self, parent_window, action, runtime_vars, flow,
                 index=0, total=1):
        self.pw = parent_window
        self.action = action
        self.runtime_vars = runtime_vars
        self.flow = flow
        self.index = index
        self.total = total

    @property
    def name(self):
        return self.action.get("name", "")

    @property
    def driver(self):
        return self.flow.driver

    @driver.setter
    def driver(self, driver):
        self.flow.driver = driver

    @property
    def prev_if(self):
        return self.flow.prev_if

    @prev_if.setter
    def prev_if(self, value):
        self.flow.prev_if = value

    @property
    def prev_try(self):
        return self.flow.prev_try

    @prev_try.setter
    def prev_try(self, value):
        self.flow.prev_try = value

    @property
    def caught_error(self):
        return self.flow.caught_error

    @property
    def timeout(self):
        return browser_runtime.get_timeout(self.pw)

    @property
    def run_id(self):
        return self.flow.run_id

    @property
    def attempt(self):
        return self.flow.attempt

    @property
    def vfs(self):
        """The run's virtual filesystem."""
        from webstudio.actions.runtime.vfs import for_run
        return for_run(self.flow.run_id)

    def res(self, expr):
        return resolve_val(expr, self.runtime_vars, self.pw)

    def resolve_path(self, value):
        return resolve_path(value, self.runtime_vars, self.pw)

    def resolve_typed(self, expr):
        return resolve_typed(expr, self.runtime_vars, self.pw)

    def dest(self, key, default):
        from webstudio.actions.runtime.variable_paths import (
            resolve_variable_path,
        )
        return resolve_variable_path(
            destination(self.action, key, default),
            self.runtime_vars, self.pw)

    def to_int(self, value):
        return to_int(value)

    def detach(self, value):
        return detach(value)

    def get_container(self, key, expected, label):
        return get_container(
            self.action, key, self.runtime_vars, self.pw, expected, label)

    def notify(self):
        notify_vars(self.pw, self.runtime_vars)

    def warn(self, message):
        # Console output is an output boundary; a warning may quote a value.
        print(redact_text(str(message)))

    def check_stop(self):
        return self.flow.should_stop(self.pw)

    def run_children(self, cleanup=False, cleanup_deadline=None,
                     caught_error=None):
        """Run this action's children and return their control-flow result."""
        if not self.action.get("children"):
            return None
        if caught_error is None:
            caught_error = self.flow.caught_error
        if cleanup_deadline is None:
            cleanup_deadline = self.flow.cleanup_deadline
        cleanup = cleanup or self.flow.cleanup
        from webstudio.actions.runtime.interpreter import execute_actions
        driver, flow = execute_actions(
            self.pw, self.action["children"], self.runtime_vars,
            self.flow.driver, cleanup=cleanup,
            cleanup_deadline=cleanup_deadline, caught_error=caught_error,
            run_id=self.flow.run_id, run_deadline=self.flow.run_deadline,
            debug=self.flow.debug, depth=self.flow.depth + 1,
            path_prefix=self.flow.child_path(self.index),
            run_report=self.flow.run_report, journal=self.flow.journal)
        self.flow.driver = driver
        return flow
