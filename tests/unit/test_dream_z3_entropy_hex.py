"""Tests for Plan 2: Z3 SMT extensions, spectral entropy, Dream recovery, pure domain entities, and APIs."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from nexus.application.analysis.smt import SMT_AVAILABLE, prove_source
from nexus.application.analysis.spectral import (
    EntanglementReport,
    compare_coupling,
    entanglement_report,
    participation_ratio,
    renyi_entropy_bits,
    shannon_entropy_bits,
    text_entropy_bits,
)
from nexus.application.subcortex.dreaming.compress import CompressionUseCase
from nexus.application.subcortex.dreaming.consolidate import ConsolidationUseCase
from nexus.application.subcortex.dreaming.simulate import SimulationUseCase
from nexus.domain.entities.concept import Concept, SynapticConnection
from nexus.domain.entities.memory import Memory, MemoryType
from nexus.domain.entities.process import ProcessInfo, ProcessSpawnRequest, ProcessStatus
from nexus.domain.value_objects.synapse import ConnectionType, SynapseConfig
from nexus.domain.value_objects.trust_certificate import Verdict


class _MemRepo:
    def __init__(self) -> None:
        self.stored: list[Memory] = []

    async def store(self, memory: Memory, tenant_id: str = "default") -> None:
        self.stored.append(memory)


class _WorkingMem:
    def __init__(self) -> None:
        self.items: dict[str, object] = {}

    async def set(self, key: str, value: object, ttl_seconds: int = 3600) -> None:
        self.items[key] = value


class _DummySandbox:
    async def run_project(self, files: dict, test_command: str = "", timeout: int = 60) -> dict:
        return {"output": "1 passed"}


class _ConceptRepo:
    def __init__(self, concepts: list[Concept], conns: list[SynapticConnection]) -> None:
        self.concepts = concepts
        self.conns = conns
        self.upserts = 0

    async def find_by_label(self, query: str, limit: int = 200, tenant_id: str = "default") -> list[Concept]:
        return list(self.concepts)[:limit]

    async def get_connections(
        self, concept_id: str, min_weight: float = 0.0, tenant_id: str = "default"
    ) -> list[SynapticConnection]:
        return [c for c in self.conns if c.source_id == concept_id and c.weight >= min_weight]

    async def upsert_connection(self, conn: SynapticConnection, tenant_id: str = "default") -> None:
        self.upserts += 1


# ── Z3 SMT upgrades ─────────────────────────────────────────────────────── #


@pytest.mark.skipif(not SMT_AVAILABLE, reason="z3-solver unavailable")
def test_smt_chained_compare_local_binding_sqrt_log_and_bounds() -> None:
    src_chained = "def norm(x, n):\n" "    if 0 < n < 10:\n" "        return x / n\n" "    return 0\n"
    r_chained = prove_source("c.py", src_chained)
    assert len(r_chained.findings) == 1
    assert r_chained.findings[0].status is Verdict.PROVED

    src_local = (
        "def avg(total, xs):\n"
        "    n = len(xs)\n"
        "    if n == 0:\n"
        "        return 0\n"
        "    return total / n\n"
    )
    r_local = prove_source("l.py", src_local)
    assert r_local.findings[0].kind == "div_by_zero"
    assert r_local.findings[0].status is Verdict.PROVED

    src_domain = (
        "import math\n"
        "def safe(x, y):\n"
        "    if x < 0 or y <= 0:\n"
        "        raise ValueError\n"
        "    return math.sqrt(x) + math.log(y)\n"
    )
    r_domain = prove_source("d.py", src_domain)
    assert r_domain.by_kind["sqrt_domain"]["proved"] == 1
    assert r_domain.by_kind["log_domain"]["proved"] == 1
    assert r_domain.proved_rate == 1.0
    assert r_domain.obligation_entropy_bits == 0.0

    src_bounds = (
        "def pick(xs, i):\n" "    if 0 <= i < len(xs):\n" "        return xs[i]\n" "    return None\n"
    )
    r_bounds = prove_source("b.py", src_bounds)
    assert r_bounds.by_kind["index_bounds"]["proved"] == 1

    src_bad_bounds = (
        "def pick_bad(xs, i):\n" "    if len(xs) > 0:\n" "        return xs[i]\n" "    return None\n"
    )
    r_bad = prove_source("bb.py", src_bad_bounds)
    assert r_bad.by_kind["index_bounds"]["unknown"] == 1
    assert r_bad.obligation_entropy_bits == 0.0


# ── Spectral & text entropy helpers ─────────────────────────────────────── #


def test_entropy_helpers_and_compare_coupling() -> None:
    assert shannon_entropy_bits([]) == 0.0
    assert abs(shannon_entropy_bits([1, 1, 1, 1]) - 2.0) < 1e-6
    assert text_entropy_bits("spam spam spam spam") == 0.0
    assert text_entropy_bits("alpha beta gamma delta") > 1.9

    mat = np.eye(4)
    assert abs(renyi_entropy_bits(mat, alpha=2.0) - 2.0) < 1e-6
    assert abs(participation_ratio(mat) - 4.0) < 1e-6
    rep = entanglement_report(mat, chi_max=2, tau=0.15)
    assert rep.renyi2_entropy_bits > 1.9
    assert rep.participation_ratio > 3.9

    before = EntanglementReport(2.0, 0.4, 4, True)
    after = EntanglementReport(0.8, 0.05, 2, False)
    diff = compare_coupling(before, after)
    assert diff["regime_shift"] == "volume->area"
    assert diff["improved"] is True


# ── Dream upgrades ──────────────────────────────────────────────────────── #


async def test_dream_compress_recovers_via_split_preserves_concepts_and_skips_zero_consolidation() -> None:
    repo = _MemRepo()
    calls: list[int] = []

    class _SplitLLM:
        async def extract_structured(self, transcript: str, schema, instructions: str):
            count = len(transcript.split("\n---\n"))
            calls.append(count)
            if count > 5:
                raise RuntimeError("context overflow")
            return {
                "facts": [{"content": f"fact from {count}", "concept_labels": ["Nexus", "nexus", "Dream"]}]
            }

        async def complete(self, messages):
            raise RuntimeError("fallback unavailable")

    episodes = [
        Memory(content=f"unique episode text number {i} alpha beta", memory_type=MemoryType.EPISODIC)
        for i in range(8)
    ]
    episodes.append(
        Memory(content="unique episode text number 0 alpha beta", memory_type=MemoryType.EPISODIC)
    )
    res = await CompressionUseCase(_SplitLLM(), repo).run(episodes, batch_size=8)

    assert res.duplicates_skipped == 1
    assert res.avg_entropy_bits > 1.0
    assert res.batches_succeeded >= 1
    assert res.semantic_fragments_created >= 1
    assert repo.stored[0].concepts == ["Nexus", "Dream"]

    class _EmptyLLM:
        async def extract_structured(self, transcript: str, schema, instructions: str):
            return {"facts": []}

        async def complete(self, messages):
            return json.dumps({"facts": []})

    ep = Memory(content="pure trivia transcript", memory_type=MemoryType.EPISODIC)
    res_empty = await CompressionUseCase(_EmptyLLM(), _MemRepo()).run([ep])
    assert res_empty.semantic_fragments_created == 0
    assert res_empty.raw_transcripts_stored == 1
    assert ep.consolidated is True

    class _BoomLLM:
        async def extract_structured(self, transcript: str, schema, instructions: str):
            raise RuntimeError("backend down")

        async def complete(self, messages):
            raise RuntimeError("fallback down")

    ep_fail = Memory(content="must remain unconsolidated", memory_type=MemoryType.EPISODIC)
    res_fail = await CompressionUseCase(_BoomLLM(), _MemRepo()).run([ep_fail])
    assert res_fail.raw_transcripts_stored == 0
    assert ep_fail.consolidated is False
    assert res_fail.batches_failed == 1
    assert res_fail.errors


async def test_dream_simulate_fallback_and_consolidate_relaxation() -> None:
    class _FailExtractLLM:
        async def extract_structured(self, *args, **kwargs):
            raise RuntimeError("llm offline")

        async def complete(self, messages):
            return "def solve(data: dict) -> dict:\n    return {'ok': True}"

    mem = Memory(
        content="BUG: worker crashes on empty queue during retry loop", memory_type=MemoryType.EPISODIC
    )
    sim = SimulationUseCase(_FailExtractLLM(), _DummySandbox(), None, _MemRepo(), _WorkingMem())
    sres = await sim.run([mem], max_sandboxes=1)
    assert sres.failed_extractions == 1
    assert sres.solutions_tested == 1
    assert len(sres.solutions_verified) == 1
    assert sres.errors

    ct = next(iter(ConnectionType))
    concepts = [
        Concept(id="c0", label="root", concept_type="topic", strength=1.0),
        Concept(id="c1", label="alpha", concept_type="topic", strength=0.8),
        Concept(id="c2", label="beta", concept_type="topic", strength=0.7),
        Concept(id="c3", label="gamma", concept_type="topic", strength=0.6),
    ]
    conns = [
        SynapticConnection(source_id="c0", target_id="c1", connection_type=ct, weight=0.3),
        SynapticConnection(source_id="c0", target_id="c2", connection_type=ct, weight=0.3),
        SynapticConnection(source_id="c0", target_id="c3", connection_type=ct, weight=0.3),
    ]
    cres = await ConsolidationUseCase(_ConceptRepo(concepts, conns), SynapseConfig()).run(min_cluster_size=3)
    assert cres.threshold_used == 0.2
    assert len(cres.clusters_identified) == 1
    assert cres.clusters_identified[0].labels == ["root", "alpha", "beta", "gamma"]


# ── Hexagonal purity & process entities ─────────────────────────────────── #


def test_process_entities_are_pure_stdlib_and_domain_app_stay_hexagonal() -> None:
    req = ProcessSpawnRequest(command=["python", "-V"], session_id="s1")
    assert req.to_dict()["session_id"] == "s1"
    with pytest.raises(ValueError):
        ProcessSpawnRequest(command=[""], session_id="s1")
    info = ProcessInfo(pid=42, command=["python"], cwd=".", session_id="s1", status=ProcessStatus.RUNNING)
    assert info.model_dump()["status"] == "running"

    root = Path(__file__).resolve().parents[2]
    checks = [
        (
            root / "src" / "nexus" / "domain",
            (
                "nexus.infrastructure",
                "nexus.application",
                "pydantic",
                "fastapi",
                "redis",
                "neo4j",
                "qdrant",
                "z3",
                "numpy",
            ),
        ),
        (
            root / "src" / "nexus" / "application",
            ("nexus.infrastructure", "fastapi", "starlette", "redis", "neo4j", "qdrant", "celery", "uvicorn"),
        ),
    ]
    violations: list[str] = []
    for base, forbidden in checks:
        for py_file in sorted(base.rglob("*.py")):
            tree = ast.parse(py_file.read_text(encoding="utf-8-sig"))
            for node in ast.walk(tree):
                mods: list[str] = []
                if isinstance(node, ast.Import):
                    mods = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    mods = [node.module]
                for mod in mods:
                    if any(mod == f or mod.startswith(f + ".") for f in forbidden):
                        violations.append(f"{py_file.relative_to(root)}:{node.lineno} imports {mod}")
    assert not violations, "\n".join(violations)


# ── Live dashboard diagnostics APIs ─────────────────────────────────────── #


def test_dashboard_intelligence_tool_executions_and_plan_check_routes() -> None:
    from nexus.infrastructure.api.main import create_app
    from tests.fakes.container import TEST_API_KEY_1, FakeContainer

    container = FakeContainer()
    app = create_app()
    app.state.container = container
    headers = {"Authorization": f"Bearer {TEST_API_KEY_1}"}
    client = TestClient(app)

    r_exec = client.get("/api/dashboard/tool-executions", headers=headers)
    assert r_exec.status_code == 200
    body_exec = r_exec.json()
    assert "executions" in body_exec and "stats" in body_exec

    r_intel = client.get("/api/dashboard/intelligence", headers=headers)
    assert r_intel.status_code == 200
    body_intel = r_intel.json()
    assert body_intel["z3"]["available"] == SMT_AVAILABLE
    assert body_intel["hexagonal"]["domain_pure"] is True
    assert body_intel["hexagonal"]["application_independent"] is True
    assert "entanglement" in body_intel["spectral"]

    r_smt = client.post(
        "/api/dashboard/intelligence/smt-verify",
        headers=headers,
        json={"code": "def f(a, b):\n    if b == 0: raise ValueError\n    return a / b\n"},
    )
    assert r_smt.status_code == 200
    assert r_smt.json()["proved"] == 1

    r_plan = client.get("/api/dashboard/intelligence/plan-check?path=secrets/nope.pem", headers=headers)
    assert r_plan.status_code == 200
    assert r_plan.json()["status"] == "outside_roots"
