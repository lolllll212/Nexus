"""The knowledge nexus: usable, citable, agent-backed and tool-backed.

Offline by construction: no network, no LLM, no training, no rollout unless
the phase gate is explicitly opened with an injected post-board gate.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nexus.application.autonomy.phase_gate import PhaseGate
from nexus.application.knowledge import (
    AGENT_BY_NAME,
    KNOWLEDGE_AGENTS,
    KNOWLEDGE_TOOL_IDS,
    KnowledgeAgentFactory,
    KnowledgeAgentRunner,
    KnowledgeCouncil,
    KnowledgeNexus,
    classify_intent,
)
from nexus.application.knowledge.nexus import INTENT_NAMES
from nexus.infrastructure.adapters.execution.builtin_tools import (
    BuiltinToolRegistry,
    default_builtin_tools,
)
from nexus.infrastructure.adapters.execution.registry_tool_executor import RegistryBackedToolExecutor
from nexus.infrastructure.adapters.plugins.loader import PluginLoader
from nexus.infrastructure.adapters.swarm.repositories import InMemoryAgentRepository
from tests.fakes import FakeSandbox
from tests.fakes.container import TEST_API_KEY_1, FakeContainer

REPO_ROOT = Path(__file__).resolve().parents[2]
PLUGINS_DIR = REPO_ROOT / "plugins"


def _plugin_module():
    if str(PLUGINS_DIR) not in sys.path:
        sys.path.insert(0, str(PLUGINS_DIR))
    return importlib.import_module("knowledge_nexus")


@pytest.fixture(scope="module")
def nexus() -> KnowledgeNexus:
    return KnowledgeNexus()


# ── Reasoning service ──────────────────────────────────────────────────────


def test_status_reports_the_whole_committed_knowledge_base(nexus: KnowledgeNexus) -> None:
    status = nexus.status()
    assert status["corpus_records"] == 109
    assert status["corpus_links"] == 102
    assert status["curriculum_repositories"] == 110
    assert status["corpus_problems"] == []
    assert status["curriculum_problems"] == []
    assert status["knowledge_tools"] == 10
    assert status["knowledge_agents"] == 8
    assert set(INTENT_NAMES) <= set(status["intents"])


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("Is P vs NP solved?", "complexity"),
        ("Verify the eight-square identity", "identity"),
        ("Invent a tropical paradigm", "paradigm"),
        ("Which github repos teach quantum computing?", "curriculum"),
        ("Simulate an oscillator", "simulation"),
        ("What phase are we in?", "phase"),
        ("What is the continuous learning syllabus?", "learning"),
        ("Audit this service for bugs", "audit"),
        ("List the specialist agents", "agents"),
        ("What did ancient Vedic thinkers contribute?", "corpus"),
        ("zzqxv blorf", "general"),
    ],
)
def test_intent_routing_is_deterministic(question: str, expected: str) -> None:
    assert classify_intent(question) == expected
    assert classify_intent("anything", "identity") == "identity"


async def test_corpus_answer_cites_records_and_follows_cross_epoch_links(
    nexus: KnowledgeNexus,
) -> None:
    answer = await nexus.ask("How did algebra travel from ancient to medieval mathematics?")
    assert answer.intent == "corpus"
    assert answer.verified is True
    assert 0 < len(answer.citations) <= 20
    assert any(c["kind"] == "concept" and c["era"] for c in answer.citations)
    assert any(c.get("related") for c in answer.citations)
    assert any(step.startswith("multi-hop:") for step in answer.reasoning_trace)
    assert "[al_khwarizmi]" in answer.answer or "Sources:" in answer.answer
    assert answer.checksum and len(answer.checksum) == 16
    assert answer.superhuman_checks


async def test_identity_answer_reverifies_exactly(nexus: KnowledgeNexus) -> None:
    answer = await nexus.ask("Verify the eight-square identity")
    payload = answer.evidence["identities"]
    assert payload["all_passed"] is True
    assert len(payload["checks"]) == 6
    assert all(item["passed"] for item in payload["checks"].values())
    assert answer.verified is True
    assert "nexus_verify_identity" in answer.tools_used


async def test_paradigm_answer_all_verified(nexus: KnowledgeNexus) -> None:
    answer = await nexus.ask("Invent a tropical paradigm")
    assert answer.evidence["paradigms"]["all_verified"] is True
    assert len(answer.evidence["paradigms"]["solutions"]) == 7


async def test_complexity_answer_never_claims_a_resolution(nexus: KnowledgeNexus) -> None:
    answer = await nexus.ask("Is P vs NP solved?")
    data = answer.evidence["complexity"]
    assert data["all_unverified"] is True
    assert data["eth_probe"]["eth_downgraded"] is False
    assert all(c["status"] == "open" for c in data["conjectures"].values())
    assert "open problems" in answer.answer
    assert "solved" not in answer.answer.lower()
    assert answer.verified is True


async def test_curriculum_answer_counts_all_repositories(nexus: KnowledgeNexus) -> None:
    answer = await nexus.ask("Which repos teach quantum computing?")
    payload = answer.evidence["curriculum"]
    assert payload["total"] == 110
    assert sum(payload["counts"].values()) == 110
    assert payload["validation"] == []
    assert "110" in answer.answer


async def test_simulation_is_gated_pre_board_and_unblocks_post_board() -> None:
    pre = KnowledgeNexus(phase_gate=PhaseGate(env={"NEXUS_PHASE_OVERRIDE": "pre_board"}))
    gated = await pre.ask("Simulate an oscillator")
    assert gated.evidence["simulation"]["gated"] is True
    assert "reason" in gated.evidence["simulation"]
    assert "reports" not in gated.evidence["simulation"]  # no rollout executed
    assert "no rollout" in gated.answer

    post = KnowledgeNexus(
        phase_gate=PhaseGate(env={"NEXUS_PHASE_OVERRIDE": "post_board", "NEXUS_EVAL_MIN_PASS_RATE": "0.0"})
    )
    opened = await post.ask("Simulate an oscillator")
    simulation = opened.evidence["simulation"]
    assert simulation["gated"] is False
    assert simulation["all_verified"] is True
    assert len(simulation["domains"]) >= 7
    assert all(report["verified"] for report in simulation["reports"])


async def test_phase_and_agents_answers_are_grounded(nexus: KnowledgeNexus) -> None:
    phase = await nexus.ask("What phase are we in?")
    assert "eval_threshold" in phase.evidence
    assert phase.verified is True
    agents = await nexus.ask("List the specialist agents")
    assert len(agents.evidence["agents"]) == 8
    assert "Nexus Oracle" in agents.answer or "8 specialist" in agents.answer


async def test_unanswerable_question_admits_ignorance(nexus: KnowledgeNexus) -> None:
    answer = await nexus.ask("zzqxv blorf nothing")
    assert answer.verified is False
    assert "could not ground" in answer.answer
    assert answer.limitations


async def test_answer_is_reproducible(nexus: KnowledgeNexus) -> None:
    first = await nexus.ask("Trace the history of algebra")
    second = await nexus.ask("Trace the history of algebra")
    assert first.checksum == second.checksum
    assert first.answer == second.answer


async def test_capabilities_expose_intents_tools_and_agents(nexus: KnowledgeNexus) -> None:
    caps = nexus.capabilities()
    assert {item["name"] for item in caps["intents"]} == set(INTENT_NAMES)
    assert set(caps["tools"]) == set(KNOWLEDGE_TOOL_IDS)
    assert len(caps["agents"]) == 8


# ── New agents ─────────────────────────────────────────────────────────────


def test_eight_agents_have_allowlists_and_system_prompts() -> None:
    assert len(KNOWLEDGE_AGENTS) == 8
    assert len(AGENT_BY_NAME) == 8
    assert sum(spec.role == "leader" for spec in KNOWLEDGE_AGENTS) == 1
    for spec in KNOWLEDGE_AGENTS:
        assert spec.tools
        assert set(spec.tools) <= set(KNOWLEDGE_TOOL_IDS)
        assert "never present an open conjecture" in spec.system_prompt
        agent = spec.as_agent(tenant_id="t1")
        assert agent.tenant_id == "t1"
        assert agent.metadata["specialty"] == spec.specialty


async def test_agent_factory_bootstrap_is_idempotent() -> None:
    repo = InMemoryAgentRepository()
    factory = KnowledgeAgentFactory(repo)
    first = await factory.bootstrap(tenant_id="t1", owner_id="u1")
    second = await factory.bootstrap(tenant_id="t1", owner_id="u1")
    assert len(first) == len(second) == 8
    assert {a.id for a in first} == {a.id for a in second}
    assert len(await repo.list_all(tenant_id="t1", limit=100)) == 8
    assert len(await repo.list_all(tenant_id="t2", limit=100)) == 0


async def test_agent_runner_uses_the_persona_specialty(nexus: KnowledgeNexus) -> None:
    runner = KnowledgeAgentRunner(nexus)
    verifier = AGENT_BY_NAME["Identity Verifier"].as_agent()
    response = await runner.run_agent(verifier, "Verify the eight-square identity", "default")
    assert response.startswith("[Identity Verifier]")
    assert "exact integer arithmetic" in response
    curator = AGENT_BY_NAME["Cross-Epoch Curator"].as_agent()
    history = await runner.run_agent(curator, "How did algebra travel between eras?", "default")
    assert history.startswith("[Cross-Epoch Curator]")


async def test_council_fans_out_and_synthesises(nexus: KnowledgeNexus) -> None:
    result = await KnowledgeCouncil(nexus).deliberate("Trace the history of algebra", tenant_id="t1")
    assert result["agents_consulted"] == 8
    assert len(result["agents"]) == 7
    assert result["grounded"] is True
    assert result["synthesis"].startswith("[Nexus Oracle]")
    assert result["checksum"] and len(result["checksum"]) == 16


# ── New tools and runtime wiring ──────────────────────────────────────────


def test_plugin_exports_ten_matching_tools_and_handlers() -> None:
    module = _plugin_module()
    tools = {tool.id: tool for tool in module.TOOLS}
    assert len(tools) == 10
    assert set(tools) == set(KNOWLEDGE_TOOL_IDS) == set(module.HANDLERS)
    assert all(tool.status.value == "ready" for tool in tools.values())
    assert tools["nexus_ask"].input_schema.required == ["question"]


def test_plugin_loader_registers_tools_and_executor_dispatches() -> None:
    registry = BuiltinToolRegistry(default_builtin_tools())
    loader = PluginLoader(PLUGINS_DIR, registry)
    infos = loader.load_all()
    assert all(info.error is None for info in infos), [info.to_dict() for info in infos]
    assert "knowledge_nexus" in {info.name for info in infos}

    import asyncio

    registered = {tool.id for tool in asyncio.run(registry.list_all())}
    assert set(KNOWLEDGE_TOOL_IDS) <= registered
    assert set(loader.handlers) >= set(KNOWLEDGE_TOOL_IDS)

    executor = RegistryBackedToolExecutor(registry, FakeSandbox(), loader.handlers)
    status = asyncio.run(executor.execute("nexus_phase_status", {}))
    assert status["live"]["phase"] in ("pre_board", "post_board")
    answer = asyncio.run(executor.execute("nexus_ask", {"question": "Verify the eight-square identity"}))
    assert answer["verified"] is True
    assert answer["intent"] == "identity"


async def test_every_plugin_handler_returns_a_payload() -> None:
    module = _plugin_module()
    calls = {
        "nexus_ask": {"question": "What is the four-square identity?"},
        "nexus_search": {"query": "algebra", "limit": 3},
        "nexus_cross_epoch": {"term": "algebra", "limit": 3},
        "nexus_verify_identity": {"identity": "degen_eight_square", "samples": 8},
        "nexus_solve_paradigm": {"seed": 1818},
        "nexus_curriculum": {"track": "math_synthesis", "limit": 3},
        "nexus_simulate": {},
        "nexus_phase_status": {},
        "nexus_agents": {},
        "nexus_audit": {"max_files": 2},
    }
    for tool_id, params in calls.items():
        payload = await module.HANDLERS[tool_id](params)
        assert isinstance(payload, dict) and payload, tool_id
    assert calls["nexus_curriculum"]["track"] == "math_synthesis"


# ── HTTP surface ───────────────────────────────────────────────────────────


@pytest.fixture
def client() -> TestClient:
    from backend.routers import holo

    app = FastAPI()
    app.include_router(holo.router)
    container = FakeContainer()
    container.tool_registry.tools = {tool.id: tool for tool in _plugin_module().TOOLS}
    app.state.container = container
    return TestClient(app)


def test_status_capabilities_and_tools_endpoints(client: TestClient) -> None:
    assert client.get("/api/nexus/status").json()["corpus_records"] == 109
    caps = client.get("/api/nexus/capabilities").json()
    assert len(caps["tools"]) == 10 and len(caps["agents"]) == 8
    tools = client.get("/api/nexus/tools").json()
    assert tools["all_registered"] is True
    assert set(tools["registered"]) == set(KNOWLEDGE_TOOL_IDS)


def test_ask_and_council_endpoints(client: TestClient) -> None:
    response = client.post("/api/nexus/ask", json={"question": "Is P vs NP solved?"})
    assert response.status_code == 200
    body = response.json()
    assert body["intent"] == "complexity"
    assert "open problems" in body["answer"]
    assert body["checksum"]
    assert client.post("/api/nexus/ask", json={"question": "  "}).status_code == 400

    council = client.post("/api/nexus/council", json={"question": "Trace algebra across eras"})
    assert council.status_code == 200
    assert council.json()["agents_consulted"] == 8


def test_agents_catalogue_and_identity_gated_bootstrap(client: TestClient) -> None:
    catalog = client.get("/api/nexus/agents").json()
    assert catalog["count"] == 8
    assert client.post("/api/nexus/agents/bootstrap", json={}).status_code == 401

    auth = {"Authorization": f"Bearer {TEST_API_KEY_1}"}
    first = client.post("/api/nexus/agents/bootstrap", json={}, headers=auth)
    assert first.status_code == 200
    assert first.json()["count"] == 8
    assert first.json()["tenant_id"] == "t1"
    second = client.post("/api/nexus/agents/bootstrap", json={}, headers=auth)
    assert [a["id"] for a in first.json()["agents"]] == [a["id"] for a in second.json()["agents"]]
