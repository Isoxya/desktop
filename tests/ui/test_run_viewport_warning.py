# -*- coding: utf-8 -*-
"""Hard browser actions warn when the fixed viewport is turned off."""

import unittest
from types import SimpleNamespace

from isoxya.ui.shell.run_viewport_warning import (
    hard_action_names, viewport_warning_actions,
)


def _action(name, **settings):
    return {"id": name.lower(), "name": name, **settings}


class HardActionScanTest(unittest.TestCase):
    def test_nested_hard_actions_are_listed_once(self):
        actions = [
            _action("If_Condition", children=[
                _action("Click_Coordinates"),
                _action("Press_Keys"),
                _action("Click_Coordinates"),
            ]),
            _action("Comment"),
        ]
        self.assertEqual(
            hard_action_names(actions),
            ("Click_Coordinates", "Press_Keys"))

    def test_called_subflows_are_scanned_without_following_cycles(self):
        subflows = [{
            "id": "coordinates",
            "name": "Coordinates",
            "actions": [
                _action("Drag_and_Drop_Coordinates"),
                _action("Call_Subflow", subflow="coordinates"),
            ],
        }]
        actions = [_action("Call_Subflow", subflow="coordinates")]
        self.assertEqual(
            hard_action_names(actions, subflows),
            ("Drag_and_Drop_Coordinates",))

    def test_actions_outside_the_hard_group_do_not_warn(self):
        actions = [
            _action("Click_Element"),
            _action("Scroll_to_Element"),
        ]
        self.assertEqual(hard_action_names(actions), ())


class ViewportWarningTest(unittest.TestCase):
    def setUp(self):
        self.actions = [_action("Click_Coordinates")]

    def test_panel_mode_needs_a_warning(self):
        host = SimpleNamespace(
            VIEWPORT_FIXED="fixed",
            browser_viewport_mode="panel")
        self.assertEqual(
            viewport_warning_actions(host, self.actions),
            ("Click_Coordinates",))

    def test_fixed_mode_needs_no_warning(self):
        host = SimpleNamespace(
            VIEWPORT_FIXED="fixed",
            browser_viewport_mode="fixed")
        self.assertEqual(viewport_warning_actions(host, self.actions), ())

    def test_current_viewport_method_is_used_when_present(self):
        host = SimpleNamespace(
            VIEWPORT_FIXED="fixed",
            _current_browser_viewport_mode=lambda: "fixed")
        self.assertEqual(viewport_warning_actions(host, self.actions), ())


if __name__ == "__main__":
    unittest.main()
