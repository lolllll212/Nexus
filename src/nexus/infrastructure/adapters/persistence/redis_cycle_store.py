"""Redis-backed CycleStore adapter for multi-replica autonomous cycle idempotency."""

from __future__ import annotations

import json
from typing import Any

from nexus.domain.entities.goal import CycleRecord
from nexus.domain.ports.cycle_store import CycleStorePort


class RedisCycleStore(CycleStorePort):
    """Stores autonomous cycle timestamps and idempotency keys in Redis."""

    KEY_PREFIX = "nexus:cycle:key:"
    LAST_HASH = "nexus:cycle:last_completed"

    def __init__(
        self,
        redis_url: str = "redis://localhost:6379",
        *,
        key_ttl_seconds: int = 7 * 86400,
        client: Any | None = None,
    ) -> None:
        self._redis_url = redis_url
        self._key_ttl_seconds = max(60, int(key_ttl_seconds))
        self._client = client

    async def _redis(self) -> Any:
        if self._client is None:
            import redis.asyncio as aioredis

            self._client = aioredis.from_url(self._redis_url, decode_responses=True)
        return self._client

    async def get_last_completed(self, source: str) -> float | None:
        client = await self._redis()
        raw = await client.hget(self.LAST_HASH, source)
        if raw is None:
            return None
        try:
            return float(raw)
        except (TypeError, ValueError):
            return None

    async def exists(self, idempotency_key: str) -> bool:
        client = await self._redis()
        raw = await client.get(f"{self.KEY_PREFIX}{idempotency_key}")
        return raw is not None

    async def record(self, record: CycleRecord) -> None:
        client = await self._redis()
        payload = json.dumps(
            {
                "source": record.source,
                "period_start": record.period_start,
                "period_end": record.period_end,
                "goals_created": record.goals_created,
                "idempotency_key": record.idempotency_key,
            }
        )
        await client.set(
            f"{self.KEY_PREFIX}{record.idempotency_key}",
            payload,
            ex=self._key_ttl_seconds,
        )
        await client.hset(self.LAST_HASH, record.source, str(record.period_end))
