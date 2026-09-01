# -*- coding: utf-8 -*-
"""The preview cache loads once, shares in-flight work, and stays bounded."""

import unittest

from webstudio.ui.editor import previews


class FakeFuture:
    """A future whose result is supplied by the test."""

    def __init__(self):
        self.callbacks = []
        self.value = None
        self.error = None

    def result(self):
        if self.error is not None:
            raise self.error
        return self.value

    def add_done_callback(self, callback):
        self.callbacks.append(callback)

    def complete(self, value=None, error=None):
        self.value = value
        self.error = error
        for callback in self.callbacks:
            callback(self)


class FakeExecutor:
    """Collect submitted loaders instead of running them on a thread."""

    def __init__(self):
        self.tasks = []
        self.futures = []

    def submit(self, loader):
        self.tasks.append(loader)
        future = FakeFuture()
        self.futures.append(future)
        return future


class PreviewCacheTests(unittest.TestCase):
    def setUp(self):
        previews.clear()

    def test_cached_loads_once(self):
        calls = []

        def loader():
            calls.append(1)
            return "value"

        self.assertEqual(previews.cached("key", loader), "value")
        self.assertEqual(previews.cached("key", loader), "value")
        self.assertEqual(calls, [1])

    def test_cached_stores_a_failed_load_as_none(self):
        def boom():
            raise ValueError("cannot decode")

        self.assertIsNone(previews.cached("key", boom))
        self.assertIsNone(previews.cached("key", lambda: "never"))

    def test_cache_evicts_the_oldest_entry(self):
        original_limit = previews.CACHE_LIMIT
        previews.CACHE_LIMIT = 2
        try:
            previews.store("a", 1)
            previews.store("b", 2)
            previews.store("c", 3)
            self.assertNotIn("a", previews._cache)
            self.assertIn("b", previews._cache)
            self.assertIn("c", previews._cache)
        finally:
            previews.CACHE_LIMIT = original_limit

    def test_request_returns_a_cached_value_without_loading(self):
        previews.store("key", "cached")
        executor = FakeExecutor()
        result = previews.request(
            "key", "waiter", lambda: "new", lambda *args: None,
            executor=executor)
        self.assertEqual(result, "cached")
        self.assertEqual(executor.tasks, [])

    def test_request_shares_one_load_between_waiters(self):
        executor = FakeExecutor()
        scheduled = []
        loader = object()

        def schedule(key, future):
            scheduled.append((key, future))

        self.assertIs(
            previews.request("key", "first", loader, schedule,
                             executor=executor),
            previews.MISSING)
        self.assertIs(
            previews.request("key", "second", loader, schedule,
                             executor=executor),
            previews.MISSING)
        self.assertEqual(executor.tasks, [loader])

        executor.futures[0].complete("pixbuf")
        self.assertEqual(len(scheduled), 1)
        key, future = scheduled[0]
        value, waiters = previews.finish(key, future)
        self.assertEqual(value, "pixbuf")
        self.assertEqual(waiters, ["first", "second"])

        # The finished value is cached for the next rebuild.
        self.assertEqual(
            previews.request("key", "third", loader, schedule,
                             executor=executor),
            "pixbuf")

    def test_finish_turns_a_failed_load_into_none(self):
        executor = FakeExecutor()
        previews.request(
            "key", "waiter", object(), lambda *args: None,
            executor=executor)
        executor.futures[0].complete(error=RuntimeError("boom"))
        value, waiters = previews.finish("key", executor.futures[0])
        self.assertIsNone(value)
        self.assertEqual(waiters, ["waiter"])

    def test_pending_waiters_are_capped(self):
        executor = FakeExecutor()
        total = previews.MAX_WAITERS + 5
        for index in range(total):
            previews.request(
                "key", index, object(), lambda *args: None,
                executor=executor)
        waiters = previews._pending["key"]
        self.assertEqual(len(waiters), previews.MAX_WAITERS)
        self.assertEqual(waiters[0], total - previews.MAX_WAITERS)
        self.assertEqual(waiters[-1], total - 1)


if __name__ == "__main__":
    unittest.main()
