# -*- coding: utf-8 -*-
"""UX-17: Call_Subflow shows the selected subflow's documentation."""

import types
import unittest

from tests.support import require_gtk


class _Selector:
    def __init__(self, reference=""):
        self.reference = reference
        self.callbacks = []

    def get(self):
        return self.reference

    def connect_changed(self, callback):
        self.callbacks.append(callback)

    def choose(self, reference):
        self.reference = reference
        for callback in self.callbacks:
            callback()


def _record(name, description, body, tab_mode="same",
            tab_profile=None, resolution=None):
    return {
        "id": name.lower(),
        "name": name,
        "path": "",
        "loaded": True,
        "variables": {"a": 1, "b": 2},
        "subflow_inputs": ["a", "b"],
        "subflow_input_descriptions": {
            "a": "First number", "b": "Second number"},
        "subflow_description": description,
        "subflow_tab_mode": tab_mode,
        "subflow_tab_profile": tab_profile,
        "subflow_resolution": resolution,
        "actions": body,
        "missing": False,
    }


def _return(name):
    return {"name": "Return", "variables": name, "children": []}


@require_gtk
class CallSubflowDocumentationTest(unittest.TestCase):
    def setUp(self):
        from isoxya.actions.registry import get_spec
        from isoxya.ui.editor.dialogs.dialog_views import SubflowArgumentsView

        self.add_records = [
            _record("Add", "Adds two numbers.", [_return("sum")],
                    tab_mode="separate", tab_profile="Work",
                    resolution="1440x900"),
            _record("Multiply", "Multiplies two numbers.",
                    [_return("product")]),
        ]
        parent = types.SimpleNamespace(subflows=self.add_records)
        dialog = types.SimpleNamespace(parent_window=parent)
        self.view = SubflowArgumentsView(
            dialog, get_spec("Call_Subflow").param("arguments"), "")
        self.selector = _Selector("Add")
        self.view.bind_subflow(self.selector)

    def _text(self):
        from gi.repository import Gtk

        def descendants(widget):
            child = widget.get_first_child()
            while child is not None:
                yield child
                yield from descendants(child)
                child = child.get_next_sibling()

        labels = [
            widget for widget in descendants(self.view.docs_expander)
            if isinstance(widget, Gtk.Label)
        ]
        return "\n".join(label.get_text() for label in labels)

    def test_dialog_shows_subflow_description(self):
        self.assertIn("Adds two numbers.", self._text())

    def test_dialog_shows_the_call_tab_profile_and_resolution(self):
        text = self._text()
        self.assertIn("Call tab", text)
        self.assertIn("Separate tab", text)
        self.assertIn("Work", text)
        self.assertIn("1440x900", text)

    def test_dialog_shows_inputs_and_outputs(self):
        text = self._text()
        self.assertIn("Input: a", text)
        self.assertIn("integer", text)
        self.assertIn("First number", text)
        self.assertIn("Outputs", text)
        self.assertIn("sum", text)

    def test_dialog_updates_on_subflow_change(self):
        self.selector.choose("Multiply")
        text = self._text()
        self.assertIn("Multiplies two numbers.", text)
        self.assertNotIn("Adds two numbers.", text)
        self.assertNotIn("Protected", text)
        self.assertIn("product", text)

    def test_missing_subflow_documentation_state(self):
        self.selector.choose("Missing")
        self.assertIn("Subflow is missing", self._text())


if __name__ == "__main__":
    unittest.main()
