"""Redis-backed PromptCache adapter for shared prompt-prefix caching."""

from __future__ import annotations

import json
from typing import Any

from nexus.domain.ports.prompt_cache import PromptCache
from nexus.domain.value_objects.system_prompt import PrefixCacheStats


class RedisPromptCache(PromptCache):
    """Caches rendered prompt-prefix blocks in Redis with shared hit/miss counters."""

    KEY_PREFIX = "nexus:prompt_cache:entry:"
    KEYS_SET = "nexus:prompt_cache:keys"
    STATS_HASH = "nexus:prompt_cache:stats"

    def __init__(
        self,
        redis_url: str = "redis://localhost:6379",
        *,
        ttl_seconds: int = 3600,
        client: Any | None = None,
    ) -> None:
        self._redis_url = redis_url
        self._ttl_seconds = max(60, int(ttl_seconds))
        self._client = client

    async def _redis(self) -> Any:
        if self._client is None:
            import redis.asyncio as aioredis

            self._client = aioredis.from_url(self._redis_url, decode_responses=True)
        return self._client

    async def get_prefix(self, key: str) -> list[str] | None:
        client = await self._redis()
        raw = await client.get(f"{self.KEY_PREFIX}{key}")
        if raw is None:
            await client.hincrby(self.STATS_HASH, "misses", 1)
            return None
        await client.hincrby(self.STATS_HASH, "hits", 1)
        try:
            blocks = json.loads(raw)
            return [str(b) for b in blocks] if isinstance(blocks, list) else None
        except json.JSONDecodeError:
            return None

    async def put_prefix(self, key: str, blocks: list[str]) -> None:
        client = await self._redis()
        await client.set(f"{self.KEY_PREFIX}{key}", json.dumps(list(blocks)), ex=self._ttl_seconds)
        await client.sadd(self.KEYS_SET, key)

    async def stats(self) -> PrefixCacheStats:
        client = await self._redis()
        raw = await client.hgetall(self.STATS_HASH) or {}
        keys = await client.smembers(self.KEYS_SET) or set()
        return PrefixCacheStats(
            hits=int(raw.get("hits", 0)),
            misses=int(raw.get("misses", 0)),
            entries=len(keys),
            evictions=int(raw.get("evictions", 0)),
        )

    async def clear(self) -> None:
        client = await self._redis()
        keys = await client.smembers(self.KEYS_SET) or set()
        for key in list(keys):
            await client.delete(f"{self.KEY_PREFIX}{key}")
        await client.delete(self.KEYS_SET)
