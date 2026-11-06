"""Seed the synaptic graph and vector memory from the curated corpus.

This is the passive, pre-board-safe operation: it writes *citable* concept
nodes, typed cross-epoch edges and semantic memories. It never trains a model,
never calls an LLM and never touches the network. Both concrete adapters
(Neo4j / Qdrant) expose ``seed_corpus`` by delegating here, so the two stores
cannot drift apart.

Ids are deterministic UUIDv5 values, so re-seeding is idempotent and Qdrant's
UUID-only point-id constraint is respected.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from uuid import NAMESPACE_URL, uuid5

from nexus.domain.discovery.corpus import ConceptRecord, CorpusIndex, CrossEpochLink
from nexus.domain.entities.concept import Concept, SynapticConnection
from nexus.domain.entities.memory import Memory, MemoryType
from nexus.domain.ports.memory_repository import ConceptRepository, MemoryRepository
from nexus.domain.value_objects.synapse import ConnectionType

_NAMESPACE = uuid5(NAMESPACE_URL, "https://nexus.local/discovery/corpus")

_RELATION_TO_CONNECTION = {
    "generalizes": ConnectionType.SEMANTIC,
    "formalizes": ConnectionType.SEMANTIC,
    "independent_discovery": ConnectionType.CONTEXTUAL,
    "analogy": ConnectionType.CONTEXTUAL,
    "reinterprets": ConnectionType.CAUSAL,
    "supersedes": ConnectionType.CAUSAL,
    "contradicts": ConnectionType.CAUSAL,
}


def concept_id(record_id: str) -> str:
    """Stable UUID for a corpus concept node / memory point."""
    return str(uuid5(_NAMESPACE, f"concept:{record_id}"))


def connection_id(link: CrossEpochLink) -> str:
    digest = hashlib.sha256(f"{link.source}|{link.target}|{link.relation}".encode()).hexdigest()[:24]
    return f"corpus-link-{digest}"


@dataclass
class SeedReport:
    concepts: int = 0
    connections: int = 0
    memories: int = 0
    tenant_id: str = "default"

    def to_dict(self) -> dict[str, object]:
        return {
            "concepts": self.concepts,
            "connections": self.connections,
            "memories": self.memories,
            "tenant_id": self.tenant_id,
        }


class CorpusSeeder:
    """Turns a ``CorpusIndex`` into graph nodes/edges and vector memories."""

    def __init__(self, index: CorpusIndex) -> None:
        self._index = index

    @staticmethod
    def as_concept(record: ConceptRecord) -> Concept:
        return Concept(
            id=concept_id(record.id),
            label=record.label,
            concept_type=f"corpus:{record.domain}",
            properties={
                "corpus_id": record.id,
                "era": record.era,
                "tradition": record.tradition,
                "domain": record.domain,
                "status": record.status,
                "thinker": record.thinker,
                "year": record.year,
                "source": record.source,
                "verification": record.verification,
                "terms": list(record.terms),
                "aliases": list(record.aliases),
                "statement": record.statement,
                "notes": record.notes,
            },
            strength=1.0 + (1.0 if record.is_open else 0.0),
        )

    @staticmethod
    def as_connection(link: CrossEpochLink) -> SynapticConnection:
        return SynapticConnection(
            id=connection_id(link),
            source_id=concept_id(link.source),
            target_id=concept_id(link.target),
            connection_type=_RELATION_TO_CONNECTION.get(link.relation, ConnectionType.CONTEXTUAL),
            weight=round(1.0 + 4.0 * link.confidence, 3),
            reinforcement_count=1,
        )

    @staticmethod
    def as_memory(record: ConceptRecord) -> Memory:
        content = (
            f"[{record.era}/{record.tradition}/{record.status}] {record.label} "
            f"({record.thinker}, {record.year if record.year is not None else 'undated'}): "
            f"{record.statement} Source: {record.source}."
        )
        return Memory(
            id=concept_id(f"memory:{record.id}"),
            content=content,
            memory_type=MemoryType.SEMANTIC,
            concepts=[concept_id(record.id)],
            metadata={
                "origin": "cross_epoch_corpus",
                "corpus_id": record.id,
                "era": record.era,
                "tradition": record.tradition,
                "domain": record.domain,
                "status": record.status,
                "source": record.source,
                "verification": record.verification,
                "terms": list(record.terms),
                "is_rejected": record.is_rejected,
            },
            access_count=0,
        )

    async def seed_graph(self, concept_repo: ConceptRepository, tenant_id: str = "default") -> SeedReport:
        """Upsert every concept and every typed cross-epoch edge."""
        report = SeedReport(tenant_id=tenant_id)
        for record in self._index.records:
            await concept_repo.upsert(self.as_concept(record), tenant_id=tenant_id)
            report.concepts += 1
        for link in self._index.links:
            await concept_repo.upsert_connection(self.as_connection(link), tenant_id=tenant_id)
            report.connections += 1
        return report

    async def seed_vectors(self, memory_repo: MemoryRepository, tenant_id: str = "default") -> SeedReport:
        """Store one semantic, provenance-tagged memory per corpus record."""
        report = SeedReport(tenant_id=tenant_id)
        for record in self._index.records:
            await memory_repo.store(self.as_memory(record), tenant_id=tenant_id)
            report.memories += 1
        return report

    async def seed_all(
        self,
        concept_repo: ConceptRepository,
        memory_repo: MemoryRepository,
        tenant_id: str = "default",
    ) -> SeedReport:
        graph = await self.seed_graph(concept_repo, tenant_id)
        vectors = await self.seed_vectors(memory_repo, tenant_id)
        return SeedReport(
            concepts=graph.concepts,
            connections=graph.connections,
            memories=vectors.memories,
            tenant_id=tenant_id,
        )
