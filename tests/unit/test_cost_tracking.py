"""
Token usage and cost tracking.

Verifies that:
- TokenUsage is a real, validated count (no negative/fabricated values)
- usage_from_response maps provider usage blocks, and returns None when absent
- InMemoryCostTracker aggregates per tenant and only prices registered models
- the usage context variable captures provider-reported counts per request
- the ReAct loop records real usage into the tracker and MessageResult
- GET /v1/costs reports tenant-scoped totals and requires auth
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from nexus.domain.value_objects.token_usage import (
    TokenUsage,
    record_usage,
    reset_usage_recorder,
    set_usage_recorder,
    usage_from_response,
)
from nexus.infrastructure.adapters.persistence.inmemory_cost_tracker import InMemoryCostTracker
from nexus.infrastructure.api.main import create_app
from tests.fakes.container import TEST_API_KEY_1, FakeContainer

AUTH = {"Authorization": f"Bearer {TEST_API_KEY_1}"}


# --------------------------------------------------------------------------- #
# Value object
# --------------------------------------------------------------------------- #


def test_token_usage_totals_and_serialization():
    usage = TokenUsage(
        prompt_tokens=120,
        completion_tokens=30,
        model="m",
        provider="p",
        cached_tokens=40,
    )
    assert usage.total_tokens == 150
    assert usage.as_dict() == {
        "prompt_tokens": 120,
        "completion_tokens": 30,
        "total_tokens": 150,
        "cached_tokens": 40,
        "model": "m",
        "provider": "p",
    }


def test_token_usage_rejects_negative_counts():
    with pytest.raises(ValueError):
        TokenUsage(prompt_tokens=-1, completion_tokens=0, model="m", provider="p")


def test_usage_from_response_maps_openai_usage():
    response = SimpleNamespace(
        usage=SimpleNamespace(
            prompt_tokens=100,
            completion_tokens=25,
            prompt_tokens_details=SimpleNamespace(cached_tokens=10),
        )
    )
    usage = usage_from_response(response, model="model-x", provider="openai")
    assert usage is not None
    assert usage.prompt_tokens == 100
    assert usage.completion_tokens == 25
    assert usage.cached_tokens == 10
    assert usage.total_tokens == 125


def test_usage_from_response_accepts_dicts_and_absent_usage():
    response = {
        "usage": {
            "prompt_tokens": 7,
            "completion_tokens": 3,
            "prompt_tokens_details": {"cached_tokens": 2},
        }
    }
    usage = usage_from_response(response, model="m", provider="p")
    assert usage is not None and usage.total_tokens == 10

    # No usage block -> no usage. Never estimate.
    assert usage_from_response(SimpleNamespace(), model="m", provider="p") is None
    assert usage_from_response({"usage": None}, model="m", provider="p") is None
    empty = SimpleNamespace(usage=SimpleNamespace(prompt_tokens=0, completion_tokens=0))
    assert usage_from_response(empty, model="m", provider="p") is None


# --------------------------------------------------------------------------- #
# In-memory tracker
# --------------------------------------------------------------------------- #


def _usage(prompt: int, completion: int, model: str = "m1") -> TokenUsage:
    return TokenUsage(
        prompt_tokens=prompt,
        completion_tokens=completion,
        model=model,
        provider="test",
    )


def test_tracker_marks_unpriced_models_without_inventing_cost():
    tracker = InMemoryCostTracker()
    tracker.record("t1", _usage(1000, 500))

    summary = tracker.summary("t1")
    assert summary.requests == 1
    assert summary.total_tokens == 1500
    assert summary.cost_usd == 0.0
    assert summary.priced_requests == 0
    assert summary.unpriced_requests == 1


def test_tracker_prices_only_registered_models():
    tracker = InMemoryCostTracker()
    tracker.register_price("m1", input_per_1m=3.0, output_per_1m=15.0)

    tracker.record("t1", _usage(1_000_000, 500_000, model="m1"))
    tracker.record("t1", _usage(10, 10, model="unknown"))

    summary = tracker.summary("t1")
    assert summary.requests == 2
    # 1M input * $3/M + 0.5M output * $15/M = 3 + 7.5
    assert summary.cost_usd == pytest.approx(10.5)
    assert summary.priced_requests == 1
    assert summary.unpriced_requests == 1
    assert summary.by_model["m1"]["cost_usd"] == pytest.approx(10.5)
    assert summary.by_model["unknown"]["unpriced_requests"] == 1


def test_tracker_isolates_tenants():
    tracker = InMemoryCostTracker()
    tracker.register_price("m1", 1.0, 1.0)
    tracker.record("t1", _usage(100, 0))
    tracker.record("t2", _usage(200, 0))

    assert tracker.summary("t1").total_tokens == 100
    assert tracker.summary("t2").total_tokens == 200
    assert tracker.summary("t3").requests == 0


def test_tracker_rejects_negative_price():
    tracker = InMemoryCostTracker()
    with pytest.raises(ValueError):
        tracker.register_price("m1", -1.0, 1.0)


# --------------------------------------------------------------------------- #
# Usage context variable
# --------------------------------------------------------------------------- #


def test_usage_recorder_receives_provider_counts_and_resets():
    seen: list[TokenUsage] = []
    token = set_usage_recorder(seen.append)
    try:
        record_usage(_usage(5, 5))
    finally:
        reset_usage_recorder(token)

    assert [u.total_tokens for u in seen] == [10]

    # After reset, reporting is a no-op (no cross-request bleed).
    record_usage(_usage(99, 99))
    assert len(seen) == 1


# --------------------------------------------------------------------------- #
# ReAct integration
# --------------------------------------------------------------------------- #


class _UsageReportingLLM:
    """Stand-in adapter: reports real counts the way NIM/OpenAI adapters do."""

    supports_native_tool_calls = False

    def __init__(self, reported: bool = True) -> None:
        self.reported = reported
        self.calls = 0

    async def complete(self, messages, temperature=0.0, max_tokens=None, tools=None):
        self.calls += 1
        if self.reported:
            record_usage(
                TokenUsage(
                    prompt_tokens=100,
                    completion_tokens=20,
                    model="fake-model",
                    provider="fake",
                )
            )
        return "FINAL ANSWER: The answer is 42."

    async def extract_structured(self, *args, **kwargs):
        return {}


async def test_execute_records_usage_in_result_and_tracker():
    fake = FakeContainer()
    tracker = InMemoryCostTracker()
    fake.process_message._cost_tracker = tracker
    llm = _UsageReportingLLM()

    result = await fake.process_message.execute(
        user_id="u1",
        message="What is the answer to the ultimate question?",
        session_id="cost-1",
        tenant_id="t1",
        llm=llm,
    )

    assert llm.calls >= 1
    assert result.usage, "provider-reported usage must surface on MessageResult"
    assert result.usage[0]["total_tokens"] == 120
    # Every reported call is aggregated for the caller's tenant.
    assert tracker.summary("t1").requests == len(result.usage)
    assert tracker.summary("t1").total_tokens == 120 * len(result.usage)
    assert tracker.summary("t2").requests == 0


async def test_execute_without_provider_usage_records_nothing():
    fake = FakeContainer()
    tracker = InMemoryCostTracker()
    fake.process_message._cost_tracker = tracker

    result = await fake.process_message.execute(
        user_id="u1",
        message="What is the answer to the ultimate question?",
        session_id="cost-2",
        tenant_id="t1",
        llm=_UsageReportingLLM(reported=False),
    )

    assert result.usage == []
    assert tracker.summary("t1").requests == 0


# --------------------------------------------------------------------------- #
# API route
# --------------------------------------------------------------------------- #


def _client() -> tuple[TestClient, FakeContainer]:
    app = create_app()
    fake = FakeContainer()
    tracker = InMemoryCostTracker()
    tracker.register_price("nvidia/nemotron-3.5-lightning-30b-a3b", 0.2, 0.6)
    fake.cost_tracker = tracker  # type: ignore[attr-defined]
    app.state.container = fake
    client = TestClient(app, raise_server_exceptions=False)
    client.app.state.container = fake
    return client, fake


def test_costs_route_reports_tenant_totals():
    client, fake = _client()
    tracker: InMemoryCostTracker = fake.cost_tracker  # type: ignore[attr-defined]
    tracker.record(
        "t1",
        TokenUsage(
            prompt_tokens=1_000_000,
            completion_tokens=1_000_000,
            model="nvidia/nemotron-3.5-lightning-30b-a3b",
            provider="nvidia-nim",
        ),
    )

    with TestClient(client.app) as live:
        response = live.get("/v1/costs", headers=AUTH)

    assert response.status_code == 200
    body = response.json()
    assert body["tenant_id"] == "t1"
    assert body["requests"] == 1
    assert body["total_tokens"] == 2_000_000
    assert body["cost_usd"] == pytest.approx(0.8)


def test_costs_route_requires_auth():
    client, _fake = _client()
    with TestClient(client.app) as live:
        response = live.get("/v1/costs")
    assert response.status_code == 401
