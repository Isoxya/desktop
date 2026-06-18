# -*- coding: utf-8 -*-
"""Every catalog action must resolve to exactly one registered handler."""

import unittest

from webstudio.actions.registry import (
    ACTION_CATALOG, ORDER, get_definition,
)
from webstudio.command_palette.sources.actions import action_name_entries

LEGACY_RUNTIME_ACTIONS = (
    "Get_List_Item_by_Index",
    "Update_List_Item_by_Index",
    "Get_Dictionary_Item",
    "Update_Dictionary_Item",
)


class DispatchCoverageTest(unittest.TestCase):
    def test_every_catalog_action_has_one_run_handler(self):
        names = [name for entries in ACTION_CATALOG.values()
                 for name, _summary in entries]
        missing = [name for name in names
                   if get_definition(name) is None
                   or get_definition(name).run is None]
        self.assertEqual(missing, [])

    def test_new_logic_actions_reach_the_palette(self):
        names = {name for name, _detail, _insert
                 in action_name_entries("")}
        for name in ("Else_If", "Continue", "For_Each",
                     "Assert_Value", "Evaluate_Expression"):
            self.assertIn(name, names)

    def test_legacy_actions_keep_running_without_being_catalogued(self):
        catalogued = {name for entries in ACTION_CATALOG.values()
                      for name, _summary in entries}
        for name in LEGACY_RUNTIME_ACTIONS:
            definition = get_definition(name)
            self.assertIsNotNone(definition, name)
            self.assertIsNotNone(definition.run, name)
            self.assertTrue(definition.legacy, name)
            self.assertNotIn(name, catalogued)

    def test_registry_order_is_the_editor_order(self):
        names = [name for entries in ACTION_CATALOG.values()
                 for name, _summary in entries]
        self.assertEqual(names, list(ORDER))


if __name__ == "__main__":
    unittest.main()
