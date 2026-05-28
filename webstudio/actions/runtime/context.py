# -*- coding: utf-8 -*-
"""Everything one action handler may use, and nothing about GTK."""

from webstudio.actions.runtime import browser as browser_runtime
from webstudio.actions.runtime.logging import log_ai, log_verbose, notify_vars
from webstudio.actions.runtime.values import (
    destination, detach, get_container, resolve_path, resolve_typed, resolve_val,
    to_int,
)


class FlowState:
    """State shared by the action list, not by one action."""

    def __init__(self, driver=None):
        self.driver = driver
        self.prev_if = None
        self.prev_try = None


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
    def timeout(self):
        return browser_runtime.get_timeout(self.pw)

    def res(self, expr):
        return resolve_val(expr, self.runtime_vars, self.pw)

    def resolve_path(self, value):
        return resolve_path(value, self.runtime_vars, self.pw)

    def resolve_typed(self, expr):
        return resolve_typed(expr, self.runtime_vars, self.pw)

    def dest(self, key, default):
        return destination(self.action, key, default)

    def to_int(self, value):
        return to_int(value)

    def detach(self, value):
        return detach(value)

    def get_container(self, key, expected, label):
        return get_container(
            self.action, key, self.runtime_vars, self.pw, expected, label)

    def notify(self):
        notify_vars(self.pw, self.runtime_vars)

    def log(self, message):
        log_verbose(self.pw, message)

    def ai(self, message):
        log_ai(self.pw, message)

    def warn(self, message):
        self.pw.log_message(message)

    def check_stop(self):
        return self.pw.check_pause_and_stop()

    def run_children(self):
        """Run this action's children and return their control-flow result."""
        if not self.action.get("children"):
            return None
        from webstudio.actions.runtime.interpreter import execute_actions
        driver, flow = execute_actions(
            self.pw, self.action["children"], self.runtime_vars,
            self.flow.driver)
        self.flow.driver = driver
        return flow
