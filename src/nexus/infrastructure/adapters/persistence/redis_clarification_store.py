"""Redis-backed ClarificationStore adapter for multi-replica deployments.

Stores answers in an expiring key and broadcasts readiness over Redis Pub/Sub
so a clarification answer posted to any API replica wakes the waiting ReAct
loop on whichever replica holds the active request.
"""

from __future__ import annotations

import asyncio
from typing import Any

from nexus.domain.ports.clarification import ClarificationStore


class RedisClarificationStore(ClarificationStore):
    """Cross-replica clarification rendezvous backed by Redis."""

    KEY_PREFIX = "nexus:clarification:answer:"
    CHANNEL_PREFIX = "nexus:clarification:wake:"

    def __init__(
        self,
        redis_url: str = "redis://localhost:6379",
        *,
        answer_ttl_seconds: int = 600,
        poll_interval_seconds: float = 0.2,
        client: Any | None = None,
    ) -> None:
        self._redis_url = redis_url
        self._answer_ttl_seconds = max(30, int(answer_ttl_seconds))
        self._poll_interval_seconds = max(0.05, float(poll_interval_seconds))
        self._client = client

    async def _redis(self) -> Any:
        if self._client is None:
            import redis.asyncio as aioredis

            self._client = aioredis.from_url(self._redis_url, decode_responses=True)
        return self._client

    def _answer_key(self, key: str) -> str:
        return f"{self.KEY_PREFIX}{key}"

    def _channel(self, key: str) -> str:
        return f"{self.CHANNEL_PREFIX}{key}"

    async def submit_answer(self, key: str, answer: str) -> None:
        client = await self._redis()
        await client.set(self._answer_key(key), answer, ex=self._answer_ttl_seconds)
        publish = getattr(client, "publish", None)
        if callable(publish):
            await publish(self._channel(key), "ready")

    async def wait_for_answer(self, key: str, timeout: float = 300.0) -> str:
        client = await self._redis()
        answer_key = self._answer_key(key)
        deadline = asyncio.get_running_loop().time() + timeout

        # Check immediately in case submit_answer arrived before we parked.
        existing = await client.get(answer_key)
        if existing is not None:
            await client.delete(answer_key)
            return str(existing)

        pubsub_factory = getattr(client, "pubsub", None)
        if callable(pubsub_factory):
            pubsub = pubsub_factory()
            channel = self._channel(key)
            try:
                await pubsub.subscribe(channel)
                # Re-check after subscribe to eliminate the subscribe race.
                existing = await client.get(answer_key)
                if existing is not None:
                    await client.delete(answer_key)
                    return str(existing)
                while True:
                    remaining = deadline - asyncio.get_running_loop().time()
                    if remaining <= 0:
                        return "[TIMEOUT] User did not respond in time"
                    msg = await pubsub.get_message(
                        ignore_subscribe_messages=True,
                        timeout=min(remaining, self._poll_interval_seconds),
                    )
                    if msg is not None:
                        value = await client.get(answer_key)
                        if value is not None:
                            await client.delete(answer_key)
                            return str(value)
                    value = await client.get(answer_key)
                    if value is not None:
                        await client.delete(answer_key)
                        return str(value)
            finally:
                try:
                    await pubsub.unsubscribe(channel)
                    await pubsub.close()
                except Exception:
                    pass

        # Polling fallback for minimal Redis fakes without pub/sub support.
        while True:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                return "[TIMEOUT] User did not respond in time"
            await asyncio.sleep(min(remaining, self._poll_interval_seconds))
            value = await client.get(answer_key)
            if value is not None:
                await client.delete(answer_key)
                return str(value)
