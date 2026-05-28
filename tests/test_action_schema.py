# -*- coding: utf-8 -*-
"""The action surface must not drift while the catalog is split apart."""

import json
import unittest

from tests.schema_snapshot import build_schema_snapshot
from tests.support import SNAPSHOTS
from webstudio.actions.constants import ACTION_NAME_ALIASES
from webstudio.actions.registry import (
    ACTION_CATALOG, ACTION_SCHEMA, ACTION_SPECS, BLOCK_ACTIONS,
    SINGLE_ELEMENT_ACTIONS, check_schema,
)


class ActionSchemaSnapshotTest(unittest.TestCase):
    def test_schema_matches_recorded_snapshot(self):
        expected = json.loads(
            (SNAPSHOTS / "action_schema.json").read_text(encoding="utf-8"))
        self.assertEqual(build_schema_snapshot(), expected)

    def test_schema_is_self_consistent(self):
        self.assertEqual(check_schema(), [])

    def test_one_spec_per_catalog_name(self):
        catalog_names = [
            name for entries in ACTION_CATALOG.values() for name, _ in entries]
        self.assertEqual(len(catalog_names), len(set(catalog_names)))
        self.assertEqual(catalog_names, [spec.name for spec in ACTION_SPECS])

    def test_groups_and_blocks_come_from_the_specs(self):
        for group, entries in ACTION_CATALOG.items():
            for name, _summary in entries:
                self.assertEqual(ACTION_SCHEMA[name].group, group)
        self.assertEqual(
            BLOCK_ACTIONS,
            [spec.name for spec in ACTION_SPECS if spec.is_block])
        for name in SINGLE_ELEMENT_ACTIONS:
            self.assertIn(name, ACTION_SCHEMA)
            self.assertFalse(ACTION_SCHEMA[name].is_block)

    def test_aliases_point_at_real_actions(self):
        for old, new in ACTION_NAME_ALIASES.items():
            self.assertIn(new, ACTION_SCHEMA)
            self.assertNotIn(old, ACTION_SCHEMA)


if __name__ == "__main__":
    unittest.main()
