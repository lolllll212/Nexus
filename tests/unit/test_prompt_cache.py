"""Prompt-prefix cache tests - pin the PromptCache contract.

Bounded LRU with hit/miss/entry/eviction counters. Callers get fresh lists per
lookup so one request can never mutate another's cached prefix.
"""

from __future__ import annotations

import pytest

from nexus.domain.value_objects.system_prompt import PrefixCacheStats
from nexus.infrastructure.adapters.persistence.inmemory_prompt_cache import (
    InMemoryPromptCache,
)


@pytest.fixture
def cache() -> InMemoryPromptCache:
    return InMemoryPromptCache(max_entries=4)


async def test_get_miss_then_put_then_hit(cache: InMemoryPromptCache) -> None:
    assert await cache.get_prefix("key1") is None  # miss #1

    await cache.put_prefix("key1", ["block A", "block B"])
    blocks = await cache.get_prefix("key1")  # hit #1
    assert blocks == ["block A", "block B"]

    stats = await cache.stats()
    assert stats.misses == 1
    assert stats.hits == 1
    assert stats.entries == 1


async def test_fresh_list_per_lookup(cache: InMemoryPromptCache) -> None:
    await cache.put_prefix("key1", ["block A"])
    blocks1 = await cache.get_prefix("key1")
    blocks2 = await cache.get_prefix("key1")
    assert blocks1 == blocks2
    assert blocks1 is not blocks2  # distinct list objects

    # Mutating one must not affect the other or the cache
    blocks1.append("mutated")
    blocks2_again = await cache.get_prefix("key1")
    assert blocks2_again == ["block A"]


async def test_stats_initial(cache: InMemoryPromptCache) -> None:
    stats = await cache.stats()
    assert stats == PrefixCacheStats(hits=0, misses=0, entries=0, evictions=0)
    assert stats.requests == 0
    assert stats.hit_rate == 0.0


async def test_lru_eviction(cache: InMemoryPromptCache) -> None:
    # max_entries=4
    for i in range(4):
        await cache.put_prefix(f"key{i}", [f"block{i}"])

    # Access key0 to make it recently used
    await cache.get_prefix("key0")

    # Add a 5th entry - key1 (least recently used) should be evicted
    await cache.put_prefix("key4", ["block4"])

    assert await cache.get_prefix("key1") is None
    assert await cache.get_prefix("key0") == ["block0"]
    assert await cache.get_prefix("key4") == ["block4"]

    stats = await cache.stats()
    assert stats.evictions == 1
    assert stats.entries == 4


async def test_put_existing_updates_without_eviction(cache: InMemoryPromptCache) -> None:
    await cache.put_prefix("key1", ["block A"])
    await cache.put_prefix("key1", ["block A", "block B"])  # same key, new value

    blocks = await cache.get_prefix("key1")
    assert blocks == ["block A", "block B"]

    stats = await cache.stats()
    assert stats.entries == 1
    assert stats.evictions == 0


async def test_cache_returns_copy_not_internal(cache: InMemoryPromptCache) -> None:
    await cache.put_prefix("key1", ["block A"])
    blocks = await cache.get_prefix("key1")
    blocks.clear()
    assert await cache.get_prefix("key1") == ["block A"]


async def test_stats_after_eviction(cache: InMemoryPromptCache) -> None:
    for i in range(5):
        await cache.put_prefix(f"key{i}", [f"block{i}"])

    stats = await cache.stats()
    assert stats.entries == 4  # bounded
    assert stats.evictions == 1  # key0 evicted


def test_invalid_max_entries() -> None:
    with pytest.raises(ValueError):
        InMemoryPromptCache(max_entries=0)


async def test_concurrent_access(cache: InMemoryPromptCache) -> None:
    import asyncio

    async def worker(prefix: str) -> None:
        for i in range(10):
            await cache.put_prefix(f"{prefix}-{i}", [f"{prefix}-block{i}"])

    await asyncio.gather(*(worker(f"w{i}") for i in range(5)))
    # Should not crash; entries bounded
    stats = await cache.stats()
    assert stats.entries <= 4
