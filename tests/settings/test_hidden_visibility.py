# -*- coding: utf-8 -*-
"""Hidden values stay out of boundaries and back in with the toggle."""

import os
import tempfile
import unittest

from isoxya.projects.core.persistence.project_file import (
    load_app_state, save_app_state,
)
from isoxya.settings.defaults import DEFAULT_PROJECT_CONFIG
from isoxya.variables import registry as reg


class HiddenVisibilityTest(unittest.TestCase):
    def test_transient_names_are_filtered_from_saved_boundaries(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "hidden.isy")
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
        self.assertEqual(reg.declared_names(registry), ["user"])
        self.assertEqual(reg.transient_names(registry), ["__value_1"])
        reg.set_transient(registry, "__value_1", False)
        self.assertEqual(len(reg.declared_names(registry)), 2)


if __name__ == "__main__":
    unittest.main()
