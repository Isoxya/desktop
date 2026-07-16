# -*- coding: utf-8 -*-
"""Breakpoints, step modes, and the interpreter's pause boundaries."""

import queue
import threading
import unittest

from webstudio.actions.registry import new_action
from webstudio.actions.runtime.debug import DebugController
from webstudio.actions.runtime.interpreter import execute_actions
from webstudio.app.events import ActionFinished, ActionStarted


class FakeWindow:
    def __init__(self):
        self.webdriver_config = {}
        self.ui_queue = queue.Queue()
        self.active_driver = None
        self.active_process = None
        self.stop_requested = False
        self.is_paused = False
        self.pause_cond = threading.Condition()
        self.pauses = []

    def check_pause_and_stop(self):
        return self.stop_requested

    def on_debug_pause(self, path, action, depth, reason="breakpoint"):
        self.pauses.append(
            (path, action.get("id"), depth, reason))
        # Do not wait in unit tests: stop the run at this boundary instead.
        self.stop_requested = True



def make(name, **settings):
    item = new_action(name)
    item.update(settings)
    return item


def drain(window):
    events = []
    while True:
        try:
            events.append(window.ui_queue.get_nowait())
        except queue.Empty:
            return events


class DebugControllerTest(unittest.TestCase):
    def test_breakpoints_match_action_ids(self):
        controller = DebugController({"a2"})
        self.assertEqual(controller.should_pause("a1", "0", 0), (False, ""))
        self.assertEqual(
            controller.should_pause("a2", "1", 0), (True, "breakpoint"))

    def test_continue_skips_the_action_under_the_pause(self):
        controller = DebugController({"a1"})
        controller.last_paused_path = "1"
        controller.continue_run()

        self.assertEqual(controller.should_pause("a1", "1", 0), (False, ""))
        self.assertEqual(
            controller.should_pause("a1", "1", 0), (True, "breakpoint"))

    def test_step_over_ignores_nested_actions(self):
        controller = DebugController()
        controller.last_paused_path = "1"
        controller.last_paused_depth = 0
        controller.step_over()

        self.assertEqual(controller.should_pause("", "1", 0), (False, ""))
        self.assertEqual(controller.should_pause("", "1.0", 1), (False, ""))
        self.assertEqual(
            controller.should_pause("", "2", 0), (True, "step"))

    def test_step_into_pauses_inside_the_next_action(self):
        controller = DebugController()
        controller.last_paused_path = "1"
        controller.last_paused_depth = 0
        controller.step_into()

        self.assertEqual(controller.should_pause("", "1", 0), (False, ""))
        self.assertEqual(
            controller.should_pause("", "1.0", 1), (True, "step"))

    def test_step_out_waits_for_the_parent_depth(self):
        controller = DebugController()
        controller.last_paused_path = "1.0"
        controller.last_paused_depth = 1
        controller.step_out()

        self.assertEqual(controller.should_pause("", "1.0", 1), (False, ""))
        self.assertEqual(controller.should_pause("", "1.1", 1), (False, ""))
        self.assertEqual(
            controller.should_pause("", "2", 0), (True, "step"))

    def test_breakpoints_can_change_during_a_run(self):
        controller = DebugController()
        controller.set_breakpoints({"a2"})
        self.assertEqual(
            controller.should_pause("a2", "1", 0), (True, "breakpoint"))
        controller.set_breakpoints(set())
        self.assertEqual(controller.should_pause("a2", "1", 0), (False, ""))


class DebugInterpreterTest(unittest.TestCase):
    def test_breakpoint_pauses_before_the_matching_action(self):
        window = FakeWindow()
        actions = [
            make("Set_Variable", assignment="first = 1", id="a1"),
            make("Set_Variable", assignment="second = 2", id="a2"),
        ]
        breakpoint_id = str(actions[1]["id"])
        controller = DebugController({breakpoint_id})

        _, flow = execute_actions(
            window, actions, {}, None, debug=controller)

        self.assertIsNotNone(flow)
        self.assertEqual(flow.kind.value, "stop")
        self.assertEqual(window.pauses, [("1", breakpoint_id, 0,
                                         "breakpoint")])

    def test_events_report_paths_and_statuses_for_top_level_actions(self):
        window = FakeWindow()
        actions = [
            make("Set_Variable", assignment="first = 1"),
            make("Set_Variable", assignment="second = 2"),
        ]

        execute_actions(window, actions, {}, None)

        events = [event for event in drain(window)
                  if isinstance(event, (ActionStarted, ActionFinished))]
        self.assertEqual(len(events), 4)
        self.assertIsInstance(events[0], ActionStarted)
        self.assertEqual((events[0].index, events[0].path), (0, "0"))
        self.assertEqual(events[0].action["name"], "Set_Variable")
        self.assertIsInstance(events[1], ActionFinished)
        self.assertEqual((events[1].index, events[1].path), (0, "0"))
        self.assertEqual(events[1].status, "success")
        self.assertGreaterEqual(events[1].duration, 0.0)
        self.assertEqual((events[2].index, events[2].path), (1, "1"))
        self.assertEqual((events[3].index, events[3].path), (1, "1"))


if __name__ == "__main__":
    unittest.main()
