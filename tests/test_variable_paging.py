# -*- coding: utf-8 -*-
"""Paging helpers used when a large list or dictionary is shown."""

import unittest

from webstudio.variables.paging import (
    LARGE_CONTAINER, merge_dict_page, merge_list_page, page_slice,
    should_collapse_container,
)


class PageSliceTests(unittest.TestCase):
    def test_first_page_stops_at_page_size(self):
        page, next_start = page_slice(list(range(10)), 0, 3)
        self.assertEqual(page, [0, 1, 2])
        self.assertEqual(next_start, 3)

    def test_later_page(self):
        page, next_start = page_slice(list(range(10)), 3, 3)
        self.assertEqual(page, [3, 4, 5])
        self.assertEqual(next_start, 6)

    def test_last_page_is_short(self):
        page, next_start = page_slice(list(range(10)), 9, 3)
        self.assertEqual(page, [9])
        self.assertEqual(next_start, 10)

    def test_page_size_zero_returns_everything(self):
        page, next_start = page_slice(list(range(4)), 1, 0)
        self.assertEqual(page, [1, 2, 3])
        self.assertEqual(next_start, 4)

    def test_start_beyond_end_is_clamped(self):
        page, next_start = page_slice(list(range(4)), 99, 3)
        self.assertEqual(page, [])
        self.assertEqual(next_start, 4)

    def test_negative_start_is_clamped(self):
        page, next_start = page_slice(list(range(4)), -5, 2)
        self.assertEqual(page, [0, 1])
        self.assertEqual(next_start, 2)

    def test_works_with_tuples(self):
        page, next_start = page_slice(((1, "a"), (2, "b")), 1, 5)
        self.assertEqual(page, ((2, "b"),))
        self.assertEqual(next_start, 2)


class ShouldCollapseContainerTests(unittest.TestCase):
    def test_non_container_never_collapses(self):
        self.assertFalse(should_collapse_container("text", True))
        self.assertFalse(should_collapse_container(3, True))

    def test_first_render_collapses_a_small_container(self):
        self.assertTrue(should_collapse_container([1, 2], True))

    def test_large_container_collapses_later(self):
        value = list(range(LARGE_CONTAINER))
        self.assertTrue(should_collapse_container(value, False))

    def test_small_container_stays_open_later(self):
        value = list(range(LARGE_CONTAINER - 1))
        self.assertFalse(should_collapse_container(value, False))

    def test_empty_dictionary_is_a_container(self):
        self.assertTrue(should_collapse_container({}, True))

    def test_threshold_can_be_overridden(self):
        self.assertTrue(should_collapse_container([1, 2], False, 2))
        self.assertFalse(should_collapse_container([1], False, 2))


class MergeListPageTests(unittest.TestCase):
    def test_unloaded_items_are_kept_after_loaded_ones(self):
        self.assertEqual(
            merge_list_page(["edited"], [1, 2]), ["edited", 1, 2])

    def test_inputs_are_not_mutated(self):
        parsed = ["a"]
        unloaded = ["b"]
        merge_list_page(parsed, unloaded)
        self.assertEqual(parsed, ["a"])
        self.assertEqual(unloaded, ["b"])

    def test_empty_unloaded_page(self):
        self.assertEqual(merge_list_page(["a"], []), ["a"])


class MergeDictPageTests(unittest.TestCase):
    def test_unloaded_pairs_are_kept(self):
        self.assertEqual(
            merge_dict_page({"a": 1}, [("b", 2)]), {"a": 1, "b": 2})

    def test_loaded_row_wins_on_collision(self):
        self.assertEqual(
            merge_dict_page({"a": "new"}, [("a", "old")]), {"a": "new"})

    def test_non_string_unloaded_keys_are_stringified(self):
        self.assertEqual(merge_dict_page({}, [(3, "three")]), {"3": "three"})

    def test_inputs_are_not_mutated(self):
        parsed = {"a": 1}
        unloaded = [("b", 2)]
        merge_dict_page(parsed, unloaded)
        self.assertEqual(parsed, {"a": 1})
        self.assertEqual(unloaded, [("b", 2)])


if __name__ == "__main__":
    unittest.main()
