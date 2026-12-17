"""Tests for the dream + self-heal upgrade and the autonomy dashboard API.

Covers:
  - JSON-safe serialization of dream phase results and the full session report
  - SelfHealUseCase diagnostics, result status/message, and audit trail
  - Durable ``AutonomyRunStore`` round-trip, dedupe, and corrupt-file tolerance
  - ``/v1/system/dreams`` durable history + legacy activity-feed fallback
  - ``POST /v1/system/dream`` full report, history, and activity recording
  - ``POST /v1/system/self-heal`` real execution with structured diagnostics
  - ``GET /api/dashboard/autonomy`` shape, tool snapshot, and auth
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from nexus.application.subcortex.dreaming.compress import CompressionResult
from nexus.application.subcortex.dreaming.consolidate import ConsolidationResult, CoreCluster
from nexus.application.subcortex.dreaming.dream_session import (
    DreamSessionResult,
    DreamSessionUseCase,
)
from nexus.application.subcortex.dreaming.prune import PruningResult
from nexus.application.subcortex.dreaming.simulate import SimulatedSolution, SimulationResult
from nexus.application.tools.self_heal import SelfHealUseCase
from nexus.domain.entities.tool import Tool, ToolStatus
from nexus.domain.ports.event_bus import EventTopic
from nexus.domain.value_objects.schema import JSONSchema
from nexus.domain.value_objects.synapse import SynapseConfig
from nexus.infrastructure.adapters.autonomy.policy import DefaultAutonomyPolicy
from nexus.infrastructure.adapters.persistence.autonomy_run_store import AutonomyRunStore
from nexus.infrastructure.adapters.security.rate_limiter import SlidingWindowRateLimiter
from nexus.infrastructure.api.main import create_app
from tests.fakes import (
    FakeConceptRepository,
    FakeEventBus,
    FakeExecutor,
    FakeLLM,
    FakeMemoryRepository,
    FakeSandbox,
    FakeShortTermMemory,
    FakeToolRegistry,
)
from tests.fakes.container import TEST_API_KEY_1, TEST_API_KEY_2, FakeContainer

AUTH = {"Authorization": f"Bearer {TEST_API_KEY_1}"}


def _schema() -> JSONSchema:
    return JSONSchema(type="object", properties={})


def _failing_tool(name: str = "flaky_tool") -> Tool:
    return Tool(
        name=name,
        description="self-generated tool that fails",
        input_schema=_schema(),
        output_schema=_schema(),
        is_self_generated=True,
        use_count=10,
        success_rate=0.1,
    )


class _StubGenerator:
    def __init__(self) -> None:
        self.calls = 0

    async def execute(self, request):
        self.calls += 1
        new_tool = Tool(
            name=request.name + "_v2",
            description="regenerated",
            input_schema=_schema(),
            output_schema=_schema(),
            is_self_generated=True,
        )
        return SimpleNamespace(tool=new_tool)


def _make_client():
    app = create_app()
    fake = FakeContainer()
    app.state.container = fake
    client = TestClient(app, raise_server_exceptions=False)
    client.app.state.container = fake
    return client, fake


# --------------------------------------------------------------------------- #
#  Application layer serialization
# --------------------------------------------------------------------------- #


def test_dream_phase_to_dict_contracts():
    assert CompressionResult(1, 2, 3).to_dict() == {
        "episodes_processed": 1,
        "semantic_fragments_created": 2,
        "raw_transcripts_stored": 3,
    }
    assert PruningResult(4, 5).to_dict() == {
        "vectors_pruned": 4,
        "synapses_pruned": 5,
    }
    solution = SimulatedSolution(
        problem="p",
        hypothesis="h",
        verified=True,
        notes="n",
        scaffold={"app.py": "print('hi')", "tests.py": ""},
    )
    simulation = SimulationResult(
        problems_identified=1,
        solutions_tested=1,
        solutions_verified=[solution],
        deployments_ready=1,
    ).to_dict()
    assert simulation["problems"] == 1
    assert simulation["verified_solutions"] == 1
    assert simulation["solutions_verified"][0]["scaffold_files"] == ["app.py", "tests.py"]

    cluster = CoreCluster(concept_ids=["c1", "c2"], labels=["A", "B"])
    consolidation = ConsolidationResult(
        clusters_identified=[cluster],
        connections_strengthened=2,
        emotionally_charged=1,
    ).to_dict()
    assert consolidation["clusters"] == 1
    assert consolidation["clusters_identified"][0]["labels"] == ["A", "B"]
    json.dumps(
        {
            "compression": CompressionResult(0, 0, 0).to_dict(),
            "pruning": PruningResult(0, 0).to_dict(),
            "simulation": simulation,
            "consolidation": consolidation,
        }
    )


def test_dream_session_result_to_dict_and_summary():
    started = datetime(2026, 1, 1, 3, 0, tzinfo=timezone.utc)
    result = DreamSessionResult(
        session_id="dream-1",
        started_at=started,
        completed_at=started + timedelta(seconds=5),
        tenant_id="t1",
        compression=CompressionResult(2, 3, 1),
        pruning=PruningResult(4, 5),
        simulation=SimulationResult(problems_identified=1),
        consolidation=ConsolidationResult(connections_strengthened=2),
        recall_probes=2,
        recall_hit_rate_before=0.25,
        recall_hit_rate_after=0.75,
    )
    data = result.to_dict()
    assert data["session_id"] == "dream-1"
    assert data["tenant_id"] == "t1"
    assert data["status"] == "completed"
    assert data["duration_seconds"] == 5.0
    assert data["recall_delta"] == 0.5
    assert "3 semantic facts" in data["summary"]
    assert "recall delta +50.0%" in data["summary"]
    assert data["compression"]["semantic_fragments_created"] == 3
    json.dumps(data)

    running = DreamSessionResult(session_id="dream-2")
    assert running.to_dict()["status"] == "running"
    assert running.summary() == "No dream changes recorded"


def test_dream_session_run_publishes_full_report_payload():
    bus = FakeEventBus()
    use_case = DreamSessionUseCase(
        llm=FakeLLM(),
        memory_repo=FakeMemoryRepository(),
        concept_repo=FakeConceptRepository(),
        working_memory=FakeShortTermMemory(),
        sandbox=FakeSandbox(),
        executor=FakeExecutor(),
        synapse=SynapseConfig(),
        event_bus=bus,
    )
    result = asyncio.run(use_case.run(tenant_id="t1"))
    completed = [e for e in bus.published if e.topic == EventTopic.DREAM_COMPLETED]
    assert len(completed) == 1
    payload = completed[0].payload
    assert payload["session_id"] == result.session_id
    assert payload["tenant_id"] == "t1"
    assert payload["status"] == "completed"
    assert isinstance(payload["compression"], dict)
    assert isinstance(payload["pruning"], dict)
    assert isinstance(payload["simulation"], dict)
    assert isinstance(payload["consolidation"], dict)
    assert payload["summary"]
    json.dumps(payload)


# --------------------------------------------------------------------------- #
#  Self-heal diagnostics
# --------------------------------------------------------------------------- #


def test_self_heal_result_contract_and_diagnostics():
    registry = FakeToolRegistry()
    tool = _failing_tool()
    asyncio.run(registry.register(tool))
    generator = _StubGenerator()
    policy = DefaultAutonomyPolicy(rate_limiter=SlidingWindowRateLimiter(), allowlist=["tool_selfheal"])
    heal = SelfHealUseCase(registry, generator, policy=policy, tenant_id="t1")

    result = asyncio.run(heal.run())
    assert result.checked == 1
    assert result.threshold == 0.4
    assert result.tenant_id == "t1"
    assert result.run_id.startswith("heal-")
    assert result.started_at is not None and result.completed_at is not None
    assert result.status == "ok"
    assert len(result.diagnostics) == 1
    diagnostic = result.diagnostics[0]
    assert diagnostic.tool_id == tool.id
    assert diagnostic.outcome == "regenerated"
    assert diagnostic.replacement_id == result.regenerated[0]

    data = result.to_dict()
    assert data["status"] == "ok"
    assert data["checked"] == 1
    assert data["diagnostics"][0]["outcome"] == "regenerated"
    assert data["message"].startswith("Self-healing checked 1 tool(s)")
    json.dumps(data)


def test_self_heal_blocked_and_failed_statuses():
    registry = FakeToolRegistry()
    asyncio.run(registry.register(_failing_tool()))
    policy = DefaultAutonomyPolicy(rate_limiter=SlidingWindowRateLimiter(), allowlist=[])
    blocked = asyncio.run(SelfHealUseCase(registry, _StubGenerator(), policy=policy, tenant_id="t1").run())
    assert blocked.blocked == [next(iter(registry.tools))]
    assert blocked.denied_reason == "approval not granted"
    assert blocked.status == "blocked"
    assert blocked.diagnostics[0].outcome == "blocked"

    class _BoomGenerator:
        async def execute(self, request):
            raise RuntimeError("generation exploded")

    registry2 = FakeToolRegistry()
    tool = _failing_tool()
    asyncio.run(registry2.register(tool))
    failed = asyncio.run(SelfHealUseCase(registry2, _BoomGenerator()).run())
    assert failed.failed == [tool.id]
    assert failed.status == "degraded"
    assert failed.diagnostics[0].outcome == "failed"
    assert "generation exploded" in failed.diagnostics[0].reason


# --------------------------------------------------------------------------- #
#  Durable run history store
# --------------------------------------------------------------------------- #


def test_autonomy_run_store_round_trip_and_dedupe(tmp_path: Path):
    path = tmp_path / "autonomy_history.json"
    store = AutonomyRunStore(path=path)
    assert store.counts() == {"dreams": 0, "self_heal": 0}

    store.record_dream({"session_id": "d1", "started_at": "2026-01-01T03:00:00+00:00", "status": "running"})
    store.record_dream({"session_id": "d1", "started_at": "2026-01-01T03:00:00+00:00", "status": "completed"})
    store.record_dream({"session_id": "d2", "started_at": "2026-01-02T03:00:00+00:00", "status": "completed"})
    store.record_self_heal({"run_id": "h1", "status": "ok", "checked": 2})
    store.record_self_heal({"run_id": "h1", "status": "ok", "checked": 3})

    assert store.counts() == {"dreams": 2, "self_heal": 1}
    assert [d["session_id"] for d in store.list_dreams()] == ["d2", "d1"]
    assert store.list_dreams()[1]["status"] == "completed"
    assert store.latest_self_heal()["checked"] == 3
    assert path.exists()

    reloaded = AutonomyRunStore(path=path)
    assert reloaded.counts() == {"dreams": 2, "self_heal": 1}
    assert [d["session_id"] for d in reloaded.list_dreams()] == ["d2", "d1"]
    assert reloaded.latest_self_heal()["run_id"] == "h1"


def test_autonomy_run_store_tolerates_corrupt_file(tmp_path: Path):
    path = tmp_path / "bad.json"
    path.write_text("{not valid json", encoding="utf-8")
    store = AutonomyRunStore(path=path)
    assert store.list_dreams() == []
    assert store.list_self_heal() == []
    assert store.counts() == {"dreams": 0, "self_heal": 0}
    # The store still works after tolerating corruption.
    store.record_dream({"session_id": "d1"})
    assert store.counts()["dreams"] == 1


# --------------------------------------------------------------------------- #
#  System routes
# --------------------------------------------------------------------------- #


def test_dreams_prefers_durable_history_and_merges_legacy_feed():
    client, fake = _make_client()
    assert client.get("/v1/system/dreams", headers=AUTH).json() == []

    fake.autonomy_run_store.record_dream(
        {
            "session_id": "dream-durable",
            "tenant_id": "t1",
            "status": "completed",
            "started_at": "2026-01-01T03:00:00+00:00",
            "compression": {
                "episodes_processed": 1,
                "semantic_fragments_created": 2,
                "raw_transcripts_stored": 0,
            },
            "summary": "2 semantic facts",
        }
    )
    fake.activity_feed.record("dream", {"session_id": "dream-123", "tenant_id": "t1", "compression": True})

    entries = client.get("/v1/system/dreams", headers=AUTH).json()
    assert [e["session_id"] for e in entries] == ["dream-durable", "dream-123"]
    assert entries[0]["compression"]["semantic_fragments_created"] == 2
    assert entries[0]["summary"] == "2 semantic facts"
    assert entries[1]["compression"] is None


def test_post_dream_returns_full_report_and_records_history():
    client, fake = _make_client()
    resp = client.post("/v1/system/dream", headers=AUTH)
    assert resp.status_code == 200
    body = resp.json()
    assert body["triggered"] is True
    assert body["session_id"].startswith("dream-")
    assert body["next_dream_at"]
    assert body["status"] == "completed"
    assert body["compression"]["semantic_fragments_created"] == 0
    assert body["pruning"] == {"vectors_pruned": 0, "synapses_pruned": 0}
    assert body["simulation"]["verified_solutions"] == 0
    assert body["consolidation"]["clusters"] == 0
    assert body["summary"]

    history = client.get("/v1/system/dreams", headers=AUTH).json()
    assert [e["session_id"] for e in history] == [body["session_id"]]
    assert len(fake.activity_feed.recent("dream")) == 1


def test_post_self_heal_runs_and_records_diagnostics():
    client, fake = _make_client()
    tool = _failing_tool()
    asyncio.run(fake.tool_registry.register(tool))

    resp = client.post("/v1/system/self-heal", headers=AUTH)
    assert resp.status_code == 200
    body = resp.json()
    assert body["checked"] == 1
    assert body["threshold"] == 0.4
    assert body["message"].startswith("Self-healing checked 1 tool(s)")
    assert len(body["diagnostics"]) == 1
    diagnostic = body["diagnostics"][0]
    assert diagnostic["tool_id"] == tool.id
    assert diagnostic["outcome"] in {"regenerated", "blocked", "failed"}

    autonomy = client.get("/api/dashboard/autonomy", headers=AUTH).json()
    heal = autonomy["self_heal"]
    assert heal["total_runs"] == 1
    assert heal["last_run"]["run_id"] == body["run_id"]
    assert heal["history"][0]["checked"] == 1


def test_post_self_heal_without_wired_use_case_reports_ok():
    client, fake = _make_client()
    fake.self_heal = None
    resp = client.post("/v1/system/self-heal", headers=AUTH)
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert "not configured" in body["message"]


# --------------------------------------------------------------------------- #
#  Dashboard autonomy endpoint
# --------------------------------------------------------------------------- #


def test_dashboard_autonomy_shape_and_tool_health():
    client, fake = _make_client()
    builtin = Tool(
        name="builtin_tool",
        description="built-in",
        input_schema=_schema(),
        output_schema=_schema(),
    )
    failing = _failing_tool("flaky")
    asyncio.run(fake.tool_registry.register(builtin))
    asyncio.run(fake.tool_registry.register(failing))

    assert client.post("/v1/system/dream", headers=AUTH).status_code == 200
    body = client.get("/api/dashboard/autonomy", headers=AUTH).json()
    assert body["identity"]["user_id"] == "u1"
    assert body["identity"]["tenant_id"] == "t1"

    dream = body["dream"]
    assert dream["schedule"]["enabled"] is True
    assert dream["schedule"]["interval"] == "daily"
    assert dream["schedule"]["hour_utc"] == 3
    assert dream["schedule"]["next_dream_at"]
    assert dream["last_run"]["session_id"].startswith("dream-")
    assert dream["total_runs"] == 1
    assert len(dream["history"]) == 1
    assert "latest_recall_delta" in dream

    heal = body["self_heal"]
    assert heal["action"] == "tool_selfheal"
    assert heal["failure_threshold"] == 0.4
    assert heal["tenant_id"] == "default"
    assert heal["last_run"] is None
    assert heal["history"] == []
    assert heal["total_runs"] == 0
    assert heal["tools_checked"] == 2
    assert heal["degraded_tools"] == 1
    by_name = {tool["name"]: tool for tool in heal["tools"]}
    assert by_name["builtin_tool"]["healthy"] is True
    assert by_name["flaky"]["healthy"] is False
    assert by_name["flaky"]["is_self_generated"] is True
    assert by_name["flaky"]["status"] == ToolStatus.READY.value


def test_dashboard_autonomy_requires_auth():
    client, _ = _make_client()
    assert client.get("/api/dashboard/autonomy").status_code == 401
    assert client.get("/v1/system/dreams").status_code == 401
    assert client.post("/v1/system/self-heal").status_code == 401


@pytest.mark.parametrize("key", [TEST_API_KEY_1, TEST_API_KEY_2])
def test_dashboard_autonomy_works_for_any_identity(key: str):
    client, _ = _make_client()
    resp = client.get("/api/dashboard/autonomy", headers={"Authorization": f"Bearer {key}"})
    assert resp.status_code == 200
    assert resp.json()["dream"]["schedule"]["hour_utc"] == 3
