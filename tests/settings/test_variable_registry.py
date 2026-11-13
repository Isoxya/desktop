# -*- coding: utf-8 -*-
"""Variable registry normalization, validation and filtering."""

import unittest

from isoxya.variables import registry as reg


class VariableOrderTest(unittest.TestCase):
    def test_moving_a_variable_reorders_the_registry_too(self):
        from isoxya.command_engine.handlers.variables import (
            move_variable_above,
        )

        class Target:
            def __init__(self):
                self.variables = {"a": 1, "b": 2, "c": 3}
                self.variable_meta = [
                    reg.Variable("a"), reg.Variable("b"), reg.Variable("c")]
                self.undo = 0
                self.changes = 0

            def edits_locked(self):
                return False

            def push_undo_state(self):
                self.undo += 1

            def command_changed(self, variables=False):
                self.changes += 1

        target = Target()
        move_variable_above(target, r"c\a")
        self.assertEqual(list(target.variables), ["c", "a", "b"])
        self.assertEqual(
            [item.name for item in target.variable_meta], ["c", "a", "b"])
        self.assertEqual((target.undo, target.changes), (1, 1))

    def test_panel_shows_project_order_and_keeps_transients_apart(self):
        import gi

        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        from isoxya.ui.panels.variables import VariablePanelMixin

        class Panel:
            is_running = False
            runtime_snapshot = None
            show_transient_vars = False
            variables = {"b": 2, "a": 1}
            variable_meta = [
                reg.Variable("a"),
                reg.Variable("b"),
                reg.Variable("__value_1", kind=reg.TRANSIENT),
            ]

        panel = Panel()
        self.assertEqual(
            list(VariablePanelMixin._var_source(panel)), ["b", "a"])
        panel.show_transient_vars = True
        self.assertEqual(
            list(VariablePanelMixin._var_source(panel)),
            ["b", "a", "__value_1"])


class RegistryTest(unittest.TestCase):
    def test_existing_variables_become_visible_entries(self):
        registry = reg.from_values({"user": "Alice", "count": 2})
        self.assertEqual(reg.declared_names(registry), ["user", "count"])
        self.assertTrue(all(item.has_initial for item in registry))

    def test_stored_metadata_keeps_hidden_and_workflow_entries(self):
        warnings = []
        registry = reg.normalize([
            {"name": "user", "scope": "workflow", "type": "string"},
            {"name": "__value_1", "hidden": True, "generated": True,
             "type": "list"},
            {"name": "bad.name", "type": "string"},
            {"name": "user", "type": "number"},
        ], {"user": "Alice"}, warnings.append)
        self.assertEqual(len(registry), 2)
        self.assertEqual(reg.transient_names(registry), ["__value_1"])
        self.assertEqual(reg.find(registry, "user").scope, "workflow")
        self.assertTrue(warnings)

    def test_add_rename_and_show(self):
        registry = reg.from_values({})
        variable = reg.add(registry, "score", type="integer")
        self.assertEqual(reg.rename(registry, "score", "total").name, "total")
        self.assertIs(variable, reg.find(registry, "total"))
        hidden = reg.add(registry, "__value_1", hidden=True, generated=True)
        reg.set_transient(registry, "__value_1", False)
        self.assertFalse(hidden.hidden)
        self.assertFalse(hidden.generated)
        self.assertEqual(reg.declared_names(registry), ["total", "__value_1"])


if __name__ == "__main__":
    unittest.main()
