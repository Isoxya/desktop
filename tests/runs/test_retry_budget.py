# -*- coding: utf-8 -*-
"""The whole-run retry count and time window."""

import unittest

from isoxya.runs.retry import RetryBudget, retry_budget


class RetryBudgetTest(unittest.TestCase):
    def test_the_factory_reads_the_project_settings(self):
        budget = retry_budget({
            "failure_max_retries": 3,
            "failure_retry_window": 30,
        })
        self.assertEqual(budget.max_retries, 3)
        self.assertEqual(budget.window_seconds, 30)

    def test_the_factory_defaults_to_the_current_behavior(self):
        budget = retry_budget(None)
        self.assertEqual(budget.max_retries, 1)
        self.assertEqual(budget.window_seconds, 0)

    def test_the_default_budget_allows_one_retry(self):
        budget = RetryBudget(1, 0)
        self.assertTrue(budget.allow())
        budget.consume()
        self.assertFalse(budget.allow())

    def test_a_configured_count_allows_exactly_that_many_retries(self):
        budget = RetryBudget(3, 0)
        for _ in range(3):
            self.assertTrue(budget.allow())
            budget.consume()
        self.assertFalse(budget.allow())

    def test_a_zero_count_means_unlimited_retries(self):
        budget = RetryBudget(0, 0)
        for _ in range(1000):
            self.assertTrue(budget.allow())
            budget.consume()

    def test_a_zero_count_still_obeys_the_window(self):
        now = [100.0]
        budget = RetryBudget(0, 10, clock=lambda: now[0])
        self.assertTrue(budget.allow())
        budget.consume()
        now[0] = 110.0
        self.assertFalse(budget.allow())

    def test_a_zero_window_means_count_only(self):
        now = [0.0]
        budget = RetryBudget(2, 0, clock=lambda: now[0])
        now[0] = 10**9
        self.assertTrue(budget.allow())
        budget.consume()
        now[0] += 10**9
        self.assertTrue(budget.allow())

    def test_the_window_starts_at_the_first_failure(self):
        now = [100.0]
        budget = RetryBudget(5, 10, clock=lambda: now[0])
        # Before a failure there is no window to expire.
        now[0] = 1000.0
        self.assertTrue(budget.allow())
        budget.consume()
        now[0] = 1009.9
        self.assertTrue(budget.allow())
        now[0] = 1010.0
        self.assertFalse(budget.allow())

    def test_the_window_stops_retries_even_when_count_remains(self):
        now = [0.0]
        budget = RetryBudget(10, 5, clock=lambda: now[0])
        budget.consume()
        now[0] = 4
        self.assertTrue(budget.allow())
        budget.consume()
        now[0] = 5
        self.assertFalse(budget.allow())
        self.assertEqual(budget.used, 2)


if __name__ == "__main__":
    unittest.main()
