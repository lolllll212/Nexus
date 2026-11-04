"""
Tests for Blender integration: tool definitions, handlers, REA routing, and error categorization.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from nexus.application.tools.rl_strategy import RLStrategySelector
from nexus.domain.ports.cognition import ActionPolicyStore
from nexus.infrastructure.adapters.execution.extended_tools import (
    _categorize_duckduckgo_error,
    _categorize_searxng_error,
)


class FakePolicyStore(ActionPolicyStore):
    def __init__(self) -> None:
        self._values: dict[str, dict[str, float]] = {}
        self._outcomes: list[dict] = []

    async def get_value(self, state_key: str, action_id: str) -> float:
        return self._values.get(state_key, {}).get(action_id, 0.0)

    async def set_value(self, state_key: str, action_id: str, value: float) -> None:
        self._values.setdefault(state_key, {})[action_id] = value

    async def get_state(self, state_key: str) -> dict[str, float]:
        return dict(self._values.get(state_key, {}))

    async def reset(self, state_key: str) -> None:
        self._values.pop(state_key, None)

    async def record_outcome(
        self,
        state_key: str,
        action_id: str,
        reward: float,
        *,
        succeeded: bool,
        occurred_at: datetime | None = None,
        context: dict | None = None,
    ) -> None:
        self._outcomes.append(
            {
                "state_key": state_key,
                "action_id": action_id,
                "reward": float(reward),
                "succeeded": bool(succeeded),
                "occurred_at": occurred_at or datetime.now(UTC),
                "context": context or {},
            }
        )

    async def improvement_metrics(
        self,
        *,
        window_hours: int = 48,
        from_timestamp: datetime | None = None,
        to_timestamp: datetime | None = None,
    ) -> dict:
        now = datetime.now(UTC)
        if from_timestamp is None:
            from_timestamp = now - timedelta(hours=window_hours)
        if to_timestamp is None:
            to_timestamp = now
        outcomes = [o for o in self._outcomes if from_timestamp <= o["occurred_at"] <= to_timestamp]
        total = len(outcomes)
        if total == 0:
            return {
                "window_hours": window_hours,
                "total_outcomes": 0,
                "success_rate": 0.0,
                "avg_reward": 0.0,
                "improvement_score": 0.0,
                "stage": "cold_start",
                "from_timestamp": from_timestamp.isoformat(),
                "to_timestamp": to_timestamp.isoformat(),
            }
        succeeded = sum(1 for o in outcomes if o["succeeded"])
        success_rate = succeeded / total
        avg_reward = sum(o["reward"] for o in outcomes) / total
        improvement_score = round((success_rate * 0.6 + min(avg_reward, 1.0) * 0.4) * 100, 2)
        if improvement_score < 33:
            stage = "cold_start"
        elif improvement_score < 66:
            stage = "learning"
        elif improvement_score < 85:
            stage = "advancing"
        else:
            stage = "advanced"
        return {
            "window_hours": window_hours,
            "total_outcomes": total,
            "success_rate": round(success_rate, 4),
            "avg_reward": round(avg_reward, 4),
            "weighted_success_rate": round(success_rate, 4),
            "weighted_avg_reward": round(avg_reward, 4),
            "improvement_score": improvement_score,
            "stage": stage,
            "from_timestamp": from_timestamp.isoformat(),
            "to_timestamp": to_timestamp.isoformat(),
        }

    async def recent_outcomes(
        self,
        *,
        window_hours: int = 48,
        limit: int = 200,
    ) -> list[dict]:
        now = datetime.now(UTC)
        from_ts = now - timedelta(hours=window_hours)
        outcomes = [o for o in self._outcomes if from_ts <= o["occurred_at"] <= now]
        outcomes.sort(key=lambda o: o["occurred_at"], reverse=True)
        return outcomes[:limit]


# --------------------------------------------------------------------------- #
# RL strategy selector tests with Blender tool actions
# --------------------------------------------------------------------------- #


def test_rl_selector_blender_tool_selection() -> None:
    """LLM should prefer high-Q Blender tools (exploitation) with epsilon=0."""
    store = FakePolicyStore()
    asyncio.run(store.set_value("blender:create_object", "blender_create_object", 5.0))
    asyncio.run(store.set_value("blender:create_object", "blender_set_transform", 0.0))
    selector = RLStrategySelector(store, rng=__import__("random").Random(42))
    pick = asyncio.run(
        selector.select_action(
            "blender:create_object",
            ["blender_create_object", "blender_set_transform"],
            epsilon=0.0,
        )
    )
    assert pick.action_id == "blender_create_object"
    assert pick.q_value == 5.0


def test_rl_selector_blender_exploration() -> None:
    """With epsilon=1.0, selector explores non-best Blender tools."""
    store = FakePolicyStore()
    asyncio.run(store.set_value("blender:create_object", "blender_create_object", 5.0))
    asyncio.run(store.set_value("blender:create_object", "blender_set_transform", 0.0))
    selector = RLStrategySelector(store, rng=__import__("random").Random(42))
    pick = asyncio.run(
        selector.select_action(
            "blender:create_object",
            ["blender_create_object", "blender_set_transform"],
            epsilon=1.0,
        )
    )
    assert pick.explored is True
    assert pick.action_id == "blender_set_transform"


def test_rl_blender_outcome_recording() -> None:
    """Recording Blender tool outcomes updates Q-values."""
    store = FakePolicyStore()
    selector = RLStrategySelector(store)
    asyncio.run(selector.record_outcome("blender:write_file", "blender_write_file", 1.0, succeeded=True))
    q = asyncio.run(store.get_value("blender:write_file", "blender_write_file"))
    assert abs(q - 0.2) < 1e-6  # Q-learning: 0 + 0.2 * (1.0 - 0)


def test_rl_blender_improvement_advanced() -> None:
    """Successful Blender tool use leads to 'advanced' stage."""
    store = FakePolicyStore()
    now = datetime.now(UTC)
    for _ in range(20):
        asyncio.run(
            store.record_outcome(
                "blender:render", "blender_render_scene", 1.0, succeeded=True, occurred_at=now
            )
        )
    metrics = asyncio.run(store.improvement_metrics(window_hours=48))
    assert metrics["stage"] == "advanced"
    assert metrics["success_rate"] == 1.0


def test_duckduckgo_rate_limit() -> None:
    result = _categorize_duckduckgo_error(429, "too many requests")
    assert result["category"] == "rate_limit"
    assert result["recoverable"] is True
    assert "retry" in result["suggested_fix"].lower()


def test_duckduckgo_bot_detection_suggests_searxng() -> None:
    result = _categorize_duckduckgo_error(200, "unusual traffic from your computer")
    assert result["category"] == "bot_detection"
    assert result["recoverable"] is True
    assert "searxng" in result["suggested_fix"].lower()


def test_duckduckgo_captcha_not_recoverable() -> None:
    result = _categorize_duckduckgo_error(200, "captcha verification required")
    assert result["category"] == "captcha"
    assert result["recoverable"] is False


def test_duckduckgo_forbidden() -> None:
    result = _categorize_duckduckgo_error(403, "forbidden")
    assert result["category"] == "forbidden"
    assert result["recoverable"] is True


def test_searxng_server_error() -> None:
    result = _categorize_searxng_error(500, "internal error")
    assert result["category"] == "server_error"
    assert result["recoverable"] is True


def test_searxng_forbidden_not_recoverable() -> None:
    result = _categorize_searxng_error(403, "forbidden")
    assert result["category"] == "forbidden"
    assert result["recoverable"] is False
