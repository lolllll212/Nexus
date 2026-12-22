"""Tests for NEXUS v3.0 Sprints 4-5: Temporal Graph, HLC CRDT, Replay, SpatialArena, EmbodimentPort."""

from __future__ import annotations

import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from nexus.domain.ports.embodiment import ActuatorCommand, VoxelObstacle
from nexus.domain.subcortex_v3 import (
    CausalCrdtLog,
    CounterfactualReplayEngine,
    ExecutionTrace,
    TemporalEdgeKind,
    TemporalHypergraph,
)
from nexus.infrastructure.adapters.spatial import (
    DeterministicSpatialArena,
    SafetyWatchdogEmbodiment,
)
from nexus.infrastructure.api.main import create_app
from tests.fakes.container import TEST_API_KEY_1, FakeContainer

AUTH = {"Authorization": f"Bearer {TEST_API_KEY_1}"}


def test_temporal_hypergraph_versions_contradicts_corroborates_and_decays():
    g = TemporalHypergraph()
    f1 = g.assert_fact(
        "nexus", "kernel_version", "2.0", valid_from=100.0, tx_time=100.0, epistemic_weight=0.9
    )
    f2 = g.assert_fact(
        "nexus", "kernel_version", "2.0", valid_from=110.0, tx_time=110.0, epistemic_weight=0.8
    )
    assert any(e.kind == TemporalEdgeKind.CORROBORATES for e in g.edges_for(f2.fact_id))

    f3 = g.assert_fact(
        "nexus",
        "kernel_version",
        "3.0",
        valid_from=200.0,
        tx_time=200.0,
        supersede_active=True,
    )
    assert any(e.kind == TemporalEdgeKind.SUPERSEDES for e in g.edges_for(f3.fact_id))
    assert [f.value for f in g.active_facts("nexus", at_time=150.0)] == ["2.0", "2.0"]
    assert [f.value for f in g.active_facts("nexus", at_time=250.0)] == ["3.0"]

    f4 = g.assert_fact(
        "nexus",
        "kernel_version",
        "3.1-beta",
        valid_from=210.0,
        tx_time=210.0,
        supersede_active=False,
    )
    assert any(e.kind == TemporalEdgeKind.CONTRADICTS for e in g.edges_for(f4.fact_id))
    # Exponential epistemic decay decreases weight over time.
    assert f1.weight_at(100.0 + 86_400.0 * 30.0) < f1.weight_at(100.0)


def test_hlc_causal_crdt_log_converges_across_offline_nodes():
    laptop = CausalCrdtLog("laptop")
    edge_robot = CausalCrdtLog("robot")

    laptop.append("workspace", "theme", "aurora")
    laptop.append("workspace", "mode", "plan")
    edge_robot.append("workspace", "sensor_hz", 20)
    edge_robot.append("workspace", "temp_key", "drop_me")
    edge_robot.append("workspace", "temp_key", None, deleted=True)

    # Diverged offline; now sync bidirectionally.
    ops_from_robot = edge_robot.delta_since(None)
    ops_from_laptop = laptop.delta_since(None)
    assert laptop.merge(ops_from_robot) == 3
    assert edge_robot.merge(ops_from_laptop) == 2
    # Idempotent re-merge applies zero duplicate ops.
    assert laptop.merge(ops_from_robot) == 0

    assert laptop.materialize("workspace") == edge_robot.materialize("workspace")
    assert laptop.materialize("workspace") == {"theme": "aurora", "mode": "plan", "sensor_hz": 20}


def test_counterfactual_replay_distills_procedural_habits():
    engine = CounterfactualReplayEngine()
    traces = [
        ExecutionTrace(
            "t1",
            "repo_audit",
            ("read", "grep", "read"),
            repair_count=2,
            tokens_used=9500,
            succeeded=True,
            latency_ms=2400,
        ),
        ExecutionTrace(
            "t2",
            "repo_audit",
            ("grep", "read"),
            repair_count=0,
            tokens_used=2200,
            succeeded=True,
            latency_ms=600,
        ),
        ExecutionTrace(
            "t3",
            "broken_only",
            ("bad_tool",),
            repair_count=3,
            tokens_used=4000,
            succeeded=False,
            latency_ms=1000,
        ),
    ]
    candidates = engine.select_replay_candidates(traces)
    assert {c.trace_id for c in candidates} == {"t1", "t3"}

    habits = engine.distill_from_traces(traces)
    assert len(habits) == 1
    assert habits[0].intent_signature == "repo_audit"
    assert habits[0].tool_chain == ("grep", "read")
    assert habits[0].estimated_token_savings == 7300
    assert engine.lookup_habit("repo_audit") is not None


def test_spatial_arena_raycasts_and_watchdog_safety():
    arena = DeterministicSpatialArena(ray_count=8, max_ray_range=12.0, arena_radius=10.0)
    arena.add_obstacle(VoxelObstacle(x=2.0, y=0.0, z=0.0, radius=0.5))
    snap0 = arena.snapshot()
    # Ray 0 points along +X straight at obstacle at x=2.0 (radius 0.5 -> hit near 1.5).
    assert 1.4 <= snap0.rays[0] <= 1.6

    snap1 = arena.step(linear_vel=1.0, angular_vel=0.0, dt_s=0.2)
    assert snap1.tick == 1
    assert snap1.pose.x > 0.15

    wd = SafetyWatchdogEmbodiment(max_linear_vel=1.0, max_angular_vel=1.5, deadman_timeout_s=0.1)
    clamped = wd.apply_command(ActuatorCommand(linear_vel=5.0, angular_vel=-4.0))
    assert clamped.accepted is True
    assert clamped.clamped_linear_vel == 1.0
    assert clamped.clamped_angular_vel == -1.5
    assert clamped.reason == "clamped_to_bounds"

    time.sleep(0.15)
    expired = wd.check_deadman()
    assert expired.accepted is False
    assert expired.clamped_linear_vel == 0.0
    assert expired.reason.startswith("deadman_timeout_")

    wd.engage_estop()
    assert wd.apply_command(ActuatorCommand(0.5, 0.0)).estop_engaged is True
    wd.reset_estop()
    assert wd.apply_command(ActuatorCommand(0.5, 0.0)).accepted is True


def test_kernel_v3_sprint_4_5_routes_and_spatial_ws_stream():
    app = create_app()
    fake = FakeContainer()
    app.state.container = fake

    with TestClient(app) as client:
        client.app.state.container = fake

        f1 = client.post(
            "/api/kernel/subcortex/facts",
            json={"subject": "robot", "predicate": "mode", "value": "standby"},
            headers=AUTH,
        )
        assert f1.status_code == 200
        f2 = client.post(
            "/api/kernel/subcortex/facts",
            json={"subject": "robot", "predicate": "mode", "value": "patrol"},
            headers=AUTH,
        )
        assert f2.status_code == 200
        assert any(e["kind"] == "SUPERSEDES" for e in f2.json()["edges"])

        c1 = client.post(
            "/api/kernel/crdt/append",
            json={"collection": "mesh", "key": "status", "value": "online"},
            headers=AUTH,
        )
        assert c1.status_code == 200
        st = client.get("/api/kernel/crdt/state/mesh", headers=AUTH)
        assert st.status_code == 200
        assert st.json()["state"]["status"] == "online"

        cmd = client.post(
            "/api/kernel/embodiment/command",
            json={"linear_vel": 9.9, "angular_vel": 0.0},
            headers=AUTH,
        )
        assert cmd.status_code == 200
        assert cmd.json()["clamped_linear_vel"] == 1.5

        with client.websocket_connect("/ws/kernel") as ws:
            assert ws.receive_json()["type"] == "welcome"
            ws.send_json({"type": "subscribe", "id": 10, "topic": "spatial"})
            assert ws.receive_json()["topic"] == "spatial"
            ws.send_json(
                {
                    "type": "rpc",
                    "id": 11,
                    "method": "spatial.step",
                    "params": {"linear_vel": 0.8, "dt_s": 0.2},
                }
            )
            ev = ws.receive_json()
            assert ev["type"] == "event"
            assert ev["topic"] == "spatial"
            assert "rays" in ev["payload"]
            res = ws.receive_json()
            assert res["type"] == "rpc_result"
            assert res["result"]["snapshot"]["tick"] >= 1
