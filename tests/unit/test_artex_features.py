"""Tests for ARTEX-inspired LLM circuit breakers, dual-graph exploration, RSI lessons, and API routes."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from nexus.domain.entities.exploration import (
    DreamerCandidate,
    ExplorationEdge,
    RsiLesson,
)
from nexus.infrastructure.adapters.llm.llm_pool import (
    DEFAULT_BACKOFF_LADDER_S,
    CircuitBreakerRegistry,
    LlmRotationPool,
    get_global_nim_breaker_registry,
)
from nexus.infrastructure.adapters.llm.nvidia_nim_provider import NvidiaNimProvider
from nexus.infrastructure.adapters.persistence.artex_store import ArtexStore
from nexus.infrastructure.api.main import create_app
from tests.fakes.container import TEST_API_KEY_1, FakeContainer

AUTH = {"Authorization": f"Bearer {TEST_API_KEY_1}"}


class _FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self.t = start

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


def test_circuit_breaker_backoff_ladder_soft_trip_and_success_reset() -> None:
    clock = _FakeClock()
    reg = CircuitBreakerRegistry(
        soft_trip_after=3,
        backoff_ladder_s=DEFAULT_BACKOFF_LADDER_S,
        clock=clock,
        wall_clock=lambda: 1_700_000_000.0 + clock.t,
    )

    assert reg.record_failure("m1", "503 Service Unavailable", status_code=503) is False
    assert reg.record_failure("m1", "429 Too Many Requests", status_code=429) is False
    assert reg.is_open("m1") is False

    # 3rd transient failure trips for 1 minute (60s)
    assert reg.record_failure("m1", "502 Bad Gateway", status_code=502) is True
    assert reg.is_open("m1") is True
    assert reg.remaining_seconds("m1") == pytest.approx(60.0)

    # After cooldown expires, next failure escalates to 5 minutes (300s), then 30m (1800s)
    clock.advance(61.0)
    assert reg.is_open("m1") is False
    assert reg.record_failure("m1", "timeout") is True
    assert reg.remaining_seconds("m1") == pytest.approx(300.0)

    clock.advance(301.0)
    assert reg.record_failure("m1", "504 Gateway Timeout", status_code=504) is True
    assert reg.remaining_seconds("m1") == pytest.approx(1800.0)

    # Extra trips stay clamped at 30 minutes
    clock.advance(1801.0)
    assert reg.record_failure("m1", "503 Service Unavailable", status_code=503) is True
    assert reg.remaining_seconds("m1") == pytest.approx(1800.0)

    # Success resets consecutive failures, trip count, and open state
    reg.record_success("m1")
    assert reg.is_open("m1") is False
    snap = reg.snapshot()
    model_snap = next(m for m in snap["models"] if m["model_id"] == "m1")
    assert model_snap["status"] == "healthy"
    assert model_snap["trip_count"] == 0
    assert model_snap["consecutive_failures"] == 0


def test_circuit_breaker_hard_trips_immediately_on_401_402_410() -> None:
    clock = _FakeClock()
    reg = CircuitBreakerRegistry(soft_trip_after=3, clock=clock)

    assert reg.record_failure("m-401", "HTTP 401 unauthorized", status_code=401) is True
    assert reg.is_open("m-401") is True
    assert reg.record_failure("m-402", "402 Payment Required") is True
    assert reg.is_open("m-402") is True
    assert reg.record_failure("m-410", "410 Gone model retired") is True
    assert reg.is_open("m-410") is True

    snap = reg.snapshot()
    assert snap["open_count"] == 3
    assert all(m["hard_tripped"] is True for m in snap["models"])


async def test_rotation_pool_round_robin_skips_open_breakers() -> None:
    clock = _FakeClock()
    reg = CircuitBreakerRegistry(soft_trip_after=1, clock=clock)
    pool = LlmRotationPool(["m1", "m2", "m3"], registry=reg)

    # Open m1 and m3; pool must stick to m2
    reg.record_failure("m1", "401", status_code=401)
    reg.record_failure("m3", "402", status_code=402)
    assert pool.next_candidate() == "m2"
    assert pool.next_candidate() == "m2"

    # Reset all -> rotates round-robin again
    reg.reset(None)
    seen = [pool.next_candidate() for _ in range(3)]
    assert set(seen) == {"m1", "m2", "m3"}

    # If all are open, orders by soonest recovery
    reg.record_failure("m1", "503", status_code=503)
    clock.advance(20.0)
    reg.record_failure("m2", "503", status_code=503)
    clock.advance(20.0)
    reg.record_failure("m3", "503", status_code=503)
    ordered = reg.prioritize_candidates(["m3", "m2", "m1"])
    assert ordered == ["m1", "m2", "m3"]


async def test_rotation_pool_stream_failover_only_before_first_chunk() -> None:
    reg = CircuitBreakerRegistry(soft_trip_after=1)
    pool = LlmRotationPool(["bad-pre", "good"], registry=reg)

    async def pre_fail_stream(model_id: str):
        if model_id == "bad-pre":
            raise RuntimeError("503 upstream down")
        yield "hello "
        yield "world"

    out = [chunk async for chunk in pool.stream(pre_fail_stream)]
    assert "".join(out) == "hello world"
    assert reg.is_open("bad-pre") is True

    # Mid-stream failure must NOT splice in the second model
    reg2 = CircuitBreakerRegistry(soft_trip_after=1)
    pool2 = LlmRotationPool(["mid-fail", "backup"], registry=reg2)
    called_models: list[str] = []

    async def mid_fail_stream(model_id: str):
        called_models.append(model_id)
        if model_id == "mid-fail":
            yield "partial "
            raise RuntimeError("connection reset mid-stream")
        yield "should-not-appear"

    with pytest.raises(RuntimeError, match="mid-stream"):
        _ = [chunk async for chunk in pool2.stream(mid_fail_stream)]
    assert called_models == ["mid-fail"]


async def test_nvidia_nim_provider_integrates_with_global_breakers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    breakers = get_global_nim_breaker_registry()
    breakers.reset(None)
    monkeypatch.setenv("NEXUS_NIM_AUTO_FALLBACK", "true")

    primary = "nvidia/nemotron-3.5-lightning-30b-a3b"
    breakers.record_failure(primary, "410 Gone", status_code=410)
    assert breakers.is_open(primary) is True

    seen_models: list[str] = []
    provider = NvidiaNimProvider(api_key="test-key", model=primary)

    async def fake_create(**kwargs):
        seen_models.append(kwargs["model"])
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="recovered-reply"))],
            usage=None,
        )

    monkeypatch.setattr(provider, "_create_with_retry", fake_create)
    reply = await provider.complete([{"role": "user", "content": "hi"}])
    assert reply == "recovered-reply"
    assert seen_models[0] != primary
    assert provider.model == primary  # never mutates self._model
    breakers.reset(None)


def test_domain_entities_enforce_evidence_and_graph_invariants(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="cue"):
        RsiLesson(cue="  ", action="do x", evidence="ev")
    with pytest.raises(ValueError, match="action"):
        RsiLesson(cue="when x", action="", evidence="ev")
    with pytest.raises(ValueError, match="evidence"):
        RsiLesson(cue="when x", action="do y", evidence="   ")
    with pytest.raises(ValueError, match="verbatim"):
        DreamerCandidate(fact="a fact", verbatim_quotes=["  "])
    with pytest.raises(ValueError, match="itself"):
        ExplorationEdge(from_id="n1", to_id="n1", kind="spawns")

    store_path = tmp_path / "artex.json"
    store = ArtexStore(path=store_path)
    n1 = store.add_node(title="Investigate latency", kind="goal")
    n2 = store.add_node(title="Check breaker trips", kind="intent")
    store.add_edge(from_id=n1.id, to_id=n2.id, kind="spawns", rationale="root goal")
    with pytest.raises(KeyError):
        store.add_edge(from_id=n1.id, to_id="missing", kind="yields")

    lesson = store.add_lesson(
        cue="model returns 410",
        action="hard-trip circuit breaker",
        evidence="NIM returned 410 Gone on EOL model",
    )
    assert lesson.status == "candidate"
    store.add_dreamer_candidate(
        fact="Model retirement triggers instant breaker trip",
        verbatim_quotes=["410 Gone on EOL model"],
        topic="llm_pool",
    )

    reloaded = ArtexStore(path=store_path)
    assert reloaded.overview()["node_count"] == 2
    assert reloaded.overview()["edge_count"] == 1
    assert reloaded.overview()["lesson_counts"]["candidate"] == 1
    assert reloaded.overview()["dreamer_candidate_count"] == 1


def test_artex_http_endpoints_round_trip(tmp_path: Path) -> None:
    breakers = get_global_nim_breaker_registry()
    breakers.reset(None)
    breakers.record_failure("test/flaky-model", "401 Unauthorized", status_code=401)

    container = FakeContainer()
    container.artex_store = ArtexStore(path=tmp_path / "artex_http.json")
    container.tool_executor = SimpleNamespace(
        execution_stats=lambda: {
            "total": 4,
            "succeeded": 1,
            "failed": 3,
            "top_failing_tools": [{"tool_id": "write_file", "failures": 3}],
        },
        recent_executions=lambda limit=100: [
            {
                "tool_id": "write_file",
                "status": "error",
                "error_kind": "plan_gate",
                "error": "No active plan covers path",
                "started_at": "2026-01-01T00:00:00+00:00",
            }
        ],
    )

    app = create_app()
    app.state.container = container
    client = TestClient(app)

    # Auth fail-closed
    assert client.get("/api/artex/overview").status_code == 401

    # Overview + LLM breaker health & reset
    ov = client.get("/api/artex/overview", headers=AUTH)
    assert ov.status_code == 200
    assert ov.json()["llm_health"]["open_count"] == 1
    assert ov.json()["auto_skill_gap_count"] == 1

    reset = client.post("/api/artex/llm-health/reset/test/flaky-model", headers=AUTH)
    assert reset.status_code == 200
    assert reset.json()["reset"] is True
    assert reset.json()["snapshot"]["open_count"] == 0

    # Evidence-gated RSI lessons + owner decision
    bad_lesson = client.post(
        "/api/artex/lessons",
        headers=AUTH,
        json={"cue": "on error", "action": "retry", "evidence": "   "},
    )
    assert bad_lesson.status_code == 400

    created = client.post(
        "/api/artex/lessons",
        headers=AUTH,
        json={
            "cue": "tool fails with plan_gate",
            "action": "begin bounded plan before editing",
            "evidence": "write_file failed 3x without active plan",
            "tags": ["plan-gate"],
        },
    )
    assert created.status_code == 200
    lesson_id = created.json()["id"]
    assert created.json()["status"] == "candidate"

    decided = client.post(
        f"/api/artex/lessons/{lesson_id}/status",
        headers=AUTH,
        json={"status": "adopted", "note": "Verified across sessions"},
    )
    assert decided.status_code == 200
    assert decided.json()["status"] == "adopted"
    assert decided.json()["decided_by"]

    # Skill gaps merge auto-surfaced tool failures + manual entries
    manual_gap = client.post(
        "/api/artex/skill-gaps",
        headers=AUTH,
        json={
            "tool_name": "run_tests",
            "symptom": "Missing Windows python path fallback",
            "severity": "medium",
        },
    )
    assert manual_gap.status_code == 200
    gaps = client.get("/api/artex/skill-gaps", headers=AUTH)
    assert gaps.status_code == 200
    assert gaps.json()["auto_surfaced_count"] == 1
    assert gaps.json()["manual_count"] == 1

    # Dual-graph exploration nodes + edges
    g1 = client.post(
        "/api/artex/exploration/nodes",
        headers=AUTH,
        json={"kind": "goal", "title": "Harden tool execution"},
    ).json()
    g2 = client.post(
        "/api/artex/exploration/nodes",
        headers=AUTH,
        json={"kind": "finding", "title": "Alias mismatch caused schema errors"},
    ).json()
    edge = client.post(
        "/api/artex/exploration/edges",
        headers=AUTH,
        json={"from_id": g1["id"], "to_id": g2["id"], "kind": "yields"},
    )
    assert edge.status_code == 200
    graph = client.get("/api/artex/exploration", headers=AUTH).json()
    assert graph["node_count"] == 2
    assert graph["edge_count"] == 1

    # Dreamer candidate facts
    dc = client.post(
        "/api/artex/dreamer-candidates",
        headers=AUTH,
        json={
            "fact": "Plan gate prevents unapproved writes",
            "verbatim_quotes": ["No active plan covers path"],
            "topic": "governance",
        },
    )
    assert dc.status_code == 200
    assert client.get("/api/artex/dreamer-candidates", headers=AUTH).json()["count"] == 1

    # Non-interrupting /btw side question
    btw = client.post(
        "/api/artex/btw",
        headers=AUTH,
        json={"question": "What is the backoff ladder?", "session_context": "Debugging NIM"},
    )
    assert btw.status_code == 200
    assert btw.json()["ephemeral"] is True
    assert btw.json()["answer"]
    breakers.reset(None)
