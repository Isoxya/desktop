# -*- coding: utf-8 -*-
"""Hidden values stay out of boundaries and back in with the toggle."""

import os
import tempfile
import unittest

from webstudio.project.persistence.project_file import (
    load_app_state, save_app_state,
)
from webstudio.settings.defaults import DEFAULT_PROJECT_CONFIG
from webstudio.variables import registry as reg


class HiddenVisibilityTest(unittest.TestCase):
    def test_hidden_names_are_filtered_from_saved_boundaries(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "hidden.webstudio")
            meta = [
                reg.Variable("user").to_storage(),
                reg.Variable("__value_1", hidden=True,
                             generated=True).to_storage(),
            ]
            self.assertTrue(save_app_state(
                path, [], {"user": "Alice"}, DEFAULT_PROJECT_CONFIG,
                project_inputs=[{"name": "user"}, {"name": "__value_1"}],
                project_outputs=[{"name": "user"}, {"name": "__value_1"}],
                subflow_inputs=["__value_1", "user"],
                variable_meta=meta))
            loaded = load_app_state(
                path, {}, DEFAULT_PROJECT_CONFIG,
                include_project=True, include_subflow_inputs=True)
            self.assertEqual(len(loaded[5]), 1)
            self.assertEqual(loaded[6][0], "user")
            self.assertEqual(loaded[7], ["user"])

    def test_registry_can_show_or_hide(self):
        registry = [reg.Variable("user"),
                    reg.Variable("__value_1", hidden=True)]
        self.assertEqual(reg.visible_names(registry), ["user"])
        self.assertEqual(reg.hidden_names(registry), ["__value_1"])
        reg.set_hidden(registry, "__value_1", False)
        self.assertEqual(len(reg.visible_names(registry)), 2)


if __name__ == "__main__":
    unittest.main()
