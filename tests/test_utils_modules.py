# -*- coding: utf-8 -*-
"""The small utils modules keep the behavior the old helpers module had."""

import os
import tempfile
import unittest
from pathlib import Path

from webstudio.utils.files import atomic_copy_file, atomic_write_text
from webstudio.utils.paths import folder_entries, folder_entry
from webstudio.utils.text import natural_sort_key
from webstudio.variables.tree import walk_path


class TextTest(unittest.TestCase):
    def test_natural_order_numbers_compare_as_numbers(self):
        names = ["10", "2", "1", "b", "a2", "a"]
        self.assertEqual(sorted(names, key=natural_sort_key),
                         ["1", "2", "10", "a", "a2", "b"])


class PathsTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name)
        for name in ("10.txt", "2.txt", "1.txt"):
            (root / name).write_text(name, encoding="utf-8")
        self.root = str(root)

    def test_folder_entries_use_natural_order(self):
        self.assertEqual(
            [os.path.basename(path) for path in folder_entries(self.root)],
            ["1.txt", "2.txt", "10.txt"])

    def test_folder_entry_indexes_that_order(self):
        self.assertTrue(folder_entry(self.root, 1).endswith("2.txt"))

    def test_walk_path_follows_dictionaries_and_lists(self):
        self.assertEqual(walk_path({"a": [{"b": 1}]}, ["a", 0, "b"]), 1)
        with self.assertRaises(TypeError):
            walk_path(self.root, [2])


class FilesTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)

    def test_atomic_write_and_copy(self):
        first = os.path.join(self.directory.name, "one.txt")
        second = os.path.join(self.directory.name, "two.txt")
        atomic_write_text(first, "hello")
        atomic_copy_file(first, second)
        self.assertEqual(Path(first).read_text(encoding="utf-8"), "hello")
        self.assertEqual(Path(second).read_text(encoding="utf-8"), "hello")

    def test_atomic_copy_accepts_a_read_only_source(self):
        first = os.path.join(self.directory.name, "one.txt")
        second = os.path.join(self.directory.name, "two.txt")
        atomic_write_text(first, "hello")
        os.chmod(first, 0o444)
        atomic_copy_file(first, second)
        self.assertEqual(Path(second).read_text(encoding="utf-8"), "hello")
        self.assertEqual(os.stat(second).st_mode & 0o777, 0o444)


if __name__ == "__main__":
    unittest.main()
