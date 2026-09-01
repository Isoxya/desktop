# -*- coding: utf-8 -*-
"""Cache and worker-pool orchestration for variable previews.

Reading a blob and decoding an image can take long enough to freeze the UI, so
thumbnails are decoded on a small worker pool and applied on the main loop.
This module deliberately avoids GTK imports: the caller supplies the loader and
the function that schedules completion on its own thread.  That keeps the
cache and de-duplication logic testable without a display.
"""

import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

MISSING = object()
CACHE_LIMIT = 256
# A decode usually finishes long before this, but cap the waiters so a burst of
# rebuilds during a slow decode cannot grow the list without bound.
MAX_WAITERS = 32

_cache = OrderedDict()
_pending = {}
_executor = None
_executor_lock = threading.Lock()


def _pool():
    """The shared, lazily created pool that decodes previews."""
    global _executor
    with _executor_lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(
                max_workers=2, thread_name_prefix="webstudio-preview")
        return _executor


def store(key, value):
    """Remember one finished preview and evict the oldest entries."""
    _cache[key] = value
    _cache.move_to_end(key)
    while len(_cache) > CACHE_LIMIT:
        _cache.popitem(last=False)


def cached(key, loader):
    """Return a cached preview, loading it once and evicting the oldest."""
    value = _cache.get(key, MISSING)
    if value is not MISSING:
        _cache.move_to_end(key)
        return value
    try:
        value = loader()
    except Exception:
        value = None
    store(key, value)
    return value


def request(key, waiter, loader, schedule, executor=None):
    """Start or join a background load for ``key``.

    Returns the cached value when one exists.  Otherwise returns ``MISSING``
    and calls ``schedule(key, future)`` once the load finishes.  ``schedule``
    is responsible for arranging :func:`finish` on the caller's thread.
    """
    value = _cache.get(key, MISSING)
    if value is not MISSING:
        _cache.move_to_end(key)
        return value
    waiters = _pending.get(key)
    if waiters is not None:
        waiters.append(waiter)
        if len(waiters) > MAX_WAITERS:
            del waiters[0]
        return MISSING
    _pending[key] = [waiter]
    pool = executor if executor is not None else _pool()
    future = pool.submit(loader)
    future.add_done_callback(
        lambda done, name=key: schedule(name, done))
    return MISSING


def finish(key, future):
    """Collect a completed load and return ``(value, waiters)``."""
    try:
        value = future.result()
    except Exception:
        value = None
    waiters = _pending.pop(key, [])
    store(key, value)
    return value, waiters


def clear():
    """Forget every cached and pending preview (used by tests)."""
    _cache.clear()
    _pending.clear()
