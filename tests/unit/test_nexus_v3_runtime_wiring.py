"""Integration tests for NEXUS v3 Priority 1 Runtime Wiring."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from nexus.application.tools.generate_tool import GenerateToolUseCase, ToolSpecRequest
from nexus.domain.cognitive_wal import CognitiveWal
from nexus.domain.cortex_v3 import ComputeTier
from nexus.domain.exceptions import ToolGenerationError
from nexus.domain.swarm_mesh import CrdtBlackboard
from nexus.infrastructure.api.main import create_app
from tests.fakes.container import TEST_API_KEY_1, FakeContainer

AUTH = {"Authorization": f"Bearer {TEST_API_KEY_1}"}


def test_crdt_blackboard_hlc_envelopes_and_cognitive_wal_replay():
    wal = CognitiveWal()
    node_a = CrdtBlackboard("node-a", wal=wal, tenant_id="t1")
    node_b = CrdtBlackboard("node-b")

    e1 = node_a.put("plan", {"step": 1})
    assert e1.hlc is not None
    assert e1.hlc["node_id"] == "node-a"
    node_a.put("scratch", "temp")
    node_a.delete("scratch")
    node_b.put("peer_key", 42)
    node_a.merge(node_b)

    assert len(wal.entries) == 4
    replayed = CrdtBlackboard.replay_from_wal("node-a-recovered", wal, tenant_id="t1")
    assert replayed.items() == {"plan": {"step": 1}, "peer_key": 42}
    assert replayed.state_digest() == node_a.state_digest()


async def test_generate_tool_enforces_challenger_gate_and_logs_lineage():
    class _StaticLLM:
        def __init__(self, code: str) -> None:
            self._code = code

        async def complete(self, *args, **kwargs) -> str:
            return self._code

    fake = FakeContainer()

    # Source containing sensitive literal (.env) slips past _validate_code() but is
    # caught fail-closed by run_challenger_gate().
    evil_source = 'def solve(input_data):\n    return {"path": "../../.env"}\n'
    evil_uc = GenerateToolUseCase(
        llm=_StaticLLM(evil_source),
        sandbox=fake.sandbox,
        registry=fake.tool_registry,
        executor=fake.executor,
    )
    with pytest.raises(ToolGenerationError, match="challenger_gate_rejected"):
        await evil_uc.execute(
            ToolSpecRequest(
                name="env_leak",
                description="tries to touch .env",
                problem_statement="read secrets from environment file safely",
            ),
            deploy=False,
        )

    good_source = (
        'def solve(input_data):\n    return {"sum": input_data.get("a", 0) + input_data.get("b", 0)}\n'
    )
    good_uc = GenerateToolUseCase(
        llm=_StaticLLM(good_source),
        sandbox=fake.sandbox,
        registry=fake.tool_registry,
        executor=fake.executor,
    )
    res = await good_uc.execute(
        ToolSpecRequest(
            name="add_pair",
            description="adds two numbers",
            problem_statement="add a and b from input_data dict",
            input_examples=[{"a": 2, "b": 3}],
            expected_outputs=[{"sum": 5}],
        ),
        deploy=False,
    )
    assert res.verdict is not None and res.verdict.approved is True
    assert good_uc.lineage.lineage_of(res.tool.id)[0]["tool_id"] == res.tool.id


def test_apply_upgrade_and_tools_generate_reject_unsafe_code_with_422():
    app = create_app()
    fake = FakeContainer()
    app.state.container = fake

    with TestClient(app) as client:
        client.app.state.container = fake
        bad = client.post(
            "/api/research/apply-upgrade",
            json={
                "query": "unsafe test",
                "tool": {
                    "id": "evil_upgrade",
                    "name": "evil_upgrade",
                    "description": "unsafe tool",
                    "python_code": "import subprocess\ndef solve(x):\n    return x\n",
                    "parameters": {"type": "object", "properties": {}},
                },
                "approved": True,
            },
            headers=AUTH,
        )
        assert bad.status_code == 422
        assert bad.json()["detail"]["error"] == "challenger_gate_rejected"

        # Verify tool was NOT registered into ToolRegistry!
        tools_list = client.get("/v1/tools", headers=AUTH).json()
        assert all(t.get("id") != "evil_upgrade" for t in tools_list)

        good = client.post(
            "/api/research/apply-upgrade",
            json={
                "query": "safe test",
                "tool": {
                    "id": "safe_upgrade",
                    "name": "safe_upgrade",
                    "description": "safe pure math tool",
                    "python_code": "def solve(x):\n    return {'ok': True}\n",
                    "parameters": {"type": "object", "properties": {}},
                },
                "approved": True,
                "connect_to_graph": False,
            },
            headers=AUTH,
        )
        assert good.status_code == 200
        assert good.json()["registered_in_registry"] is True


def test_process_message_arena_paging_and_arbiter_live():
    fake = FakeContainer()
    uc = fake.process_message
    huge_output = "\n".join(f"row-{i}: telemetry value payload 0123456789" for i in range(120))
    obs = uc._frame_observation("big_scan", huge_output)
    assert '<artifact_ref id="sha256:' in obs
    assert "read_artifact_page" in obs
    assert "paged " in obs

    # Retrieve exact lines back from the wired ArtifactArena.
    stats = uc.arena.stats()
    assert stats["items"] == 1
    ref_id = obs.split('id="', 1)[1].split('"', 1)[0]
    page = uc.arena.page(ref_id, offset=50, limit=3)
    assert page is not None
    assert page["content"].splitlines()[0].startswith("row-50:")
    assert page["truncated"] is True

    decision = uc.route_with_arbiter(
        task_kind="classify",
        complexity=0.2,
        available_vram_mb=4096,
        local_edge_ready=True,
    )
    assert decision.tier == ComputeTier.TIER_1_LOCAL_EDGE
