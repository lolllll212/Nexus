"""Redis-backed state/action Q-value store."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

from nexus.domain.ports.cognition import ActionPolicyStore


class RedisActionPolicyStore(ActionPolicyStore):
    """Persist Q-values in Redis hashes, shared by API and worker processes."""

    def __init__(self, redis_url: str = "redis://localhost:6379", client: Any | None = None) -> None:
        self._redis_url = redis_url
        self._client = client

    async def _redis(self):
        if self._client is None:
            import redis.asyncio as aioredis

            self._client = aioredis.from_url(self._redis_url, decode_responses=True)
        return self._client

    @staticmethod
    def _key(state_key: str) -> str:
        return f"nexus:action-policy:{state_key}"

    async def get_value(self, state_key: str, action_id: str) -> float:
        redis = await self._redis()
        value = await redis.hget(self._key(state_key), action_id)
        return float(value) if value is not None else 0.0

    async def set_value(self, state_key: str, action_id: str, value: float) -> None:
        redis = await self._redis()
        await redis.hset(self._key(state_key), action_id, json.dumps(float(value)))

    async def get_state(self, state_key: str) -> dict[str, float]:
        redis = await self._redis()
        values = await redis.hgetall(self._key(state_key))
        return {action_id: float(value) for action_id, value in values.items()}

    async def reset(self, state_key: str) -> None:
        redis = await self._redis()
        await redis.delete(self._key(state_key))

    # ------------------------------------------------------------------ #
    #  RL outcome tracing
    # ------------------------------------------------------------------ #

    async def record_outcome(
        self,
        state_key: str,
        action_id: str,
        reward: float,
        *,
        succeeded: bool,
        occurred_at: datetime | None = None,
        context: dict[str, Any] | None = None,
    ) -> None:
        redis = await self._redis()
        entry = {
            "state_key": state_key,
            "action_id": action_id,
            "reward": float(reward),
            "succeeded": bool(succeeded),
            "occurred_at": (occurred_at or datetime.now(UTC)).isoformat(),
            "context": context or {},
        }
        await redis.rpush("nexus:action-policy:outcomes", json.dumps(entry))
        # Bound the outcome stream.
        await redis.ltrim("nexus:action-policy:outcomes", 0, 199999)

    async def _outcomes_in_window(
        self,
        *,
        window_hours: int = 48,
        from_timestamp: datetime | None = None,
        to_timestamp: datetime | None = None,
    ) -> list[dict[str, Any]]:
        redis = await self._redis()
        raw = await redis.lrange("nexus:action-policy:outcomes", 0, -1)
        now = datetime.now(UTC)
        if from_timestamp is None:
            from_timestamp = now - timedelta(hours=window_hours)
        if to_timestamp is None:
            to_timestamp = now
        outcomes: list[dict[str, Any]] = []
        for item in raw:
            try:
                entry = json.loads(item)
            except Exception:
                continue
            try:
                ts = datetime.fromisoformat(entry["occurred_at"])
            except Exception:
                continue
            if from_timestamp <= ts <= to_timestamp:
                outcomes.append(entry)
        return outcomes

    async def improvement_metrics(
        self,
        *,
        window_hours: int = 48,
        from_timestamp: datetime | None = None,
        to_timestamp: datetime | None = None,
    ) -> dict[str, Any]:
        outcomes = await self._outcomes_in_window(
            window_hours=window_hours,
            from_timestamp=from_timestamp,
            to_timestamp=to_timestamp,
        )
        total = len(outcomes)
        if total == 0:
            return {
                "window_hours": window_hours,
                "total_outcomes": 0,
                "success_rate": 0.0,
                "avg_reward": 0.0,
                "improvement_score": 0.0,
                "stage": "cold_start",
                "from_timestamp": None,
                "to_timestamp": None,
            }
        succeeded = sum(1 for o in outcomes if o.get("succeeded"))
        success_rate = succeeded / total
        avg_reward = sum(float(o.get("reward", 0)) for o in outcomes) / total
        return {
            "window_hours": window_hours,
            "total_outcomes": total,
            "success_rate": round(success_rate, 4),
            "avg_reward": round(avg_reward, 4),
            "weighted_success_rate": round(success_rate, 4),
            "weighted_avg_reward": round(avg_reward, 4),
            "improvement_score": round(success_rate * 100, 2),
            "stage": (
                "cold_start"
                if success_rate < 0.33
                else "learning"
                if success_rate < 0.66
                else "advancing"
                if success_rate < 0.85
                else "advanced"
            ),
            "from_timestamp": from_timestamp.isoformat() if from_timestamp else None,
            "to_timestamp": to_timestamp.isoformat() if to_timestamp else None,
        }

    async def recent_outcomes(
        self,
        *,
        window_hours: int = 48,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        outcomes = await self._outcomes_in_window(window_hours=window_hours)
        outcomes.sort(key=lambda o: o.get("occurred_at", ""), reverse=True)
        trimmed = []
        for o in outcomes[:limit]:
            trimmed.append(
                {
                    "state_key": o.get("state_key", ""),
                    "action_id": o.get("action_id", ""),
                    "reward": float(o.get("reward", 0)),
                    "succeeded": bool(o.get("succeeded")),
                    "occurred_at": o.get("occurred_at", ""),
                    "context": o.get("context", {}),
                }
            )
        return trimmed

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
