"""Live workspace view collections API tests (GET /api/dashboard/workspace)."""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from nexus.infrastructure.api.main import create_app
from nexus.infrastructure.api.routes.dashboard import _workspace_state_root
from tests.fakes.container import TEST_API_KEY_1, TEST_API_KEY_2, FakeContainer

AUTH_1 = {"Authorization": f"Bearer {TEST_API_KEY_1}"}
AUTH_2 = {"Authorization": f"Bearer {TEST_API_KEY_2}"}


def _make_client(root: Path | None = None):
    app = create_app()
    fake = FakeContainer()
    if root is not None:
        fake.mcp_server.workspace_root = root
    app.state.container = fake
    client = TestClient(app, raise_server_exceptions=False)
    client.app.state.container = fake
    return client, fake


def _write_json(path: Path, payload: object) -> None:
    path.write_text(json.dumps(payload), encoding="utf-8")


@pytest.fixture
def workspace(tmp_path: Path):
    now = datetime.now(timezone.utc).isoformat()
    _write_json(
        tmp_path / "planning_state.json",
        {
            "plans": [
                {
                    "id": "plan-live-1",
                    "title": "Wire live dashboard",
                    "agent": "xenom",
                    "status": "in_progress",
                    "created_at": now,
                    "finished_at": "",
                    "steps": [
                        {"description": "Read live artifacts", "files": ["a.py"], "done": True},
                        {"description": "Ship the endpoint", "files": ["b.py"], "done": False},
                    ],
                },
                {
                    "id": "plan-done-2",
                    "title": "Finished plan",
                    "agent": "astra",
                    "status": "done",
                    "created_at": "2026-01-01T00:00:00+00:00",
                    "finished_at": "2026-01-02T00:00:00+00:00",
                    "steps": [{"description": "Done", "files": [], "done": True}],
                },
            ],
            "next_tick": 2,
        },
    )
    _write_json(
        tmp_path / "nexus_state.json",
        {
            "agents": {"astra": {"status": "idle"}},
            "tasks": [
                {
                    "id": "task-queue-1",
                    "title": "Queued MCP task",
                    "description": "From nexus_state.json",
                    "agent": "tron",
                    "status": "queued",
                    "priority": "high",
                    "updated_at": now,
                    "tags": ["mcp"],
                }
            ],
            "locks": {},
        },
    )
    _write_json(
        tmp_path / "agent_memory.json",
        {
            "chunks": [
                {
                    "id": "chunk-report-1",
                    "agent": "astra",
                    "kind": "report",
                    "text": "Security review: shell.exec bypasses approval gate",
                    "tags": ["security", "tools"],
                    "refs": ["src/nexus/infrastructure/adapters/sandbox.py"],
                    "created_at": now,
                },
                {
                    "id": "chunk-bridge-1",
                    "agent": "xenom",
                    "kind": "bridge",
                    "text": "bridge connect rejected: missing token",
                    "tags": ["audit", "bridge"],
                    "refs": [],
                    "created_at": now,
                },
            ],
            "next_tick": 2,
        },
    )
    _write_json(
        tmp_path / "consensus_state.json",
        {
            "proposals": [
                {
                    "id": "mcp-consensus-1",
                    "title": "Pending review",
                    "author": "tron",
                    "files": ["src/nexus/domain/foo.py"],
                    "status": "in_review",
                    "reviews": {"astra": {"verdict": "request_changes", "note": "needs tests"}},
                    "created_at": now,
                }
            ],
            "next_tick": 1,
        },
    )
    client, fake = _make_client(tmp_path)
    fake.history_store.create_session(
        "u1",
        "t1",
        title="Live session",
        model="test-model",
        messages=[
            {
                "id": "m1",
                "role": "user",
                "content": "Search the web for qdrant snapshots",
                "timestamp": now,
            },
            {
                "id": "m2",
                "role": "assistant",
                "content": "Found the Qdrant snapshot API.",
                "timestamp": now,
                "model": "test-model",
                "tools_used": ["web_search"],
            },
        ],
    )
    fake.ai_feedback_store.record(
        tenant_id="t1",
        user_id="u1",
        session_id="sess-1",
        response_id="resp-1",
        rating=-1,
        stars=1,
        comment="Wrong answer",
    )
    asyncio.run(fake.autonomy_policy.grant_approval("shell.exec", "ceo", "t1"))
    return client, fake, now


def test_workspace_route_requires_authentication():
    client, _fake = _make_client()
    assert client.get("/api/dashboard/workspace").status_code == 401


def test_workspace_collections_are_derived_from_live_artifacts(workspace):
    client, _fake, _now = workspace
    response = client.get("/api/dashboard/workspace", headers=AUTH_1)
    assert response.status_code == 200
    body = response.json()

    assert body["identity"]["user_id"] == "u1"
    assert body["identity"]["tenant_id"] == "t1"
    assert body["generated_at"]

    # Tasks come from planning_state.json + nexus_state.json.
    task_ids = {task["id"] for task in body["tasks"]}
    assert {"plan-live-1", "plan-done-2", "task-queue-1"} <= task_ids
    live_plan = next(t for t in body["tasks"] if t["id"] == "plan-live-1")
    assert live_plan["status"] == "in_progress"
    assert live_plan["agentId"] == "ops"
    assert "Step 2/2" in live_plan["description"]

    # Findings come from memory reports, open consensus reviews, negative feedback.
    finding_ids = {finding["id"] for finding in body["findings"]}
    assert "find-mem-chunk-report-1" in finding_ids
    assert "find-cons-mcp-consensus-1" in finding_ids
    assert any(fid.startswith("find-fb-") for fid in finding_ids)
    report_finding = next(f for f in body["findings"] if f["id"] == "find-mem-chunk-report-1")
    assert report_finding["severity"] == "high"
    assert report_finding["target"] == "src/nexus/infrastructure/adapters/sandbox.py"

    # Tool executions + LLM recordings come from chat history.
    executions = body["tool_executions"]
    assert len(executions) == 1
    assert executions[0]["tool"] == "web_search"
    assert executions[0]["category"] == "Web"
    assert executions[0]["agentId"] == "main"
    assert executions[0]["status"] == "success"

    recordings = body["llm_recordings"]
    assert len(recordings) == 1
    assert recordings[0]["model"] == "test-model"
    assert recordings[0]["status"] == "completed"
    assert recordings[0]["userPrompt"].startswith("Search the web")
    assert recordings[0]["response"].startswith("Found the Qdrant")
    assert recordings[0]["promptTokens"] > 0
    assert recordings[0]["completionTokens"] > 0

    # Logs come from agent memory chunks (with derived levels/sources).
    logs = body["logs"]
    assert any(log["id"] == "log-mem-chunk-report-1" for log in logs)
    bridge_log = next(log for log in logs if log["id"] == "log-mem-chunk-bridge-1")
    assert bridge_log["level"] == "error"
    assert bridge_log["source"] == "system"

    # Traffic series/summaries cover all four dashboard ranges.
    traffic = body["traffic"]
    assert set(traffic["series"]) == {"1h", "6h", "24h", "7d"}
    assert set(traffic["summaries"]) == {"1h", "6h", "24h", "7d"}
    assert len(traffic["series"]["24h"]) == 12
    assert traffic["summaries"]["24h"]["requests"] >= 2

    # Approvals + notifications reflect autonomy policy state.
    approvals = body["approvals"]
    assert any(a["action"] == "shell.exec" and a["status"] == "approved" for a in approvals)
    assert any(n["source"] == "findings" and not n["read"] for n in body["notifications"])
    assert any(n["source"] == "autonomy" for n in body["notifications"])


def test_workspace_collections_are_scoped_per_identity(workspace):
    client, _fake, _now = workspace
    other = client.get("/api/dashboard/workspace", headers=AUTH_2)
    assert other.status_code == 200
    body = other.json()
    assert body["identity"]["user_id"] != "u1"
    # History-derived collections must not leak across identities.
    assert body["tool_executions"] == []
    assert body["llm_recordings"] == []
    assert body["traffic"]["summaries"]["24h"]["requests"] == 0


def test_workspace_collections_are_empty_for_fresh_workspace(tmp_path: Path):
    client, _fake = _make_client(tmp_path)
    response = client.get("/api/dashboard/workspace", headers=AUTH_1)
    assert response.status_code == 200
    body = response.json()
    assert body["tasks"] == []
    assert body["findings"] == []
    assert body["tool_executions"] == []
    assert body["llm_recordings"] == []
    assert body["logs"] == []
    assert body["approvals"] == []
    assert body["notifications"] == []
    assert body["traffic"]["summaries"]["24h"]["requests"] == 0


def test_workspace_state_root_falls_back_to_repo_root():
    class _Bare:
        mcp_server = None

    root = _workspace_state_root(_Bare())  # type: ignore[arg-type]
    assert (root / "planning_state.json").exists()
