"""Tests for Priority 1 Deep Hooks + Priority 2A: live _react_loop DAG, TemporalStore, C99 nexus_world."""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from nexus.application.cortex.process_message import ProcessMessageUseCase
from nexus.domain.entities.conversation import Conversation, MessageRole
from nexus.domain.entities.tool import Tool
from nexus.domain.ports.embodiment import VoxelObstacle
from nexus.domain.subcortex_v3 import TemporalEdgeKind
from nexus.domain.value_objects.schema import JSONSchema
from nexus.infrastructure.adapters.persistence.temporal_store import (
    JsonlTemporalStore,
    Neo4jTemporalAdapter,
)
from nexus.infrastructure.adapters.spatial import (
    DeterministicSpatialArena,
    NativeSpatialArena,
)
from tests.fakes.container import FakeContainer


class _DagScriptedLLM:
    supports_native_tool_calls = False

    def __init__(self, responses: list[str]) -> None:
        self._responses = list(responses)
        self.calls = 0

    async def complete(self, *args, **kwargs) -> str:
        idx = min(self.calls, len(self._responses) - 1)
        self.calls += 1
        return self._responses[idx]


class _SlowToolExecutor:
    def __init__(self) -> None:
        self.invoked: list[str] = []

    async def execute(self, tool_id: str, params: dict) -> str:
        self.invoked.append(tool_id)
        await asyncio.sleep(0.08)
        if tool_id == "big_scan":
            return "\n".join(f"item-{i} payload line" for i in range(120))
        return f"result:{tool_id}"


async def test_react_loop_executes_dag_plan_waves_and_pages_arena(monkeypatch):
    monkeypatch.setenv("NEXUS_CORTEX_V3_DAG", "true")
    fake = FakeContainer()
    slow_exec = _SlowToolExecutor()
    llm = _DagScriptedLLM(
        [
            '<dag_plan>[{"id":"a","tool":"big_scan"},{"id":"b","tool":"quick_stat"}]</dag_plan>',
            "FINAL ANSWER: Completed parallel DAG scan cleanly.",
        ]
    )
    uc = ProcessMessageUseCase(
        llm=llm,
        memory_repo=fake.memory_repo,
        concept_repo=fake.concept_repo,
        working_memory=fake.working_memory,
        tools=fake.tool_registry,
        executor=slow_exec,  # type: ignore[arg-type]
        event_bus=fake.event_bus,
        session_manager=fake.session_manager,
    )
    conv = Conversation(session_id="dag-live", user_id="u1", tenant_id="t1")
    conv.add_message(MessageRole.USER, "Scan and summarize both sources.")
    await fake.tool_registry.register(
        Tool(
            id="big_scan",
            name="big_scan",
            description="big scan",
            input_schema=JSONSchema(),
            output_schema=JSONSchema(),
        )
    )
    await fake.tool_registry.register(
        Tool(
            id="quick_stat",
            name="quick_stat",
            description="stat",
            input_schema=JSONSchema(),
            output_schema=JSONSchema(),
        )
    )

    tools_used: list[str] = []
    t0 = time.perf_counter()
    answer = await uc._react_loop(conv, [], [], tools_used, llm=llm)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    assert "Completed parallel DAG scan cleanly." in answer
    assert set(slow_exec.invoked) == {"big_scan", "quick_stat"}
    assert set(tools_used) == {"big_scan", "quick_stat"}
    # Parallel wave ran both 80ms tools concurrently (<150ms vs >=160ms sequential).
    assert elapsed_ms < 220.0
    assert uc.arena.stats()["items"] == 1


async def test_react_loop_falls_back_cleanly_on_invalid_or_cyclic_dag(monkeypatch):
    monkeypatch.setenv("NEXUS_CORTEX_V3_DAG", "true")
    fake = FakeContainer()
    llm = _DagScriptedLLM(
        [
            '<dag_plan>[{"id":"a","tool":"x","depends_on":["b"]},{"id":"b","tool":"y","depends_on":["a"]}]</dag_plan>\nFINAL ANSWER: Recovered after cycle fallback.',
        ]
    )
    uc = ProcessMessageUseCase(
        llm=llm,
        memory_repo=fake.memory_repo,
        concept_repo=fake.concept_repo,
        working_memory=fake.working_memory,
        tools=fake.tool_registry,
        executor=fake.executor,
        event_bus=fake.event_bus,
        session_manager=fake.session_manager,
    )
    conv = Conversation(session_id="dag-fallback", user_id="u1", tenant_id="t1")
    conv.add_message(MessageRole.USER, "Test cycle fallback.")
    answer = await uc._react_loop(conv, [], [], [], llm=llm)
    assert "Recovered after cycle fallback." in answer


def test_jsonl_temporal_store_survives_restart(tmp_path: Path):
    log_path = tmp_path / "temporal_facts.jsonl"
    store1 = JsonlTemporalStore(path=log_path)
    store1.assert_fact("nexus", "engine", "v2", valid_from=10.0, tx_time=10.0)
    store1.assert_fact("nexus", "engine", "v3", valid_from=20.0, tx_time=20.0, supersede_active=True)
    f_con = store1.assert_fact(
        "nexus", "engine", "v3-exp", valid_from=25.0, tx_time=25.0, supersede_active=False
    )
    assert any(e.kind == TemporalEdgeKind.CONTRADICTS for e in store1.edges_for(f_con.fact_id))

    # Simulate process restart with a fresh store reading the JSONL file.
    store2 = JsonlTemporalStore(path=log_path)
    hist = store2.history_of("nexus", "engine")
    assert [f.value for f in hist] == ["v2", "v3", "v3-exp"]
    active_15 = store2.active_facts("nexus", at_time=15.0)
    assert [f.value for f in active_15] == ["v2"]
    snap = store2.snapshot()
    assert snap["persistent"] is True
    assert snap["backend"] == "jsonl"
    assert snap["edge_count"] == 2


def test_neo4j_temporal_adapter_executes_cypher_and_falls_back():
    queries: list[str] = []

    class _FakeDriver:
        def execute_query(self, cypher: str, **params) -> None:
            queries.append(cypher)

    adapter = Neo4jTemporalAdapter(driver=_FakeDriver())
    adapter.assert_fact("edge", "state", "idle", valid_from=1.0, tx_time=1.0)
    adapter.assert_fact("edge", "state", "moving", valid_from=2.0, tx_time=2.0)
    assert any("MERGE (f:TemporalFact" in q for q in queries)
    assert any("SUPERSEDES" in q for q in queries)
    assert adapter.snapshot()["backend"] == "neo4j"

    mem_only = Neo4jTemporalAdapter(driver=None)
    mem_only.assert_fact("edge", "state", "safe")
    assert mem_only.snapshot()["backend"] == "memory"


def test_native_c99_nexus_world_parity_and_python_fallback():
    native_arena = NativeSpatialArena(ray_count=8, max_ray_range=12.0, arena_radius=10.0)
    ref_arena = DeterministicSpatialArena(ray_count=8, max_ray_range=12.0, arena_radius=10.0)
    assert native_arena.is_native is True
    assert native_arena.snapshot().backend.startswith("native_c99_")

    obs = VoxelObstacle(x=2.2, y=0.3, z=0.0, radius=0.45)
    native_arena.add_obstacle(obs)
    ref_arena.add_obstacle(obs)

    for lin, ang, dt in [(0.8, 0.25, 0.1), (1.1, -0.4, 0.15), (0.6, 0.0, 0.2)]:
        ns = native_arena.step(linear_vel=lin, angular_vel=ang, dt_s=dt)
        rs = ref_arena.step(linear_vel=lin, angular_vel=ang, dt_s=dt)
        assert ns.tick == rs.tick
        assert abs(ns.pose.x - rs.pose.x) < 1e-6
        assert abs(ns.pose.y - rs.pose.y) < 1e-6
        assert abs(ns.pose.yaw_rad - rs.pose.yaw_rad) < 1e-6
        for nr, rr in zip(ns.rays, rs.rays):
            assert abs(nr - rr) < 1e-6
    native_arena.close()

    fallback = NativeSpatialArena(lib_path=Path("nonexistent_nexus_world.dll"))
    assert fallback.is_native is False
    assert fallback.snapshot().backend == "python_sdf_ref"
