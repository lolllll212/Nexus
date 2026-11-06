"""
PatternDetectionUseCase - subconscious cross-session insight mining.

Runs periodically on accumulated memory, looking for recurring themes:
repeated user problems, repeated technical errors, behavioral patterns.
Surfaces findings as context injections the cortex can use proactively.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from nexus.domain.entities.memory import Memory
from nexus.domain.ports.event_bus import Event, EventBus, EventPriority, EventTopic
from nexus.domain.ports.llm_provider import LLMProvider
from nexus.domain.ports.memory_repository import MemoryRepository
from nexus.domain.value_objects.schema import JSONSchema


@dataclass
class PatternInsight:
    pattern: str
    evidence_count: int
    recommendation: str = ""


@dataclass
class PatternDetectionResult:
    insights: list[PatternInsight] = field(default_factory=list)


_PATTERN_SCHEMA = JSONSchema(
    type="object",
    properties={
        "patterns": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string"},
                    "recommendation": {"type": "string"},
                },
                "required": ["pattern"],
            },
        }
    },
    required=["patterns"],
)


class PatternDetectionUseCase:
    """Find recurring structures across recent memory."""

    def __init__(self, llm: LLMProvider, memory_repo: MemoryRepository, event_bus: EventBus) -> None:
        self._llm = llm
        self._memory_repo = memory_repo
        self._event_bus = event_bus

    async def run(self, limit: int = 100) -> PatternDetectionResult:
        result = PatternDetectionResult()

        # Pull the most active memories (highest access counts)
        memories: list[Memory] = []
        for m in await self._memory_repo.retrieve("", limit=limit):
            memories.append(m)

        if len(memories) < 5:
            return result

        try:
            structured = await self._llm.extract_structured(
                "\n---\n".join(m.content for m in memories),
                schema=_PATTERN_SCHEMA,
                instructions=(
                    "Detect recurring patterns in these memories: repeated problems, "
                    "user habits, technical dead-ends. Max 3 patterns."
                ),
            )
        except Exception:
            return result

        for p in structured.get("patterns", []):
            insight = PatternInsight(
                pattern=p["pattern"],
                evidence_count=len(memories),
                recommendation=p.get("recommendation", ""),
            )
            result.insights.append(insight)
            await self._event_bus.publish(
                Event(
                    topic=EventTopic.CONTEXT_INJECTION,
                    payload={"insight": insight.pattern, "recommendation": insight.recommendation},
                    priority=EventPriority.NORMAL,
                )
            )
        return result


# ── Cross-epoch knowledge mapping ───────────────────────────────────────────
#
# The LLM-based recurring-pattern detector above looks for *habits*. The
# deterministic mapper below looks for *terminology*: every mathematical term
# in the curated corpus is connected to the terms used for related concepts in
# other eras. This is where ancient theorems, rejected frameworks and modern
# formalisms become one traversable graph rather than three separate literatures.


@dataclass(frozen=True)
class CrossTermMapping:
    """One term-to-term bridge across eras, with the concepts that justify it."""

    source_term: str
    target_term: str
    source_era: str
    target_era: str
    relation: str
    source_concept: str
    target_concept: str
    confidence: float


@dataclass
class CrossEpochMapResult:
    terms_mapped: int = 0
    cross_epoch_terms: int = 0
    term_bridges: int = 0
    rejected_bridges: int = 0
    clusters: list[dict] = field(default_factory=list)
    mappings: list[CrossTermMapping] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "terms_mapped": self.terms_mapped,
            "cross_epoch_terms": self.cross_epoch_terms,
            "term_bridges": self.term_bridges,
            "rejected_bridges": self.rejected_bridges,
            "clusters": self.clusters,
            "mappings": [
                {
                    "source_term": m.source_term,
                    "target_term": m.target_term,
                    "source_era": m.source_era,
                    "target_era": m.target_era,
                    "relation": m.relation,
                    "source_concept": m.source_concept,
                    "target_concept": m.target_concept,
                    "confidence": m.confidence,
                }
                for m in self.mappings
            ],
        }


class CrossEpochMappingUseCase:
    """Connect every corpus term to related terms across epochs, deterministically.

    Two mechanisms:

    1. **Term clusters** - all concepts sharing a normalised term/alias, with the
       eras they span (``CorpusIndex.cross_epoch_terms``).
    2. **Typed bridges** - for each corpus link, the terms on the source concept
       are paired with the terms on the target concept, producing cross-era
       term-to-term mappings (e.g. ``epicycle`` -> ``fourier``).

    Rejected/superseded endpoints are counted separately: a dead theory's
    vocabulary is often the shortest path to a modern formalism.
    """

    MAX_MAPPINGS_PER_LINK = 12

    def __init__(self, index, event_bus: EventBus, concept_repo=None) -> None:
        self._index = index
        self._event_bus = event_bus
        self._concept_repo = concept_repo

    async def run(self, publish: bool = True) -> CrossEpochMapResult:
        result = CrossEpochMapResult()
        clusters = self._index.cross_epoch_terms()
        result.cross_epoch_terms = len(clusters)
        result.terms_mapped = len(self._index.term_clusters())
        result.clusters = list(clusters.values())

        for src, dst, link in self._index.cross_epoch_pairs():
            source_terms = list(dict.fromkeys(src.terms))[:4]
            target_terms = list(dict.fromkeys(dst.terms))[:4]
            pairs = [(a, b) for a in source_terms for b in target_terms if a != b][
                : self.MAX_MAPPINGS_PER_LINK
            ]
            for source_term, target_term in pairs:
                result.mappings.append(
                    CrossTermMapping(
                        source_term=source_term,
                        target_term=target_term,
                        source_era=src.era,
                        target_era=dst.era,
                        relation=link.relation,
                        source_concept=src.id,
                        target_concept=dst.id,
                        confidence=link.confidence,
                    )
                )
            if src.is_rejected or dst.is_rejected:
                result.rejected_bridges += 1
        result.term_bridges = len(result.mappings)

        if publish:
            await self._event_bus.publish(
                Event(
                    topic=EventTopic.CONTEXT_INJECTION,
                    payload={
                        "insight": (
                            f"Mapped {result.terms_mapped} terms across epochs: "
                            f"{result.cross_epoch_terms} cross-era clusters, "
                            f"{result.term_bridges} typed term bridges, "
                            f"{result.rejected_bridges} involving rejected frameworks"
                        ),
                        "origin": "cross_epoch_mapping",
                        "result": result.to_dict(),
                    },
                    priority=EventPriority.NORMAL,
                )
            )
        return result

    async def apply_to_graph(self, tenant_id: str = "default") -> int:
        """Persist the typed cross-epoch bridges into the synaptic graph.

        Uses deterministic ids from ``CorpusSeeder`` so this is idempotent even
        when the mapper and the seeder both run in the same nightly cycle.
        """
        if self._concept_repo is None:
            return 0
        from nexus.application.discovery.seeding import CorpusSeeder

        seeder = CorpusSeeder(self._index)
        applied = 0
        for link in self._index.links:
            await self._concept_repo.upsert_connection(seeder.as_connection(link), tenant_id=tenant_id)
            applied += 1
        return applied
