"""API-layer tests for the phased robotics, simulation and deep-audit wiring."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from backend.main import app, nexus_top_level_error_handler
from backend.routers import rea
from nexus.application.autonomy.phase_gate import PhaseGate
from nexus.application.subcortex.dreaming.multi_physics import SimulationSpec, WorldSimulation
from nexus.application.subcortex.dreaming.simulate import WorldSimulationUseCase
from nexus.infrastructure.adapters.llm.nvidia_nim_provider import (
    NvidiaNimProvider,
    build_robot_training_prompt,
    robot_training_plan,
)
from tests.fakes import FakeMemoryRepository

client = TestClient(app)


def test_robot_scenarios_endpoint_is_read_only_and_pre_board_safe() -> None:
    response = client.get("/api/holo/robotics/scenarios")
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 3
    assert body["source"] == "nvidia_nim_provider"
    assert {item["id"] for item in body["scenarios"]} == {"goal_seeking", "obstacle_course", "precision_dock"}


def test_robot_rollout_endpoint_refuses_pre_board_requests() -> None:
    response = client.post("/api/holo/robotics/simulate", json={"scenario_id": "goal_seeking", "steps": 50})
    assert response.status_code == 200
    body = response.json()
    assert body["allowed"] is False
    assert body["phase"] == "pre_board"
    assert "hint" in body


def test_robot_scenarios_are_shared_with_the_nim_provider() -> None:
    assert len(NvidiaNimProvider.robot_training_scenarios()) == 3
    assert robot_training_plan("precision_dock")["domain"] == "robotics"
    assert "virtual episode" in build_robot_training_prompt("goal_seeking").lower()


def test_robot_simulation_solves_every_scenario_offline() -> None:
    engine = WorldSimulation()
    for scenario in NvidiaNimProvider.robot_training_scenarios():
        report = engine.run(SimulationSpec("robotics", scenario["id"], dict(scenario["params"]), steps=120))
        assert report.verified, scenario["id"]
        assert report.invariant.startswith("distance-to-goal")


def test_rea_audit_plan_cli_is_defensive_only() -> None:
    plan = rea._rea_audit_plan("frontend/holo.html")
    assert plan["mode"] == "defensive-static"
    assert plan["network_calls"] == 0
    assert plan["tools"]
    assert "no payload execution" in plan["guardrails"]


def test_deep_audit_endpoint_grades_a_bounded_scan() -> None:
    response = client.post(
        "/api/rea/deep-audit",
        json={"target": "src/nexus/application/tools/deep_audit.py", "max_files": 1},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["plan"]["target"].endswith("deep_audit.py")
    report = body["report"]
    assert report["verified"] is True
    assert report["security"]["framework"]["network_calls"] == 0
    assert report["quality"]["passed"] is True
    assert report["checksum"]


@pytest.mark.asyncio
async def test_world_simulation_use_case_refuses_pre_board_rollouts() -> None:
    gate = PhaseGate(now=lambda: datetime(2026, 11, 6, tzinfo=UTC), env={})
    use_case = WorldSimulationUseCase(FakeMemoryRepository(), phase_gate=gate)
    result = await use_case.run([SimulationSpec("physics", "oscillator", {}, steps=20)], persist=False)
    assert result["allowed"] is False
    assert result["phase"] == "pre_board"
    assert result["reports"] == []


@pytest.mark.asyncio
async def test_top_level_exception_handler_returns_a_redacted_recovery() -> None:
    request = Request({"type": "http", "method": "GET", "path": "/api/x", "headers": []})
    response = await nexus_top_level_error_handler(request, ModuleNotFoundError("boom token=supersecret"))
    assert response.status_code == 500
    payload = json.loads(response.body)
    assert payload["detail"] == "Internal workflow error"
    recovery = payload["recovery"]
    assert "supersecret" not in recovery["message"]
    assert recovery["recovery_id"]
    assert recovery["quality"]["passed"] is True
    assert recovery["heal"]["status"] in {"deferred", "completed"}
