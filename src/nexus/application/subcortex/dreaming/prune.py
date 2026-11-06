"""
DreamPhase 2: Pruning - synaptic decay and vector-space cleanup.

Two mechanisms:
  - Vector pruning: delete memories unaccessed for N days (keeps retrieval fast).
  - Synaptic decay: apply exponential decay to unused concepts/connections,
    prune those that fall below the strength floor.

This is what prevents RAG systems from clogging and slowing down.
"""

from __future__ import annotations

from dataclasses import dataclass

from nexus.domain.ports.memory_repository import ConceptRepository, MemoryRepository
from nexus.domain.value_objects.synapse import SynapseConfig


@dataclass
class PruningResult:
    vectors_pruned: int
    synapses_pruned: int


class PruningUseCase:
    """Nightly cleanup that keeps the active memory space lean."""

    def __init__(
        self,
        memory_repo: MemoryRepository,
        concept_repo: ConceptRepository,
        synapse: SynapseConfig,
    ) -> None:
        self._memory_repo = memory_repo
        self._concept_repo = concept_repo
        self._synapse = synapse

    async def run(
        self,
        access_threshold_days: int = 90,
        limit: int = 500,
        min_accesses: int = 1,
        tenant_id: str = "default",
    ) -> PruningResult:
        result = PruningResult(0, 0)

        # --- 1. Vector pruning: stale, unaccessed memories (batch delete) ---
        stale = await self._memory_repo.find_stale(
            access_threshold_days, limit, min_accesses, tenant_id=tenant_id
        )
        if stale:
            await self._memory_repo.delete_many([m.id for m in stale], tenant_id=tenant_id)
            result.vectors_pruned = len(stale)

        # --- 2. Synaptic decay: weaken everything unused ---
        for conn in await self._concept_repo.find_weakest(limit, tenant_id=tenant_id):
            if conn.decay(self._synapse.decay_rate, self._synapse.min_weight):
                await self._concept_repo.delete_connection(conn.id, tenant_id=tenant_id)
                result.synapses_pruned += 1
            else:
                # Persist the reduced weight so decay actually accumulates in storage
                await self._concept_repo.upsert_connection(conn, tenant_id=tenant_id)

        return result


# ── Background adapter pruning (dream phase 2b) ────────────────────────────


@dataclass
class AdapterPruningResult:
    subjects: int = 0
    weights_before: int = 0
    weights_after: int = 0

    @property
    def weights_pruned(self) -> int:
        return max(0, self.weights_before - self.weights_after)

    def to_dict(self) -> dict:
        return {
            "subjects": self.subjects,
            "weights_before": self.weights_before,
            "weights_after": self.weights_after,
            "weights_pruned": self.weights_pruned,
        }


def prune_adapters(
    deltas: list, threshold: float = 0.05, max_rank: int = 8
) -> tuple[list, AdapterPruningResult]:
    """Drop near-zero fast weights and cap rank during background dreaming.

    Returns the pruned deltas plus a report. ``PruningUseCase`` (above) handles
    vector/synapse pruning; this handles the *adapter* weights that LoRA will
    warm-start from, so both kinds of forgetting happen in the same cycle.
    """
    from nexus.domain.value_objects.synapse import prune_adapter_delta

    result = AdapterPruningResult(subjects=len({getattr(d, "subject", "?") for d in deltas}))
    kept = []
    for delta in deltas:
        result.weights_before += len(getattr(delta, "weights", {}))
        pruned = prune_adapter_delta(delta, threshold=threshold, max_rank=max_rank)
        result.weights_after += len(pruned.weights)
        kept.append(pruned)
    return kept, result
