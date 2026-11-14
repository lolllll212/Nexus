"""In-memory cognition adapters - cortical column registry and RL policy store."""

from __future__ import annotations

from collections import deque
from datetime import UTC, datetime, timedelta
from typing import Any

from nexus.domain.entities.cortex import CorticalColumn
from nexus.domain.ports.cognition import ActionPolicyStore, CorticalColumnRegistry


class InMemoryCorticalColumnRegistry(CorticalColumnRegistry):
    """Volatile column store. Swap for Redis/Neo4j persistence later."""

    def __init__(self) -> None:
        self._columns: dict[str, CorticalColumn] = {}

    async def upsert(self, column: CorticalColumn) -> None:
        self._columns[column.id] = column

    async def get(self, column_id: str) -> CorticalColumn | None:
        return self._columns.get(column_id)

    async def list_all(self) -> list[CorticalColumn]:
        return list(self._columns.values())

    async def get_or_create(self, name: str, **kwargs) -> CorticalColumn:
        for column in self._columns.values():
            if column.name == name:
                return column
        column = CorticalColumn(name=name, **kwargs)
        self._columns[column.id] = column
        return column


class InMemoryActionPolicyStore(ActionPolicyStore):
    """Volatile Q-table for the basal ganglia learning loop.

    Tracks per state-action Q-values plus an outcome trace (reward, success
    flag, timestamp) so Nexus can measure its RL improvement from a cold
    start ("bottom") to an advanced policy ("advance") over a rolling window.
    """

    def __init__(self) -> None:
        self._state: dict[str, dict[str, float]] = {}
        # outcome traces: list of dicts with state_key, action_id, reward,
        # succeeded, occurred_at, context
        self._outcomes: deque[dict[str, Any]] = deque()

    def _now(self) -> datetime:
        return datetime.now(UTC)

    async def get_value(self, state_key: str, action_id: str) -> float:
        return self._state.get(state_key, {}).get(action_id, 0.0)

    async def set_value(self, state_key: str, action_id: str, value: float) -> None:
        self._state.setdefault(state_key, {})[action_id] = value

    async def get_state(self, state_key: str) -> dict[str, float]:
        return dict(self._state.get(state_key, {}))

    async def reset(self, state_key: str) -> None:
        self._state.pop(state_key, None)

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
        self._outcomes.append(
            {
                "state_key": state_key,
                "action_id": action_id,
                "reward": float(reward),
                "succeeded": bool(succeeded),
                "occurred_at": occurred_at or self._now(),
                "context": context or {},
            }
        )
        # Keep the trace bounded so memory stays bounded even in long runs.
        while len(self._outcomes) > 200_000:
            self._outcomes.popleft()

    async def _outcomes_in_window(
        self,
        *,
        window_hours: int = 48,
        from_timestamp: datetime | None = None,
        to_timestamp: datetime | None = None,
    ) -> list[dict[str, Any]]:
        now = self._now()
        if from_timestamp is None:
            from_timestamp = now - timedelta(hours=window_hours)
        if to_timestamp is None:
            to_timestamp = now
        return [o for o in self._outcomes if from_timestamp <= o["occurred_at"] <= to_timestamp]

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

        succeeded = sum(1 for o in outcomes if o["succeeded"])
        success_rate = succeeded / total
        avg_reward = sum(o["reward"] for o in outcomes) / total

        # Improvement score: weight recent outcomes more heavily, so a policy
        # that starts poor ("bottom") and gets good ("advance") scores high.
        now = self._now() if to_timestamp is None else to_timestamp
        span_hours = (
            max((now - from_timestamp).total_seconds() / 3600.0, 1e-6)
            if from_timestamp
            else float(window_hours)
        )
        weights = []
        for o in outcomes:
            age_hours = max((now - o["occurred_at"]).total_seconds() / 3600.0, 0.0)
            recency = max(0.0, 1.0 - age_hours / span_hours)
            weights.append(recency)
        weight_sum = sum(weights) or 1.0
        weighted_success = (
            sum((1.0 if o["succeeded"] else 0.0) * w for o, w in zip(outcomes, weights)) / weight_sum
        )
        weighted_reward = sum(o["reward"] * w for o, w in zip(outcomes, weights)) / weight_sum

        # Stage the agent: cold_start -> learning -> advancing -> advanced
        if weighted_success < 0.33:
            stage = "cold_start"
        elif weighted_success < 0.66:
            stage = "learning"
        elif weighted_success < 0.85:
            stage = "advancing"
        else:
            stage = "advanced"

        improvement_score = round((weighted_success * 0.6 + min(weighted_reward, 1.0) * 0.4) * 100, 2)

        return {
            "window_hours": window_hours,
            "total_outcomes": total,
            "success_rate": round(success_rate, 4),
            "avg_reward": round(avg_reward, 4),
            "weighted_success_rate": round(weighted_success, 4),
            "weighted_avg_reward": round(weighted_reward, 4),
            "improvement_score": improvement_score,
            "stage": stage,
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
        outcomes.sort(key=lambda o: o["occurred_at"], reverse=True)
        trimmed = []
        for o in outcomes[:limit]:
            trimmed.append(
                {
                    "state_key": o["state_key"],
                    "action_id": o["action_id"],
                    "reward": o["reward"],
                    "succeeded": o["succeeded"],
                    "occurred_at": o["occurred_at"].isoformat(),
                    "context": o["context"],
                }
            )
        return trimmed
