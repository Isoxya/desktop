# -*- coding: utf-8 -*-
"""The command-history console keeps only its newest entries."""

import unittest

from webstudio.app.command_history import (
    MAX_COMMAND_HISTORY, MAX_UNDO_BYTES, MAX_UNDO_STATES, UNDO_SIZE_KEY,
    batch_undo_needed, estimate_state_size, trim_command_history,
    trim_undo_stack,
)


class BatchUndoTests(unittest.TestCase):
    def test_outside_a_batch_every_command_keeps_its_step(self):
        self.assertTrue(batch_undo_needed(0, False))
        self.assertTrue(batch_undo_needed(0, True))

    def test_only_the_first_command_in_a_batch_pushes(self):
        self.assertTrue(batch_undo_needed(1, False))
        self.assertFalse(batch_undo_needed(1, True))
        self.assertFalse(batch_undo_needed(2, True))


class CommandHistoryTests(unittest.TestCase):
    def test_short_history_is_unchanged(self):
        entries = [{"id": 1}, {"id": 2}]
        self.assertEqual(trim_command_history(entries, 10), 0)
        self.assertEqual(entries, [{"id": 1}, {"id": 2}])

    def test_oldest_entries_are_trimmed_at_the_cap(self):
        entries = [{"id": index} for index in range(MAX_COMMAND_HISTORY + 3)]
        removed = trim_command_history(entries)
        self.assertEqual(removed, 3)
        self.assertEqual(len(entries), MAX_COMMAND_HISTORY)
        self.assertEqual(entries[0], {"id": 3})
        self.assertEqual(entries[-1], {"id": MAX_COMMAND_HISTORY + 2})

    def test_a_zero_limit_removes_everything(self):
        entries = [{"id": 1}, {"id": 2}]
        self.assertEqual(trim_command_history(entries, 0), 2)
        self.assertEqual(entries, [])

    def test_non_list_values_are_ignored(self):
        self.assertEqual(trim_command_history(None), 0)

    def test_undo_stack_keeps_the_newest_states(self):
        states = [{"id": index} for index in range(MAX_UNDO_STATES + 4)]
        removed = trim_undo_stack(states)
        self.assertEqual(removed, 4)
        self.assertEqual(len(states), MAX_UNDO_STATES)
        self.assertEqual(states[0], {"id": 4})
        self.assertEqual(states[-1], {"id": MAX_UNDO_STATES + 3})

    def test_undo_stack_under_the_cap_is_unchanged(self):
        states = [{"id": 1}]
        self.assertEqual(trim_undo_stack(states), 0)
        self.assertEqual(states, [{"id": 1}])

    def test_undo_memory_budget_drops_the_oldest_states(self):
        states = [
            {"id": index, UNDO_SIZE_KEY: 100}
            for index in range(5)
        ]
        removed = trim_undo_stack(states, limit=50, max_bytes=250)
        self.assertEqual(removed, 3)
        self.assertEqual([state["id"] for state in states], [3, 4])

    def test_undo_memory_budget_keeps_the_newest_state(self):
        states = [{"id": 1, UNDO_SIZE_KEY: MAX_UNDO_BYTES + 1}]
        removed = trim_undo_stack(states, max_bytes=MAX_UNDO_BYTES)
        self.assertEqual(removed, 0)
        self.assertEqual(states, [{"id": 1, UNDO_SIZE_KEY: MAX_UNDO_BYTES + 1}])

    def test_undo_size_estimate_walks_nested_values(self):
        small = estimate_state_size({"value": 1})
        large = estimate_state_size({
            "actions": [{"id": str(index), "children": []} for index in range(50)],
            "variables": {"name": "x" * 1000},
        })
        self.assertGreater(large, small + 1000)

    def test_undo_size_estimate_counts_shared_subtrees_once(self):
        shared = [{"name": str(index)} for index in range(50)]
        shared_state = {"a": shared, "b": shared}
        copied_state = {"a": list(shared), "b": list(shared)}
        self.assertLess(
            estimate_state_size(shared_state),
            estimate_state_size(copied_state))

    def test_undo_size_estimate_walks_container_subclasses(self):
        from webstudio.variables.containers import VariableList

        value = VariableList([{"name": "x" * 1000}])
        as_variable_list = estimate_state_size({"value": value})
        as_plain_list = estimate_state_size({"value": list(value)})
        # The subclass carries its own instance dict, so allow a small delta,
        # but it must still walk the items instead of counting one scalar.
        self.assertGreaterEqual(as_variable_list, as_plain_list)
        self.assertLess(as_variable_list, as_plain_list + 100)
        self.assertGreater(as_variable_list, 1000)


if __name__ == "__main__":
    unittest.main()
