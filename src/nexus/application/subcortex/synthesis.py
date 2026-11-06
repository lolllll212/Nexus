"""
EntitySynthesisUseCase - subconscious continuous synthesis.

Listens to user-message events and quietly:
  1. Extracts entities/concepts from the new content
  2. Upserts them into the synaptic graph
  3. Cross-references with existing strong connections
  4. If a non-obvious connection is found with high confidence,
     injects a "realization" back into the conscious loop.

This runs in the subcortex. It never blocks the cortex.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from nexus.domain.entities.concept import Concept
from nexus.domain.entities.memory import Memory, MemoryType
from nexus.domain.ports.event_bus import Event, EventBus, EventPriority, EventTopic
from nexus.domain.ports.llm_provider import LLMProvider
from nexus.domain.ports.memory_repository import ConceptRepository, MemoryRepository
from nexus.domain.value_objects.synapse import ConnectionType


@dataclass
class ExtractedEntity:
    label: str
    concept_type: str
    description: str = ""


class EntitySynthesisUseCase:
    """Background entity extraction + graph enrichment."""

    CONTEXT_INJECTION_THRESHOLD = 0.85

    def __init__(
        self,
        llm: LLMProvider,
        concept_repo: ConceptRepository,
        memory_repo: MemoryRepository,
        event_bus: EventBus,
    ) -> None:
        self._llm = llm
        self._concept_repo = concept_repo
        self._memory_repo = memory_repo
        self._event_bus = event_bus

    async def synthesize(self, payload: dict) -> list[Concept]:
        """Process a user-message event in the background."""
        content: str = payload.get("message", "")
        session_id = payload.get("session_id")
        context_concepts: list[str] = payload.get("active_concepts", [])

        if not content.strip():
            return []

        entities = await self._extract_entities(content)
        concepts: list[Concept] = []

        for entity in entities:
            concept = await self._concept_repo.get_or_create(
                label=entity.label,
                concept_type=entity.concept_type,
                properties={"description": entity.description},
            )
            concepts.append(concept)

            # Tie the new concept into the current context (temporal co-occurrence)
            for ctx_id in context_concepts:
                if ctx_id != concept.id:
                    await self._concept_repo.connect(concept.id, ctx_id, ConnectionType.TEMPORAL)

            # Persist a compact semantic memory
            await self._memory_repo.store(
                Memory(
                    content=f"Entity {entity.label} ({entity.concept_type}): {entity.description}",
                    memory_type=MemoryType.SEMANTIC,
                    concepts=[concept.id],
                    metadata={"source_session": session_id},
                )
            )

        # Background cross-referencing may reveal a "realization"
        await self._cross_reference(concepts, session_id)

        return concepts

    async def _extract_entities(self, content: str) -> list[ExtractedEntity]:
        """Ask the LLM to pull out salient entities from raw content."""
        try:
            result = await self._llm.extract_structured(
                content,
                schema=_ENTITY_SCHEMA,
                instructions=(
                    "Identify the most salient entities in this text. "
                    "Types include: person, project, technology, topic, emotion, skill, place. "
                    "Max 5 entities."
                ),
            )
        except Exception:
            return []
        return [
            ExtractedEntity(
                label=e["label"], concept_type=e.get("type", "topic"), description=e.get("description", "")
            )
            for e in result.get("entities", [])
        ]

    async def _cross_reference(self, concepts: list[Concept], session_id: str | None) -> None:
        """Look for strong, non-obvious connections and inject insights."""
        for concept in concepts:
            for conn in await self._concept_repo.get_connections(concept.id, min_weight=0.7):
                related = await self._concept_repo.get(conn.target_id)
                if related is None:
                    continue
                confidence = conn.weight / 10.0
                if confidence >= self.CONTEXT_INJECTION_THRESHOLD:
                    await self._event_bus.publish(
                        Event(
                            topic=EventTopic.CONTEXT_INJECTION,
                            payload={
                                "session_id": session_id,
                                "insight": f"{concept.label} is strongly connected to {related.label}",
                                "concepts": [concept.id, related.id],
                                "confidence": confidence,
                            },
                            priority=EventPriority.HIGH,
                        )
                    )


_ENTITY_SCHEMA = __import__("nexus.domain.value_objects.schema", fromlist=["JSONSchema"]).JSONSchema(
    type="object",
    properties={
        "entities": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "label": {"type": "string"},
                    "type": {"type": "string"},
                    "description": {"type": "string"},
                },
            },
        }
    },
    required=["entities"],
)


# ── Scientific cross-epoch synthesis ────────────────────────────────────────


@dataclass
class ScientificInsight:
    """A candidate connection between eras, always labelled with its status."""

    source_id: str
    target_id: str
    relation: str
    statement: str
    confidence: float
    status: str = "conjecture"  # conjecture | verified_identity | rejected
    verification: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "source_id": self.source_id,
            "target_id": self.target_id,
            "relation": self.relation,
            "statement": self.statement,
            "confidence": round(self.confidence, 3),
            "status": self.status,
            "verification": list(self.verification),
        }


class ScientificSynthesisUseCase:
    """Quietly combine cross-epoch concepts into *candidate* research insights.

    EntitySynthesisUseCase (above) extracts entities from conversation text.
    This use case works on the curated scientific corpus instead: it walks
    cross-epoch bridges, attaches exact identity checks where the bridge mentions
    a composition law, and injects the result into the conscious loop as a
    clearly-labelled conjecture. It never upgrades a conjecture to a theorem;
    that requires the proof-artifact firewall in domain.discovery.complexity.
    """

    IDENTITY_RECORDS = {
        "degen_eight_square": "degen_eight_square",
        "euler_four_square": "euler_four_square",
        "brahmagupta_identity": "brahmagupta_two_square",
        "sophie_germain_identity": "sophie_germain",
        "lagrange_identity": "lagrange",
        "hurwitz_theorem": "hurwitz_bound",
    }

    def __init__(self, index, event_bus: EventBus, concept_repo=None, phase_gate=None) -> None:
        self._index = index
        self._event_bus = event_bus
        self._concept_repo = concept_repo
        self._phase_gate = phase_gate

    async def synthesize(self, limit: int = 5) -> list[ScientificInsight]:
        """Generate cross-epoch insights (always allowed: passive graph work)."""
        from nexus.domain.discovery.identities import verify_identity

        insights: list[ScientificInsight] = []
        for src, dst, link in self._index.cross_epoch_pairs(min_confidence=0.6)[:limit]:
            checks: list[str] = []
            status = "conjecture"
            for record in (src, dst):
                identity_id = self.IDENTITY_RECORDS.get(record.id)
                if identity_id:
                    result = verify_identity(identity_id, samples=12)
                    checks.append(f"{identity_id}:{'passed' if result.passed else 'FAILED'}")
                    if not result.passed:
                        status = "rejected"
            insight = ScientificInsight(
                source_id=src.id,
                target_id=dst.id,
                relation=link.relation,
                statement=(
                    f"{src.label} ({src.era}) {link.relation} {dst.label} ({dst.era}). "
                    f"{link.rationale} Falsifiable prediction: the shared terms "
                    f"{sorted(set(src.terms) & set(dst.terms)) or 'none'} should "
                    "support a checkable identity or simulation."
                ),
                confidence=link.confidence,
                status=status,
                verification=checks,
            )
            insights.append(insight)
            await self._event_bus.publish(
                Event(
                    topic=EventTopic.CONTEXT_INJECTION,
                    payload={
                        "insight": f"[conjecture] {insight.statement}",
                        "origin": "scientific_synthesis",
                        "status": status,
                        "verification": checks,
                    },
                    priority=EventPriority.NORMAL,
                )
            )
        return insights

    async def synthesize_novel_theorems(self, count: int = 3, seed: int = 1818) -> dict:
        """Post-board-only autonomous theorem synthesis.

        Returns a gated decision rather than silently running heavy work. When
        permitted, the output is still a set of *candidates* with verification
        artifacts, never a claimed proof.
        """
        if self._phase_gate is not None:
            decision = self._phase_gate.allow("autonomous_theorem_synthesis")
            if not decision.allowed:
                return {"allowed": False, "reason": decision.reason, "candidates": []}
        from nexus.domain.discovery.complexity import assess, make_candidate
        from nexus.domain.discovery.paradigms import demonstrate, paradigm_catalog

        candidates = []
        for spec in paradigm_catalog(seed)[:count]:
            solution = demonstrate(spec)
            candidate = make_candidate(
                "p_vs_np",
                spec.id,
                f"Investigate whether {spec.name} admits a polynomial-time encoding of SAT",
                technique=", ".join(spec.deviations),
                evidence=[f"paradigm check: {spec.family} verified={solution.verified}"],
            )
            candidates.append({"candidate": candidate.to_dict(), "assessment": assess(candidate).to_dict()})
        return {"allowed": True, "candidates": candidates, "note": "all candidates remain unverified"}
