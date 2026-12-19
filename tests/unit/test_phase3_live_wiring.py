"""Integration tests verifying Phase 3 live wiring across ledger, swarm, and graph search."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nexus.application.analysis.smt import SMT_AVAILABLE
from nexus.application.swarm.swarm import (
    CreateSwarmUseCase,
    RegisterAgentUseCase,
    SwarmCoordinatorUseCase,
)
from nexus.domain.cognitive_wal import CognitiveWal
from nexus.infrastructure.adapters.execution import extended_tools
from nexus.infrastructure.adapters.execution.extended_tools import (
    _ledger_append,
    _ledger_recall,
    _memory_graph_query,
)
from nexus.infrastructure.adapters.swarm.repositories import (
    InMemoryAgentRepository,
    InMemorySwarmRepository,
)
from nexus.infrastructure.api.main import create_app
from tests.fakes.container import TEST_API_KEY_1, FakeContainer


class _EchoRunner:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    async def run_agent(self, agent: Any, task: str, tenant_id: str) -> str:
        self.calls.append((agent.id, task))
        return f"reply:{agent.name}"


async def test_swarm_coordinator_and_route_emit_crdt_digest_and_tickets() -> None:
    agent_repo = InMemoryAgentRepository()
    swarm_repo = InMemorySwarmRepository()
    reg = RegisterAgentUseCase(agent_repo)
    leader = await reg.execute("lead", "t1", "u1", "Lead", role="leader", tools=["read_file", "grep"])
    w1 = await reg.execute("w1", "t1", "u1", "W1", tools=["read_file"])
    w2 = await reg.execute("w2", "t1", "u1", "W2", tools=["grep", "run_shell"])
    swarm = await CreateSwarmUseCase(swarm_repo, agent_repo).execute(
        "team", "t1", "u1", leader.id, [w1.id, w2.id]
    )

    runner = _EchoRunner()
    result = await SwarmCoordinatorUseCase(swarm_repo, agent_repo, runner).run(swarm, "ship it", "t1")
    assert result.final_response == "reply:lead"
    assert len(result.blackboard_digest) == 64
    assert set(result.ticket_digests.keys()) == {leader.id, w1.id, w2.id}
    assert all(len(d) == 64 for d in result.ticket_digests.values())

    # Route exposes the new fields while staying backward-compatible.
    app = create_app()
    fake = FakeContainer()
    app.state.container = fake
    with TestClient(app) as client:
        headers = {"Authorization": f"Bearer {TEST_API_KEY_1}"}
        a_lead = client.post(
            "/v1/agents",
            json={"name": "lead", "role": "leader", "system_prompt": "lead"},
            headers=headers,
        ).json()
        a_w = client.post(
            "/v1/agents",
            json={"name": "worker", "role": "worker", "system_prompt": "work"},
            headers=headers,
        ).json()
        created = client.post(
            "/v1/swarms",
            json={"name": "mesh", "leader_id": a_lead["id"], "worker_ids": [a_w["id"]]},
            headers=headers,
        ).json()
        ran = client.post(
            f"/v1/swarms/{created['id']}/run",
            json={"task": "hello mesh"},
            headers=headers,
        )
        assert ran.status_code == 200, ran.text
        body = ran.json()
        assert len(body["blackboard_digest"]) == 64
        assert set(body["ticket_digests"].keys()) == {a_lead["id"], a_w["id"]}


async def test_ledger_append_and_recall_wal_chain_and_smt_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NEXUS_WORKSPACE_ROOT", str(tmp_path))
    db_rel = "state/test_ledger.sqlite"

    r0 = await _ledger_append({"kind": "obs", "payload": {"n": 1}, "db_path": db_rel})
    assert "error" not in r0
    assert r0["wal_seq"] == 0
    assert len(r0["wal_merkle_root"]) == 64

    if SMT_AVAILABLE:
        bad = await _ledger_append(
            {
                "kind": "code_patch",
                "payload": {"path": "bad.py", "code": "def f(a, b):\n    return a / b\n"},
                "verify_smt": True,
                "db_path": db_rel,
            }
        )
        assert bad.get("smt_rejected") is True
        assert "SMT rejected" in bad["error"]

        good = await _ledger_append(
            {
                "kind": "code_patch",
                "payload": {
                    "path": "good.py",
                    "code": "def f(a, b):\n    if b == 0:\n        return 0\n    return a / b\n",
                },
                "verify_smt": True,
                "db_path": db_rel,
            }
        )
        assert "error" not in good
        assert good["proof_status"] == "verified"
        assert good["wal_seq"] == 1

    verified = await _ledger_recall({"mode": "wal_verify", "proof_for_seq": 0, "db_path": db_rel})
    assert verified["valid"] is True
    assert verified["merkle_root"] == (good["wal_merkle_root"] if SMT_AVAILABLE else r0["wal_merkle_root"])
    proof = [(side, sib) for side, sib in verified["merkle_proof"]]
    assert CognitiveWal.verify_merkle_proof(verified["entry_hash"], proof, verified["merkle_root"]) is True

    # Tampering with the sibling WAL JSONL must be detected by mode=wal_verify.
    wal_path = tmp_path / "state" / "test_ledger.sqlite.wal.jsonl"
    lines = wal_path.read_text(encoding="utf-8").splitlines()
    row = json.loads(lines[0])
    row["payload_json"] = '{"n":999}'
    lines[0] = json.dumps(row)
    wal_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    tampered = await _ledger_recall({"mode": "wal_verify", "db_path": db_rel})
    assert tampered["valid"] is False
    assert "hash mismatch" in tampered["error"]


@dataclass
class _FakeConcept:
    id: str
    label: str
    concept_type: str
    properties: dict[str, Any]


@dataclass
class _FakeConn:
    source_id: str
    target_id: str
    connection_type: str
    weight: float


class _FakeConceptRepo:
    def __init__(self) -> None:
        self._nodes = {
            "root": _FakeConcept("root", "Root", "topic", {"embedding": [1.0, 0.0]}),
            "hop1_low": _FakeConcept("hop1_low", "Hop1Low", "topic", {"embedding": [0.0, 1.0]}),
            "hop1_high": _FakeConcept("hop1_high", "Hop1High", "topic", {"embedding": [1.0, 0.0]}),
            "hop2": _FakeConcept("hop2", "Hop2", "topic", {"embedding": [0.0, 1.0]}),
        }
        self._edges = [
            _FakeConn("root", "hop1_low", "related", 0.9),
            _FakeConn("root", "hop1_high", "related", 0.9),
            _FakeConn("hop1_low", "hop2", "related", 0.8),
        ]

    async def get(self, concept_id: str, tenant_id: str = "default") -> _FakeConcept | None:
        return self._nodes.get(concept_id)

    async def find_by_label(
        self, label: str, limit: int = 1, tenant_id: str = "default"
    ) -> list[_FakeConcept]:
        return [c for c in self._nodes.values() if c.label.lower() == label.lower()][:limit]

    async def get_memories(self, concept_id: str, tenant_id: str = "default") -> list[Any]:
        return []

    async def get_connections(
        self, concept_id: str, min_weight: float = 0.0, tenant_id: str = "default"
    ) -> list[_FakeConn]:
        return [
            e
            for e in self._edges
            if (e.source_id == concept_id or e.target_id == concept_id) and e.weight >= min_weight
        ]


async def test_memory_graph_query_uses_hybrid_kernel_ranking(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(extended_tools, "get_concept_repository", lambda: _FakeConceptRepo())

    # Graph-only mode ranks 1-hop neighbors above 2-hop neighbor.
    graph_only = await _memory_graph_query({"concept_id": "root", "depth": 2})
    assert graph_only["ranker"]["implementation"] == "hybrid_vector_csr_graph"
    ids_graph = [n["id"] for n in graph_only["neighbors"]]
    assert ids_graph[-1] == "hop2"
    assert all("hybrid_score" in n for n in graph_only["neighbors"])

    # Hybrid mode boosts hop1_high above hop1_low using dense query_vector.
    hybrid = await _memory_graph_query(
        {
            "concept_id": "root",
            "depth": 2,
            "query_vector": [1.0, 0.0],
            "vector_weight": 0.6,
        }
    )
    assert hybrid["neighbors"][0]["id"] == "hop1_high"
    assert hybrid["neighbors"][0]["hybrid_score"] > hybrid["neighbors"][1]["hybrid_score"]
