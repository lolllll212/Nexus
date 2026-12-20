"""In-memory prompt-prefix cache (bounded LRU).

The cache stores the rendered blocks of a stable prompt prefix. Callers get a
fresh list per lookup, so a request can never mutate another request's prefix.
"""

from __future__ import annotations

from collections import OrderedDict
from threading import Lock

from nexus.domain.ports.prompt_cache import PromptCache
from nexus.domain.value_objects.system_prompt import PrefixCacheStats


class InMemoryPromptCache(PromptCache):
    """LRU cache of rendered prefix blocks with hit/miss counters."""

    def __init__(self, max_entries: int = 256) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be at least 1")
        self._max_entries = max_entries
        self._lock = Lock()
        self._entries: OrderedDict[str, list[str]] = OrderedDict()
        self._hits = 0
        self._misses = 0
        self._evictions = 0

    async def get_prefix(self, key: str) -> list[str] | None:
        with self._lock:
            blocks = self._entries.get(key)
            if blocks is None:
                self._misses += 1
                return None
            self._hits += 1
            self._entries.move_to_end(key)
            return list(blocks)

    async def put_prefix(self, key: str, blocks: list[str]) -> None:
        with self._lock:
            self._entries[key] = list(blocks)
            self._entries.move_to_end(key)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)
                self._evictions += 1

    async def stats(self) -> PrefixCacheStats:
        with self._lock:
            return PrefixCacheStats(
                hits=self._hits,
                misses=self._misses,
                entries=len(self._entries),
                evictions=self._evictions,
            )

    async def clear(self) -> None:
        with self._lock:
            self._entries.clear()
