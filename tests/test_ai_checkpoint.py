# -*- coding: utf-8 -*-
"""AI checkpoint policy keeps streamed saves off the UI thread."""

import unittest

from webstudio.ai.checkpoint import (
    CHECKPOINT_INTERVAL_SECONDS, checkpoint_due, checkpoint_mode,
)


class CheckpointPolicyTest(unittest.TestCase):
    def test_streaming_checkpoints_are_throttled(self):
        self.assertFalse(checkpoint_due(False, 10.0, 9.5))
        self.assertTrue(checkpoint_due(False, 10.0, 10.0 - 1.0))
        self.assertTrue(checkpoint_due(False, 10.0, 0.0))

    def test_forced_checkpoints_always_run(self):
        self.assertTrue(checkpoint_due(True, 10.0, 9.999))
        self.assertTrue(checkpoint_due(True, 0.0, 0.0))

    def test_bad_clock_values_still_checkpoint(self):
        self.assertTrue(checkpoint_due(False, None, 1.0))
        self.assertTrue(checkpoint_due(False, 1.0, None))

    def test_close_checkpoint_is_synchronous(self):
        self.assertEqual(
            checkpoint_mode(True, True, True, True), "sync")
        self.assertEqual(
            checkpoint_mode(False, True, True, True), "sync")

    def test_forced_checkpoint_uses_the_save_worker(self):
        self.assertEqual(
            checkpoint_mode(True, False, True, True), "background")
        self.assertEqual(
            checkpoint_mode(True, False, True, False), "sync")

    def test_streaming_checkpoint_uses_the_debounce(self):
        self.assertEqual(
            checkpoint_mode(False, False, True, True), "debounced")
        self.assertEqual(
            checkpoint_mode(False, False, False, True), "sync")

    def test_interval_is_one_second(self):
        self.assertEqual(CHECKPOINT_INTERVAL_SECONDS, 1.0)


if __name__ == "__main__":
    unittest.main()
