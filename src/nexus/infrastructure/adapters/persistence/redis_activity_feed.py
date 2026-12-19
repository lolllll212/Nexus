"""Redis-backed ActivityFeed adapter for multi-replica dashboards."""

from __future__ import annotations

import json
from typing import Any

from nexus.domain.ports.activity_feed import ActivityFeed


class RedisActivityFeed(ActivityFeed):
    """Bounded per-kind recent-activity log backed by Redis lists."""

    KEY_PREFIX = "nexus:activity:"

    def __init__(
        self,
        redis_url: str = "redis://localhost:6379",
        *,
        maxlen: int = 200,
        client: Any | None = None,
    ) -> None:
        self._redis_url = redis_url
        self._maxlen = max(1, int(maxlen))
        self._client = client

    def _redis(self) -> Any:
        if self._client is None:
            import redis

            self._client = redis.from_url(self._redis_url, decode_responses=True)
        return self._client

    def _key(self, kind: str) -> str:
        return f"{self.KEY_PREFIX}{kind}"

    def record(self, kind: str, payload: dict[str, Any]) -> None:
        client = self._redis()
        key = self._key(kind)
        client.lpush(key, json.dumps(payload, default=str))
        client.ltrim(key, 0, self._maxlen - 1)

    def recent(self, kind: str, limit: int = 50) -> list[dict[str, Any]]:
        if limit <= 0:
            return []
        client = self._redis()
        raw_items = client.lrange(self._key(kind), 0, limit - 1)
        out: list[dict[str, Any]] = []
        for raw in raw_items:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    out.append(parsed)
            except (TypeError, json.JSONDecodeError):
                continue
        return out
