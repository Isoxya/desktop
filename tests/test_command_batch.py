# -*- coding: utf-8 -*-
"""Command batches defer one target refresh and still end on failure."""

import unittest

from webstudio.command_engine.batch import command_batch


class BatchTarget:
    def __init__(self):
        self.events = []

    def begin_command_batch(self):
        self.events.append("begin")

    def end_command_batch(self):
        self.events.append("end")


class PlainTarget:
    pass


class CommandBatchTests(unittest.TestCase):
    def test_batch_calls_begin_and_end_once(self):
        target = BatchTarget()
        with command_batch(target):
            target.events.append("command")
        self.assertEqual(target.events, ["begin", "command", "end"])

    def test_nested_batches_still_end_on_the_way_out(self):
        target = BatchTarget()
        with command_batch(target):
            with command_batch(target):
                target.events.append("command")
        self.assertEqual(
            target.events, ["begin", "begin", "command", "end", "end"])

    def test_batch_ends_after_an_exception(self):
        target = BatchTarget()
        with self.assertRaises(RuntimeError):
            with command_batch(target):
                raise RuntimeError("failed command")
        self.assertEqual(target.events, ["begin", "end"])

    def test_targets_without_batch_support_are_untouched(self):
        target = PlainTarget()
        with command_batch(target):
            pass


if __name__ == "__main__":
    unittest.main()
