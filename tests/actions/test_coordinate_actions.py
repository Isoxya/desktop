# -*- coding: utf-8 -*-
"""Coordinate browser actions address viewport points, not elements."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from isoxya.actions.registry import ACTION_SCHEMA
from isoxya.actions.runtime import browser as browser_runtime
from isoxya.actions.web.interactions.click_coordinates import run as click_run
from isoxya.actions.web.interactions.drag_and_drop_coordinates import (
    run as drag_run,
)
from isoxya.actions.web.interactions.hover_coordinates import run as hover_run
from isoxya.actions.web.interactions.press_keys import run as keys_run
from isoxya.actions.web.interactions.scroll_by_pixels import run as scroll_run

HARD_ACTIONS = (
    "Click_Coordinates", "Hover_Coordinates", "Press_Keys",
    "Drag_and_Drop_Coordinates", "Scroll_by_Pixels",
)


class ActiveElement:
    def __init__(self):
        self.values = []

    def send_keys(self, value):
        self.values.append(value)


class FakeDriver:
    def __init__(self):
        self.calls = []
        self.active = ActiveElement()
        self.switch_to = SimpleNamespace(active_element=self.active)

    def execute_script(self, script, *args):
        self.calls.append((script, args))


class FakeContext:
    def __init__(self, name, driver, **action):
        self.name = name
        self.driver = driver
        self.action = action
        self.timeout = 10

    def res(self, value):
        return value


class CoordinateActionTest(unittest.TestCase):
    def test_coordinate_actions_live_in_the_hard_actions_group(self):
        for name in HARD_ACTIONS:
            self.assertEqual(
                ACTION_SCHEMA[name].group, "Browser - hard actions")

    def test_all_hard_actions_have_a_two_second_delay(self):
        for name in HARD_ACTIONS:
            delay = ACTION_SCHEMA[name].param("delay")
            self.assertIsNotNone(delay, name)
            self.assertEqual(float(delay.default), 2.0, name)

    def test_hard_actions_use_separate_x_and_y_settings(self):
        for name in ("Click_Coordinates", "Hover_Coordinates"):
            spec = ACTION_SCHEMA[name]
            self.assertIsNotNone(spec.param("x"), name)
            self.assertIsNotNone(spec.param("y"), name)
            self.assertIsNone(spec.param("coordinates"), name)
        scroll = ACTION_SCHEMA["Scroll_by_Pixels"]
        self.assertIsNotNone(scroll.param("x"))
        self.assertIsNotNone(scroll.param("y"))
        self.assertIsNone(scroll.param("offset"))
        drag = ACTION_SCHEMA["Drag_and_Drop_Coordinates"]
        for key in ("source_x", "source_y", "target_x", "target_y"):
            self.assertIsNotNone(drag.param(key), key)
        self.assertIsNone(drag.param("source"))
        self.assertIsNone(drag.param("target"))

    def test_click_uses_the_chosen_mouse_button_and_point(self):
        driver = FakeDriver()
        click_run(FakeContext(
            "Click_Coordinates", driver,
            x=12, y=34, button="Right", delay=0))
        _script, args = driver.calls[-1]
        self.assertEqual(args[:3], (12.0, 34.0, 2))
        self.assertIn("contextmenu", args[3])

    def test_hover_moves_over_the_point(self):
        driver = FakeDriver()
        hover_run(FakeContext(
            "Hover_Coordinates", driver, x=40, y=50, delay=0))
        _script, args = driver.calls[-1]
        self.assertEqual(args[:2], (40.0, 50.0))
        self.assertEqual(args[2][-1], "mousemove")

    def test_drag_uses_both_points(self):
        driver = FakeDriver()
        drag_run(FakeContext(
            "Drag_and_Drop_Coordinates", driver,
            source_x=10, source_y=20, target_x=30, target_y=40, delay=0))
        _script, args = driver.calls[-1]
        self.assertEqual(args, (10.0, 20.0, 30.0, 40.0))

    def test_scroll_uses_separate_signed_offsets(self):
        driver = FakeDriver()
        scroll_run(FakeContext(
            "Scroll_by_Pixels", driver, x=-10, y=25, delay=0))
        script, args = driver.calls[-1]
        self.assertEqual(args, (-10.0, 25.0))
        self.assertIn("scrollBy", script)

    def test_press_keys_uses_the_focused_element(self):
        driver = FakeDriver()
        keys_run(FakeContext(
            "Press_Keys", driver, keys="ENTER", send_as="Key name",
            delay=0))
        self.assertEqual(driver.active.values, ["\ue006"])

    def test_press_keys_types_ordinary_text_literally(self):
        driver = FakeDriver()
        keys_run(FakeContext("Press_Keys", driver, keys="hello", delay=0))
        self.assertEqual(driver.active.values, ["hello"])

    def test_press_keys_can_type_a_special_key_word_literally(self):
        driver = FakeDriver()
        keys_run(FakeContext(
            "Press_Keys", driver, keys="ENTER", send_as="Text", delay=0))
        self.assertEqual(driver.active.values, ["ENTER"])

    def test_missing_delay_defaults_to_two_seconds(self):
        ctx = FakeContext("Click_Coordinates", FakeDriver(), x=1, y=2)
        self.assertEqual(browser_runtime.hard_action_delay(ctx), 2.0)

    def test_negative_delay_is_rejected(self):
        ctx = FakeContext(
            "Click_Coordinates", FakeDriver(), x=1, y=2, delay=-1)
        with self.assertRaises(ValueError):
            browser_runtime.hard_action_delay(ctx)

    def test_delay_waits_before_dispatching_the_action(self):
        driver = FakeDriver()
        with patch.object(browser_runtime, "_pause_driver") as pause, \
                patch.object(
                    browser_runtime.time, "monotonic",
                    side_effect=[0.0, 0.0, 2.0]):
            click_run(FakeContext(
                "Click_Coordinates", driver, x=1, y=2, delay=2))
        pause.assert_called_once_with(driver, 0.1)
        self.assertEqual(len(driver.calls), 1)
        self.assertIn("wsMouseAt", driver.calls[0][0])

    def test_negative_coordinates_are_rejected(self):
        with self.assertRaises(ValueError):
            browser_runtime.parse_point("-1, 20")
        with self.assertRaises(ValueError):
            click_run(FakeContext(
                "Click_Coordinates", FakeDriver(), x=-1, y=20, delay=0))


if __name__ == "__main__":
    unittest.main()
