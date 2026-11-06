"""Generative discovery swarm over the CRDT swarm state.

The swarm generates candidate ideas and synthetic datasets through
``GenerativeDiscoveryUseCase``, reviews each idea with the deterministic
reviewers in ``swarm.consensus``, and records accepted work as tasks in the
existing CRDT ``SwarmState`` (G-Counter heartbeats, LWW task status, OR-Set
membership). ``state_hash`` is exposed so two replicas can verify convergence
after a merge - the same guarantee the rest of the swarm relies on.

No idea is written to disk, no model is trained and no simulation is launched
here. Rollouts are gated by ``PhaseGate`` in the goal and simulation layers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from nexus.application.discovery.engine import DiscoveryBatch, GenerativeDiscoveryUseCase
from nexus.domain.crdt.swarm_state import SwarmState
from nexus.domain.discovery.corpus import CorpusIndex
from nexus.infrastructure.adapters.swarm.consensus import review_discovery_candidate

SWARM_AGENTS = (
    "identity-verifier",
    "evidence-auditor",
    "paradigm-synthesizer",
    "complexity-skeptic",
)


@dataclass
class SwarmReport:
    phase: str
    generated: int
    approved: int = 0
    rejected: int = 0
    reviews: list[dict[str, Any]] = field(default_factory=list)
    state_hash: str = ""
    rollout_allowed: bool = False
    batch: DiscoveryBatch | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "phase": self.phase,
            "generated": self.generated,
            "approved": self.approved,
            "rejected": self.rejected,
            "reviews": self.reviews,
            "state_hash": self.state_hash,
            "rollout_allowed": self.rollout_allowed,
            "batch": self.batch.to_dict() if self.batch else None,
        }


class DiscoverySwarm:
    """Generate -> review -> record, with CRDT state shared across replicas."""

    def __init__(self, index: CorpusIndex, phase_gate=None, state: SwarmState | None = None) -> None:
        self._index = index
        self._phase_gate = phase_gate
        self._engine = GenerativeDiscoveryUseCase(index, phase_gate=phase_gate)
        self._state = state if state is not None else SwarmState()
        self._seen_hashes: set[str] = set()

    @property
    def state(self) -> SwarmState:
        return self._state

    @property
    def engine(self) -> GenerativeDiscoveryUseCase:
        return self._engine

    def _heartbeat(self, agent: str, tick: int) -> None:
        self._state.record_heartbeat(agent, tick=tick)

    def run(self, count: int = 5, seed: int = 1818, dataset_rows: int = 12) -> SwarmReport:
        """One generation round. Pure and offline; safe in the pre-board phase."""
        batch = self._engine.run(count=count, seed=seed, dataset_rows=dataset_rows)
        report = SwarmReport(phase=batch.phase, generated=len(batch.ideas), batch=batch)

        report.rollout_allowed = (
            self._phase_gate.allow("autonomous_theorem_synthesis").allowed
            if self._phase_gate is not None
            else False
        )

        for i, idea in enumerate(batch.ideas):
            payload = idea.to_dict()
            payload["identity_checks"] = batch.identity_checks
            # Passive *candidate generation* is allowed in both phases; the
            # post-board gate controls rollouts/training, reviewed separately.
            payload["phase_allowed"] = True
            review = review_discovery_candidate(payload, self._seen_hashes)
            report.reviews.append({"idea_id": idea.id, **review})
            if review["verdict"] == "approve":
                self._seen_hashes.add(idea.novelty_hash)
                agent = SWARM_AGENTS[i % len(SWARM_AGENTS)]
                self._heartbeat(agent, tick=i + 1)
                self._state.add_task(
                    idea.id,
                    {
                        "title": idea.title,
                        "status": "candidate",
                        "domain": idea.domain,
                        "verification_plan": idea.verification_plan,
                        "novelty_hash": idea.novelty_hash,
                        "synthetic_kinds": [d.kind for d in batch.datasets],
                    },
                    tick=i + 1,
                    agent=agent,
                )
                report.approved += 1
            else:
                report.rejected += 1
        report.state_hash = self._state.state_hash()
        return report

    def merge(self, other: DiscoverySwarm) -> str:
        """Merge a replica's CRDT state and return the converged hash."""
        self._state = self._state.merge(other.state)
        self._seen_hashes.update(other._seen_hashes)
        return self._state.state_hash()
