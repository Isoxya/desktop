# -*- coding: utf-8 -*-
"""Get_Elements action: locator lists, records, limits and loop hand-off."""

import queue
import unittest

from isoxya.actions.registry import (
    ACTION_SCHEMA, ORDER, SINGLE_ELEMENT_ACTIONS, get_definition,
    new_action,
)
from isoxya.actions.runtime.browser import TimeoutException, wait_for_all
from isoxya.actions.runtime.execution.errors import ActionError
from isoxya.actions.runtime.interpreter import execute_actions
from isoxya.browser.compat import NoSuchElementException
from isoxya.actions.runtime.element_locators import LOCATOR_DATA_SCRIPT


class FakeWindow:
    def __init__(self, wait_timeout=0):
        self.webdriver_config = {"wait_timeout": wait_timeout}
        self.default_webdriver_config = {"max_loop_iterations": 10000}
        self.ui_queue = queue.Queue()
        self.active_driver = None
        self.active_process = None
        self.stop_requested = False

    def check_pause_and_stop(self):
        return self.stop_requested


class FakeElement:
    def __init__(self, text, css, xpath=None, tag="li", attributes=None):
        self.text = text
        self.css = css
        self.xpath = xpath or "//" + css.lstrip("#")
        self.tag_name = tag
        self.attributes = dict(attributes or {})


class FakeDriver:
    def __init__(self, elements, window, stop_on_find=False):
        self.elements = list(elements)
        self.window = window
        self.stop_on_find = stop_on_find
        self.find_all_calls = []
        self.find_one_calls = []
        self.script_calls = []

    def find_elements(self, by, value):
        self.find_all_calls.append((by, value))
        if self.stop_on_find:
            self.window.stop_requested = True
            return []
        return list(self.elements)

    def find_element(self, by, value):
        self.find_one_calls.append((by, value))
        for element in self.elements:
            if value in (element.css, element.xpath):
                return element
        raise NoSuchElementException(
            f"Unable to locate element: {{{by}: {value}}}")

    def execute_script(self, script, elements, attributes):
        self.script_calls.append((script, list(elements), list(attributes)))
        records = []
        for index, element in enumerate(elements):
            attributes_out = {}
            for name in attributes:
                if name in element.attributes:
                    attributes_out[name] = element.attributes[name].strip()
            records.append({
                "index": index,
                "css": element.css,
                "xpath": element.xpath,
                "tag": element.tag_name,
                "text": element.text.strip(),
                "attributes": attributes_out,
            })
        return records


def make(name, **settings):
    action = new_action(name)
    action.update(settings)
    return action


class GetElementsTest(unittest.TestCase):
    def setUp(self):
        self.window = FakeWindow()
        self.variables = {}
        self.elements = [
            FakeElement("First", "#first", "//*[@id='first']",
                        attributes={"data-id": " 1 ", "href": "/one"}),
            FakeElement("Second", "#second", "//*[@id='second']",
                        attributes={"data-id": "2 ", "href": "/two"}),
        ]

    def run_actions(self, actions, driver):
        self.window.active_driver = driver
        return execute_actions(
            self.window, actions, self.variables, driver)

    def test_registration_and_settings(self):
        spec = ACTION_SCHEMA["Get_Elements"]
        definition = get_definition("Get_Elements")
        self.assertEqual(spec.name, "Get_Elements")
        self.assertEqual(spec.group, "Browser - Extraction & Waits")
        self.assertIs(definition.spec, spec)
        self.assertIsNotNone(definition.run)
        self.assertIn("Get_Elements", ORDER)
        self.assertIn("Get_Elements", SINGLE_ELEMENT_ACTIONS)
        self.assertEqual(
            [param.key for param in spec.params],
            ["locator_strategy", "locator_value", "output_format",
             "output_locator", "limit", "attributes", "allow_empty",
             "save_to"])
        self.assertTrue(spec.params[-1].accepts == (list,))
        self.assertIn("nth-of-type", LOCATOR_DATA_SCRIPT)
        self.assertIn("shadow root", LOCATOR_DATA_SCRIPT)

    def test_saves_css_locators_in_page_order(self):
        driver = FakeDriver(self.elements, self.window)
        self.run_actions([
            make("Get_Elements",
                 locator_strategy="CSS Selector",
                 locator_value="li.item"),
        ], driver)
        self.assertEqual(self.variables["elements"], ["#first", "#second"])
        self.assertEqual(driver.find_all_calls,
                         [("css selector", "li.item")])
        self.assertEqual(driver.script_calls[0][0], LOCATOR_DATA_SCRIPT)
        self.assertEqual(driver.script_calls[0][1], self.elements)
        self.assertEqual(driver.script_calls[0][2], [])

    def test_saves_xpath_locators_when_selected(self):
        driver = FakeDriver(self.elements, self.window)
        self.run_actions([
            make("Get_Elements",
                 locator_strategy="CSS Selector",
                 locator_value="li.item",
                 output_locator="XPath"),
        ], driver)
        self.assertEqual(self.variables["elements"],
                         ["//*[@id='first']", "//*[@id='second']"])

    def test_saves_records_with_selected_attributes_and_limit(self):
        driver = FakeDriver(self.elements, self.window)
        self.run_actions([
            make("Get_Elements",
                 locator_strategy="CSS Selector",
                 locator_value="li.item",
                 output_format="Records",
                 output_locator="XPath",
                 attributes="data-id, href, data-id",
                 limit=1,
                 save_to="rows"),
        ], driver)
        self.assertEqual(self.variables["rows"], [{
            "index": 0,
            "locator": "//*[@id='first']",
            "xpath": "//*[@id='first']",
            "tag": "li",
            "text": "First",
            "attributes": {"data-id": "1", "href": "/one"},
        }])
        self.assertEqual(driver.script_calls[0][1], self.elements[:1])
        self.assertEqual(driver.script_calls[0][2], ["data-id", "href"])

    def test_empty_result_fails_without_allow_empty(self):
        driver = FakeDriver([], self.window)
        with self.assertRaises(ActionError) as raised:
            self.run_actions([
                make("Get_Elements",
                     locator_strategy="CSS Selector",
                     locator_value="li.missing"),
            ], driver)
        self.assertEqual(raised.exception.code, "timeout")
        self.assertIn("No elements matched CSS Selector 'li.missing'",
                      str(raised.exception))
        self.assertNotIn("elements", self.variables)

    def test_empty_result_saves_an_empty_list_when_allowed(self):
        driver = FakeDriver([], self.window)
        self.run_actions([
            make("Get_Elements",
                 locator_strategy="CSS Selector",
                 locator_value="li.missing",
                 allow_empty=True),
        ], driver)
        self.assertEqual(self.variables["elements"], [])

    def test_stop_interrupts_the_wait(self):
        window = FakeWindow(wait_timeout=30)
        driver = FakeDriver([], window, stop_on_find=True)

        class Context:
            action = {
                "name": "Get_Elements",
                "locator_strategy": "CSS Selector",
                "locator_value": "li.missing",
            }
            timeout = 30

            def res(self, value):
                return value

            def check_stop(self):
                return window.stop_requested

        Context.driver = driver
        with self.assertRaises(TimeoutException) as raised:
            wait_for_all(Context())
        self.assertIn("Stopped by user while waiting for elements.",
                      str(raised.exception))

    def test_for_each_hands_a_locator_to_a_downstream_action(self):
        driver = FakeDriver(self.elements, self.window)
        self.run_actions([
            make("Get_Elements",
                 locator_strategy="CSS Selector",
                 locator_value="li.item"),
            make("For_Each", source="@elements", item_var="item",
                 index_var="index", children=[
                     make("Get_Element_Text",
                          locator_strategy="CSS Selector",
                          locator_value="@item",
                          save_to="last_text"),
                     make("Set_Variable", assignment="last_index = @index"),
                 ]),
        ], driver)
        self.assertEqual(self.variables["elements"], ["#first", "#second"])
        self.assertEqual(self.variables["last_text"], "Second")
        self.assertEqual(self.variables["last_index"], 1)
        self.assertEqual(driver.find_one_calls,
                         [("css selector", "#first"),
                          ("css selector", "#second")])

    def test_record_paths_resolve_in_for_each(self):
        driver = FakeDriver(self.elements, self.window)
        self.run_actions([
            make("Get_Elements",
                 locator_strategy="CSS Selector",
                 locator_value="li.item",
                 output_format="Records",
                 attributes="data-id",
                 save_to="rows"),
            make("For_Each", source="@rows", item_var="row", children=[
                make("Set_Variable", assignment="last_tag = @row[\"tag\"]"),
                make("Set_Variable",
                     assignment="last_id = @row.attributes[\"data-id\"]"),
            ]),
        ], driver)
        self.assertEqual(self.variables["last_tag"], "li")
        self.assertEqual(self.variables["last_id"], "2")


if __name__ == "__main__":
    unittest.main()
