"""Tests for NEXUS v3.0 Sprints 1-3: DAG, Arena, Arbiter, Evolution Gate, and /ws/kernel."""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from nexus.application.cortex.dag_executor import ParallelDagExecutor
from nexus.domain.cortex_v3 import (
    ArbiterRequest,
    ArtifactArena,
    ComputeTier,
    DagNode,
    DagValidationError,
    ExecutionDag,
    TieredComputeArbiter,
    resolve_params,
)
from nexus.domain.evolution import (
    CapabilityManifest,
    SkillLineageLedger,
    analyze_source_taint,
    run_challenger_gate,
    validate_manifest,
)
from nexus.infrastructure.api.main import create_app
from nexus.infrastructure.api.routes.kernel_ws import get_kernel_arena
from tests.fakes.container import TEST_API_KEY_1, FakeContainer

AUTH = {"Authorization": f"Bearer {TEST_API_KEY_1}"}


def test_dag_waves_cycle_detection_and_edge_resolution():
    dag = ExecutionDag(
        nodes=(
            DagNode(id="search_a", tool="web_search", params={"q": "a"}),
            DagNode(id="search_b", tool="grep", params={"pattern": "b"}),
            DagNode(
                id="synth", tool="summarize", params={"raw": "$search_a.stdout", "extra": "$search_b.output"}
            ),
        )
    )
    waves = dag.parallel_waves()
    assert len(waves) == 2
    assert {n.id for n in waves[0]} == {"search_a", "search_b"}
    assert [n.id for n in waves[1]] == ["synth"]

    resolved = resolve_params(waves[1][0].params, {"search_a": "hello", "search_b": "world"})
    assert resolved == {"raw": "hello", "extra": "world"}

    cyclic = ExecutionDag(
        nodes=(
            DagNode(id="a", tool="t", depends_on=("b",)),
            DagNode(id="b", tool="t", depends_on=("a",)),
        )
    )
    with pytest.raises(DagValidationError, match="cycle"):
        cyclic.parallel_waves()


async def test_parallel_dag_executor_runs_wave_concurrently_and_pages_arena():
    arena = ArtifactArena(max_total_bytes=1024 * 1024)
    executor = ParallelDagExecutor(arena=arena, inline_limit_chars=200)
    big_payload = "\n".join(f"line-{i} payload data" for i in range(120))

    async def invoker(tool: str, params: dict):
        if tool == "slow_read":
            await asyncio.sleep(0.08)
            return big_payload
        if tool == "combine":
            return f"len={len(params['body'])}"
        return "ok"

    dag = ExecutionDag(
        nodes=(
            DagNode(id="n1", tool="slow_read"),
            DagNode(id="n2", tool="slow_read"),
            DagNode(id="n3", tool="slow_read"),
            DagNode(id="final", tool="combine", params={"body": "$n1.output"}),
        )
    )
    t0 = time.perf_counter()
    report = await executor.execute(dag, invoker)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    assert report.all_ok is True
    assert report.wave_count == 2
    assert report.max_parallelism == 3
    # 3x 80ms sleeps ran concurrently, well under sequential 240ms.
    assert elapsed_ms < 210.0

    n1 = report.node_results[0]
    assert n1.artifact_ref is not None
    assert '<artifact_ref id="sha256:' in n1.prompt_digest
    page = arena.page(n1.artifact_ref.ref_id, offset=10, limit=5)
    assert page is not None
    assert page["content"].splitlines()[0] == "line-10 payload data"
    assert page["truncated"] is True


def test_tiered_compute_arbiter_respects_vram_and_breakers():
    arb = TieredComputeArbiter()
    assert (
        arb.route(ArbiterRequest(task_kind="regex", complexity=0.05)).tier == ComputeTier.TIER_0_DETERMINISTIC
    )
    assert (
        arb.route(
            ArbiterRequest(
                task_kind="classify", complexity=0.2, available_vram_mb=4096, local_edge_ready=True
            )
        ).tier
        == ComputeTier.TIER_1_LOCAL_EDGE
    )
    assert (
        arb.route(
            ArbiterRequest(task_kind="classify", complexity=0.2, available_vram_mb=512, local_edge_ready=True)
        ).tier
        == ComputeTier.TIER_2_CLOUD_FAST
    )
    frontier = arb.route(
        ArbiterRequest(
            task_kind="architecture",
            complexity=0.9,
            open_models=frozenset({"meta/llama-3.3-70b-instruct"}),
        )
    )
    assert frontier.tier == ComputeTier.TIER_3_FRONTIER
    assert frontier.model_hint != "meta/llama-3.3-70b-instruct"


def test_evolution_manifest_challenger_gate_and_lineage():
    bad_manifest = CapabilityManifest(
        tool_name="evil",
        allowed_fs_globs=("**/.env",),
        allowed_egress_domains=("127.0.0.1",),
        allow_subprocess=True,
    )
    issues = validate_manifest(bad_manifest)
    assert len(issues) >= 3

    bad_source = "import ctypes\nimport socket\ndef run():\n    return ().__class__.__subclasses__()\n"
    taint = analyze_source_taint(bad_source)
    assert len(taint) >= 3

    good_manifest = CapabilityManifest(
        tool_name="math_norm",
        allowed_fs_globs=("workspace/data/*.json",),
        allowed_egress_domains=("api.example.com",),
    )
    good_source = "def solve(x):\n    return round(float(x), 4)\n"
    verdict_bad = run_challenger_gate(bad_source, bad_manifest)
    assert verdict_bad.approved is False
    verdict_good = run_challenger_gate(good_source, good_manifest)
    assert verdict_good.approved is True
    assert verdict_good.risk_score == 0.0

    ledger = SkillLineageLedger(min_invocations_for_deprecation=3, max_error_rate=0.5)
    ledger.register("norm_v1", version="1.0.0")
    ledger.register("norm_v2", version="2.0.0", parent_id="norm_v1")
    for _ in range(3):
        ledger.record_invocation("norm_v2", ok=False, latency_ms=12.0, feedback_score=0.1)
    assert [r["tool_id"] for r in ledger.lineage_of("norm_v2")] == ["norm_v2", "norm_v1"]
    assert ledger.deprecation_candidates()[0]["tool_id"] == "norm_v2"


def test_kernel_rest_and_multiplexed_ws():
    app = create_app()
    fake = FakeContainer()
    app.state.container = fake
    ref = get_kernel_arena().put("alpha\nbeta\ngamma\ndelta")

    with TestClient(app) as client:
        client.app.state.container = fake
        status = client.get("/api/kernel/status", headers=AUTH)
        assert status.status_code == 200
        assert status.json()["kernel_version"] == "3.0.0-alpha"

        plan = client.post(
            "/api/kernel/dag/plan",
            json={
                "nodes": [
                    {"id": "a", "tool": "grep"},
                    {"id": "b", "tool": "read_file"},
                    {"id": "c", "tool": "summarize", "params": {"x": "$a.stdout"}},
                ]
            },
            headers=AUTH,
        )
        assert plan.status_code == 200
        assert plan.json()["wave_count"] == 2
        assert plan.json()["max_parallelism"] == 2

        paged = client.get(f"/api/kernel/arena/{ref.ref_id}?offset=1&limit=2", headers=AUTH)
        assert paged.status_code == 200
        assert paged.json()["content"] == "beta\ngamma"

        arb = client.post(
            "/api/kernel/arbiter/route", json={"task_kind": "regex", "complexity": 0.05}, headers=AUTH
        )
        assert arb.status_code == 200
        assert arb.json()["tier"] == 0

        evo_bad = client.post(
            "/api/kernel/evolution/validate",
            json={"tool_name": "x", "source": "import subprocess\n", "allow_subprocess": True},
            headers=AUTH,
        )
        assert evo_bad.status_code == 200
        assert evo_bad.json()["verdict"]["approved"] is False

        with client.websocket_connect("/ws/kernel") as ws:
            welcome = ws.receive_json()
            assert welcome["type"] == "welcome"
            ws.send_json({"type": "ping", "id": 1})
            assert ws.receive_json()["type"] == "pong"
            ws.send_json({"type": "subscribe", "id": 2, "topic": "swarm"})
            assert ws.receive_json()["topic"] == "swarm"
            ws.send_json({"type": "publish", "id": 3, "topic": "swarm", "payload": {"msg": "hi"}})
            event = ws.receive_json()
            assert event["type"] == "event"
            assert event["payload"] == {"msg": "hi"}
            pub_ack = ws.receive_json()
            assert pub_ack["type"] == "published"
            assert pub_ack["delivered"] == 1
            ws.send_json({"type": "rpc", "id": 4, "method": "kernel.status"})
            rpc_res = ws.receive_json()
            assert rpc_res["type"] == "rpc_result"
            assert "arena" in rpc_res["result"]
