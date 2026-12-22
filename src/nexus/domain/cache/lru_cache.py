"""Thread-safe LRU Cache with O(1) get/put operations (pure domain)."""

from __future__ import annotations

import threading
from collections import OrderedDict
from typing import Any


class ThreadSafeLRUCache:
    """A thread-safe Least Recently Used (LRU) cache with O(1) get and put.

    Args:
        capacity: Maximum number of items the cache can hold. Must be > 0.
    """

    def __init__(self, capacity: int = 128) -> None:
        if capacity <= 0:
            raise ValueError("capacity must be a positive integer")
        self._capacity = capacity
        self._cache: OrderedDict[str, Any] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str) -> Any | None:
        """Retrieve the value for *key* and mark it as recently used.

        Returns ``None`` if the key is not present.
        """
        with self._lock:
            if key not in self._cache:
                return None
            # Move to end (most recently used)
            self._cache.move_to_end(key)
            return self._cache[key]

    def put(self, key: str, value: Any) -> None:
        """Insert or update the value for *key*, marking it as recently used.

        If the cache is at capacity, the least recently used item is evicted.
        """
        with self._lock:
            if key in self._cache:
                # Update value and move to end
                self._cache.move_to_end(key)
                self._cache[key] = value
            else:
                self._cache[key] = value
                if len(self._cache) > self._capacity:
                    # Pop the first (least recently used) item
                    self._cache.popitem(last=False)
