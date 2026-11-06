"""Specialist knowledge agents for the Nexus council.

An "agent" here is a real ``nexus.domain.entities.agent.Agent``: a named,
tenant-scoped persona with a system prompt and an allowlisted tool set. Eight
of them are added, each mapped to one of the new ``nexus_*`` plugin tools. The
runner is deterministic and offline (it calls ``KnowledgeNexus.ask``), so the
agents are usable without an LLM, without a network call and without new
infrastructure. ``KnowledgeAgentFactory`` can persist them into the existing
swarm repository so ``SwarmCoordinatorUseCase`` can orchestrate them.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from nexus.domain.entities.agent import Agent
from nexus.domain.ports.swarm import AgentRepository

KNOWLEDGE_TOOL_IDS: tuple[str, ...] = (
    "nexus_agents",
    "nexus_ask",
    "nexus_audit",
    "nexus_cross_epoch",
    "nexus_curriculum",
    "nexus_phase_status",
    "nexus_search",
    "nexus_simulate",
    "nexus_solve_paradigm",
    "nexus_verify_identity",
)


@dataclass(frozen=True)
class AgentSpec:
    name: str
    role: str
    specialty: str
    mission: str
    tools: tuple[str, ...]

    @property
    def system_prompt(self) -> str:
        return (
            f"You are {self.name}, a {self.specialty} specialist in the NEXUS knowledge council. "
            f"{self.mission} Answer only from citable, verified evidence; state limitations explicitly; "
            "never present an open conjecture as resolved. Prefer the allowlisted nexus_* tools."
        )

    def as_agent(self, tenant_id: str = "default", owner_id: str = "nexus") -> Agent:
        metadata: dict[str, object] = {
            "specialty": self.specialty,
            "kind": "knowledge_nexus",
            "spec": self.name,
        }
        return Agent(
            name=self.name,
            tenant_id=tenant_id,
            owner_id=owner_id,
            system_prompt=self.system_prompt,
            role=self.role,
            tools=list(self.tools),
            metadata=metadata,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "role": self.role,
            "specialty": self.specialty,
            "mission": self.mission,
            "tools": list(self.tools),
            "system_prompt": self.system_prompt,
        }


KNOWLEDGE_AGENTS: tuple[AgentSpec, ...] = (
    AgentSpec(
        name="Nexus Oracle",
        role="leader",
        specialty="synthesis",
        mission="Combine specialist reports into one cited answer and expose disagreements.",
        tools=("nexus_ask", "nexus_agents", "nexus_phase_status", "nexus_search"),
    ),
    AgentSpec(
        name="Cross-Epoch Curator",
        role="worker",
        specialty="corpus",
        mission="Trace ideas across eras, including rejected and superseded frameworks.",
        tools=("nexus_search", "nexus_cross_epoch", "nexus_ask"),
    ),
    AgentSpec(
        name="Identity Verifier",
        role="worker",
        specialty="identity",
        mission="Re-derive exact composition identities and guard the complexity firewall.",
        tools=("nexus_verify_identity", "nexus_ask", "nexus_cross_epoch"),
    ),
    AgentSpec(
        name="Paradigm Synthesizer",
        role="worker",
        specialty="paradigm",
        mission="Invent formal paradigms and solve them with independent reference checks.",
        tools=("nexus_solve_paradigm", "nexus_ask"),
    ),
    AgentSpec(
        name="Curriculum Navigator",
        role="worker",
        specialty="curriculum",
        mission="Locate the right passively indexed repository and track for any learning goal.",
        tools=("nexus_curriculum", "nexus_search", "nexus_ask"),
    ),
    AgentSpec(
        name="World Simulator",
        role="worker",
        specialty="simulation",
        mission="Run only phase-allowed, invariant-checked simulations and report gating.",
        tools=("nexus_simulate", "nexus_phase_status", "nexus_ask"),
    ),
    AgentSpec(
        name="Defensive Auditor",
        role="worker",
        specialty="audit",
        mission="Find bugs and loopholes with bounded, read-only defensive scans.",
        tools=("nexus_audit", "nexus_phase_status", "nexus_ask"),
    ),
    AgentSpec(
        name="Continuous Learner",
        role="worker",
        specialty="learning",
        mission="Explain the passive syllabus and never trigger a crawl or training before phase unlock.",
        tools=("nexus_curriculum", "nexus_phase_status", "nexus_ask"),
    ),
)

AGENT_BY_NAME: dict[str, AgentSpec] = {spec.name: spec for spec in KNOWLEDGE_AGENTS}
LEADER_NAME = "Nexus Oracle"

SPECIALTY_INTENT: dict[str, str] = {
    "synthesis": "general",
    "corpus": "corpus",
    "identity": "identity",
    "paradigm": "paradigm",
    "curriculum": "curriculum",
    "simulation": "simulation",
    "audit": "audit",
    "learning": "learning",
}


class KnowledgeAgentRunner:
    """Deterministic ``AgentRunner``: each persona asks the shared nexus."""

    def __init__(self, nexus: Any) -> None:
        self._nexus = nexus

    async def run_agent(self, agent: Agent, task: str, tenant_id: str) -> str:
        spec = AGENT_BY_NAME.get(agent.name)
        specialty = spec.specialty if spec else str(agent.metadata.get("specialty", "synthesis"))
        hint = SPECIALTY_INTENT.get(specialty)
        answer = await self._nexus.ask(task, intent_hint=hint, tenant_id=tenant_id, max_evidence=4)
        prefix = f"[{agent.name}] "
        return prefix + answer.answer


class KnowledgeAgentFactory:
    """Idempotently register the knowledge agents in an existing agent repo."""

    def __init__(self, repository: AgentRepository) -> None:
        self._repo = repository

    async def bootstrap(self, tenant_id: str = "default", owner_id: str = "nexus") -> list[Agent]:
        existing = await self._repo.list_all(tenant_id=tenant_id, limit=500)
        by_name = {agent.name: agent for agent in existing if agent.name in AGENT_BY_NAME}
        registered: list[Agent] = []
        for spec in KNOWLEDGE_AGENTS:
            agent = by_name.get(spec.name)
            if agent is None:
                agent = spec.as_agent(tenant_id=tenant_id, owner_id=owner_id)
                await self._repo.save(agent, tenant_id=tenant_id)
            registered.append(agent)
        return registered

    @staticmethod
    def catalog() -> list[dict[str, Any]]:
        return [spec.to_dict() for spec in KNOWLEDGE_AGENTS]


class KnowledgeCouncil:
    """Fan a question out to every specialist, then synthesise with the leader.

    The agents are ephemeral ``Agent`` instances, so a council deliberation has
    no persistence side effect. Use ``KnowledgeAgentFactory.bootstrap`` first if
    the same personas should be available to ``SwarmCoordinatorUseCase``.
    """

    def __init__(self, nexus: Any, runner: KnowledgeAgentRunner | None = None) -> None:
        self._nexus = nexus
        self._runner = runner or KnowledgeAgentRunner(nexus)

    async def deliberate(self, question: str, tenant_id: str = "default") -> dict[str, Any]:
        workers = [
            spec.as_agent(tenant_id=tenant_id) for spec in KNOWLEDGE_AGENTS if spec.name != LEADER_NAME
        ]
        reports: list[dict[str, Any]] = []
        for worker in workers:
            response = await self._runner.run_agent(worker, question, tenant_id)
            reports.append(
                {
                    "name": worker.name,
                    "specialty": AGENT_BY_NAME[worker.name].specialty,
                    "tools": list(worker.tools),
                    "response": response,
                }
            )
        brief = (
            question
            + "\n\nSpecialist reports:\n"
            + "\n".join(f"- {item['name']}: {item['response']}" for item in reports)
        )
        leader = AGENT_BY_NAME[LEADER_NAME].as_agent(tenant_id=tenant_id)
        synthesis = await self._runner.run_agent(leader, brief, tenant_id)
        digest = repr((question, tenant_id, [item["response"] for item in reports]))
        return {
            "question": question,
            "tenant_id": tenant_id,
            "session_id": f"council:{uuid4().hex[:12]}",
            "agents": reports,
            "synthesis": synthesis,
            "agents_consulted": len(reports) + 1,
            "grounded": all("could not ground" not in item["response"] for item in reports),
            "checksum": hashlib.sha256(digest.encode()).hexdigest()[:16],
        }
