"""
DreamPhase 4: Consolidation - strengthening core synaptic pathways.

Identifies frequently-used concept clusters (the brain's "core knowledge")
and reinforces connections within them so retrieval becomes faster and
more reliable. The day's decay is reversed for what actually matters.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from nexus.application.analysis.spectral import shannon_entropy_bits
from nexus.domain.ports.memory_repository import ConceptRepository, MemoryRepository
from nexus.domain.value_objects.synapse import SynapseConfig


@dataclass
class CoreCluster:
    concept_ids: list[str]
    labels: list[str]

    def to_dict(self) -> dict:
        return {
            "concept_ids": list(self.concept_ids),
            "labels": list(self.labels),
        }


@dataclass
class ConsolidationResult:
    clusters_identified: list[CoreCluster] = field(default_factory=list)
    connections_strengthened: int = 0
    emotionally_charged: int = 0  # connections reinforced with emotional priority
    threshold_used: float = 0.5
    cluster_entropy_bits: float = 0.0

    def to_dict(self) -> dict:
        return {
            "clusters_identified": [cluster.to_dict() for cluster in self.clusters_identified],
            "clusters": len(self.clusters_identified),
            "connections_strengthened": self.connections_strengthened,
            "emotionally_charged": self.emotionally_charged,
            "threshold_used": self.threshold_used,
            "cluster_entropy_bits": round(self.cluster_entropy_bits, 4),
        }


class ConsolidationUseCase:
    """Reinforce what the brain actually uses - prioritizing what it felt."""

    def __init__(
        self,
        concept_repo: ConceptRepository,
        synapse: SynapseConfig,
        memory_repo: MemoryRepository | None = None,
    ) -> None:
        self._concept_repo = concept_repo
        self._synapse = synapse
        self._memory_repo = memory_repo

    async def run(
        self,
        max_clusters: int = 5,
        min_cluster_size: int = 3,
        emotional_intensity: float = 0.0,
        tenant_id: str = "default",
    ) -> ConsolidationResult:
        result = ConsolidationResult()

        # High-arousal memory clusters re-consolidate first (the brain
        # strengthens what it felt most strongly about).
        charged: dict[str, float] = {}
        if self._memory_repo and emotional_intensity > 0.0:
            charged_memories = await self._memory_repo.find_by_emotional_weight(
                emotional_intensity, limit=200, tenant_id=tenant_id
            )
            for m in charged_memories:
                intensity = m.emotional_weight.intensity if m.emotional_weight else 0.0
                for cid in m.concepts:
                    charged[cid] = max(charged.get(cid, 0.0), intensity)

        strong_concepts = await self._concept_repo.find_by_label("", limit=200, tenant_id=tenant_id)
        strong_concepts.sort(key=lambda c: c.strength, reverse=True)
        label_by_id = {c.id: c.label for c in strong_concepts}

        # Try standard 0.5 weight first; gracefully relax to 0.2 when sparse.
        threshold_used = 0.5
        seen_sets: list[frozenset[str]] = []
        for candidate_threshold in (0.5, 0.2):
            found_any = False
            for anchor in strong_concepts[: max_clusters * 2]:
                if len(result.clusters_identified) >= max_clusters:
                    break
                neighbors = await self._concept_repo.get_connections(
                    anchor.id, min_weight=candidate_threshold, tenant_id=tenant_id
                )
                if len(neighbors) < min_cluster_size:
                    continue
                chosen = neighbors[:min_cluster_size]
                member_ids = [anchor.id, *[conn.target_id for conn in chosen]]
                member_key = frozenset(member_ids)
                if any(len(member_key & existing) >= len(member_key) - 1 for existing in seen_sets):
                    continue
                seen_sets.append(member_key)
                member_labels = [label_by_id.get(cid, cid) for cid in member_ids]
                result.clusters_identified.append(CoreCluster(concept_ids=member_ids, labels=member_labels))
                found_any = True
                threshold_used = candidate_threshold

                anchor_charge = charged.get(anchor.id, 0.0)
                for conn in chosen:
                    boost = max(anchor_charge, charged.get(conn.target_id, 0.0))
                    rate = self._synapse.hebbian_learning_rate
                    if boost:
                        rate *= 1.0 + boost
                        result.emotionally_charged += 1
                    conn.reinforce(rate)
                    await self._concept_repo.upsert_connection(conn, tenant_id=tenant_id)
                    result.connections_strengthened += 1
            if found_any:
                break

        result.threshold_used = threshold_used
        result.cluster_entropy_bits = shannon_entropy_bits(
            [len(c.concept_ids) for c in result.clusters_identified]
        )
        return result
