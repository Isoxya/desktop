# -*- coding: utf-8 -*-
"""The command-history console keeps only its newest entries."""

import unittest

from webstudio.app.command_history import (
    MAX_COMMAND_HISTORY, MAX_UNDO_STATES, trim_command_history,
    trim_undo_stack,
)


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


if __name__ == "__main__":
    unittest.main()
